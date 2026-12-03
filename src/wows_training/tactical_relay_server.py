"""In-memory WebSocket rendezvous and TLS byte relay for tactical rooms."""

import argparse
import asyncio
import base64
import binascii
from dataclasses import dataclass, field
import hmac
import ipaddress
import json
import os
import re
import secrets
import ssl

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response


MAX_FRAME_BYTES = 128 * 1024
MAX_CHUNK_BYTES = 64 * 1024
DIGEST = re.compile(r'[a-f0-9]{64}')
PEER = re.compile(r'[a-f0-9]{24}')


class RelayError(ValueError):
    """A protocol error safe to send to the caller."""


def _message(frame: str | bytes) -> dict:
    if not isinstance(frame, str):
        raise RelayError('expected text JSON')
    try:
        value = json.loads(frame)
    except (ValueError, RecursionError):
        raise RelayError('invalid JSON') from None
    if not isinstance(value, dict):
        raise RelayError('expected JSON object')
    return value


def _identifier(message: dict, key: str, pattern: re.Pattern) -> str:
    value = message.get(key)
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise RelayError(f'invalid {key}')
    return value


def _data(message: dict) -> str:
    payload = message.get('data')
    if not isinstance(payload, str) or not 0 < len(payload) <= 4 * ((MAX_CHUNK_BYTES + 2) // 3):
        raise RelayError('invalid chunk size')
    try:
        decoded = base64.b64decode(payload, validate=True)
    except (ValueError, binascii.Error):
        raise RelayError('invalid base64 data') from None
    if not 0 < len(decoded) <= MAX_CHUNK_BYTES:
        raise RelayError('invalid chunk size')
    return payload


async def _send(socket: ServerConnection, message: dict) -> bool:
    try:
        async with asyncio.timeout(5):
            await socket.send(json.dumps(message, separators=(',', ':')))
        return True
    except TimeoutError:
        await socket.close(1013, 'write timeout')
    except ConnectionClosed:
        pass
    return False


@dataclass
class _Guest:
    socket: ServerConnection
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    closing: bool = False

    async def close(self) -> None:
        if not self.closing:
            self.closing = True
            await _send(self.socket, {'type': 'closed'})
            await self.socket.close()


@dataclass
class _Room:
    host: ServerConnection
    pin: str
    proof: str
    guests: dict[str, _Guest] = field(default_factory=dict)


class TacticalRelay:
    def __init__(self, admin_token: str | None = None, *, max_rooms: int = 128,
                 max_guests: int = 32, max_handshakes: int = 64,
                 handshake_timeout: float = 8, max_total_guests: int = 256):
        self._admin_token = admin_token.encode() if admin_token else None
        self.max_rooms = max_rooms
        self.max_guests = max_guests
        self.max_handshakes = max_handshakes
        self.handshake_timeout = handshake_timeout
        self.max_total_guests = max_total_guests
        self._total_guests = 0
        self._pending = 0
        self._rooms: dict[str, _Room] = {}

    @property
    def requires_host_token(self) -> bool:
        return self._admin_token is not None

    async def handle(self, socket: ServerConnection) -> None:
        try:
            if self._pending >= self.max_handshakes:
                raise RelayError('relay busy')
            self._pending += 1
            try:
                async with asyncio.timeout(self.handshake_timeout):
                    frame = await socket.recv()
                if len(frame) > 4096:
                    raise RelayError('hello too large')
                hello = _message(frame)
            finally:
                self._pending -= 1
            room_key = _identifier(hello, 'room', DIGEST)
            if hello.get('type') == 'host':
                await self._host(socket, room_key, hello)
            elif hello.get('type') == 'join' and hello.keys() == {'type', 'room'}:
                await self._guest(socket, room_key)
            else:
                raise RelayError('invalid hello')
        except (RelayError, TimeoutError) as error:
            reason = str(error) if isinstance(error, RelayError) else 'handshake timed out'
            await _send(socket, {'type': 'error', 'reason': reason})
            await socket.close(1008)
        except ConnectionClosed:
            pass

    async def _host(self, socket: ServerConnection, key: str, hello: dict) -> None:
        if hello.keys() - {'type', 'room', 'pin', 'proof', 'token'}:
            raise RelayError('invalid host hello')
        pin = _identifier(hello, 'pin', DIGEST)
        proof = _identifier(hello, 'proof', DIGEST)
        token = hello.get('token', '')
        if not isinstance(token, str):
            raise RelayError('invalid host token')
        if self._admin_token is not None and not hmac.compare_digest(
                token.encode('utf-8', errors='surrogatepass'), self._admin_token):
            raise RelayError('invalid host token')
        if key in self._rooms:
            raise RelayError('room already exists')
        if len(self._rooms) >= self.max_rooms:
            raise RelayError('relay full')
        room = self._rooms[key] = _Room(socket, pin, proof)
        try:
            if not await _send(socket, {'type': 'ready'}):
                return
            async for frame in socket:
                message = _message(frame)
                peer = _identifier(message, 'peer', PEER)
                guest = room.guests.get(peer)
                if message.get('type') == 'disconnect' and message.keys() == {'type', 'peer'}:
                    if guest is not None:
                        await guest.ready.wait()
                        await guest.close()
                    continue
                if message.get('type') != 'data' or message.keys() != {'type', 'peer', 'data'}:
                    raise RelayError('invalid host message')
                payload = _data(message)
                if guest is not None:
                    await guest.ready.wait()
                    await _send(guest.socket, {'type': 'data', 'data': payload})
        finally:
            del self._rooms[key]
            await asyncio.gather(*(g.close() for g in room.guests.values()))

    async def _guest(self, socket: ServerConnection, key: str) -> None:
        room = self._rooms.get(key)
        if room is None:
            raise RelayError('room unavailable')
        if len(room.guests) >= self.max_guests:
            raise RelayError('room full')
        if self._total_guests >= self.max_total_guests:
            raise RelayError('relay full')
        peer = secrets.token_hex(12)
        guest = room.guests[peer] = _Guest(socket)
        self._total_guests += 1
        try:
            if not await _send(room.host, {'type': 'peer_joined', 'peer': peer}):
                await guest.close()
                return
            if not await _send(socket, {'type': 'ready', 'pin': room.pin, 'proof': room.proof}):
                return
            guest.ready.set()
            async for frame in socket:
                message = _message(frame)
                if message.get('type') != 'data' or message.keys() != {'type', 'data'}:
                    raise RelayError('invalid guest message')
                if not await _send(room.host, {'type': 'data', 'peer': peer, 'data': _data(message)}):
                    await guest.close()
                    return
        finally:
            guest.ready.set()
            del room.guests[peer]
            self._total_guests -= 1
            if self._rooms.get(key) is room:
                await _send(room.host, {'type': 'peer_left', 'peer': peer})


def _health(socket: ServerConnection, request: Request) -> Response | None:
    if request.path == '/health':
        return socket.respond(200, 'ok\n')
    return None


async def start_server(relay: TacticalRelay, host: str = '127.0.0.1', port: int = 0,
                       *, ssl_context: ssl.SSLContext | None = None,
                       allow_plain_transport: bool = False) -> Server:
    if host == 'localhost':
        host = '127.0.0.1'
    if allow_plain_transport and ssl_context is not None:
        raise ValueError('--allow-plain-transport cannot be combined with --cert and --key.')
    if allow_plain_transport and relay.requires_host_token:
        raise ValueError('Unset WOWS_RELAY_HOST_TOKEN when using --allow-plain-transport.')
    if ssl_context is None and not allow_plain_transport:
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise ValueError('A public bind requires --cert and --key or --allow-plain-transport.')
    return await serve(
        relay.handle, host, port, ssl=ssl_context, compression=None, server_header=None,
        process_request=_health,
        max_size=MAX_FRAME_BYTES, max_queue=8, write_limit=64 * 1024,
        open_timeout=relay.handshake_timeout, close_timeout=3,
    )


async def _run(args: argparse.Namespace) -> None:
    context = None
    if args.cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(args.cert, args.key)
    relay = TacticalRelay(os.environ.get('WOWS_RELAY_HOST_TOKEN'))
    async with await start_server(relay, args.bind, args.port, ssl_context=context,
                                  allow_plain_transport=args.allow_plain_transport) as server:
        print('Tactical relay listening on', ', '.join(str(s.getsockname()) for s in server.sockets),
              flush=True)
        await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--cert', help='PEM certificate chain for direct WSS')
    parser.add_argument('--key', help='PEM private key for direct WSS')
    parser.add_argument('--allow-plain-transport', action='store_true',
                        help='Allow ws:// over a mapped TCP port. Unset WOWS_RELAY_HOST_TOKEN. '
                             'Desktop peers secure board data with inner TLS.')
    args = parser.parse_args()
    if bool(args.cert) != bool(args.key):
        parser.error('--cert and --key must be specified together')
    if not 1 <= args.port <= 65535:
        parser.error('--port must be in 1..65535')
    try:
        asyncio.run(_run(args))
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
