import asyncio
import base64
import json
from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

try:
    from websockets.asyncio.client import connect
    from websockets.exceptions import ConnectionClosed
except ImportError:
    raise unittest.SkipTest('Install requirements-relay.txt for relay service tests.')

from wows_training.tactical_relay_server import (
    MAX_CHUNK_BYTES, MAX_FRAME_BYTES, TacticalRelay, start_server,
)


ROOM = '1' * 64
PIN = 'a' * 64
PROOF = 'b' * 64
HOST = {'type': 'host', 'room': ROOM, 'pin': PIN, 'proof': PROOF}
JOIN = {'type': 'join', 'room': ROOM}


async def send(socket, **message):
    await socket.send(json.dumps(message))


async def receive(socket):
    return json.loads(await asyncio.wait_for(socket.recv(), 2))


class RelayServerTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, **settings):
        self.relay = TacticalRelay(**settings)
        server = await self.enterAsyncContext(await start_server(self.relay))
        self.uri = f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/board/relay'

    async def socket(self, message=None):
        sock = await self.enterAsyncContext(connect(self.uri, proxy=None))
        if message:
            await send(sock, **message)
        return sock

    async def host(self, **overrides):
        sock = await self.socket({**HOST, **overrides})
        self.assertEqual(await receive(sock), {'type': 'ready'})
        return sock

    async def guest(self, host, room=ROOM):
        sock = await self.socket({**JOIN, 'room': room})
        joined = await receive(host)
        self.assertEqual(joined['type'], 'peer_joined')
        self.assertRegex(joined['peer'], r'^[0-9a-f]{24}$')
        self.assertEqual(await receive(sock), {'type': 'ready', 'pin': PIN, 'proof': PROOF})
        return sock, joined['peer']

    async def assert_rejected(self, sock, reason):
        self.assertEqual(await receive(sock), {'type': 'error', 'reason': reason})
        with self.assertRaises(ConnectionClosed):
            await asyncio.wait_for(sock.recv(), 2)
        self.assertEqual(sock.close_code, 1008)

    async def test_directed_chunks_and_independent_guest_lifetimes(self):
        await self.start()
        host = await self.host()
        first, peer_a = await self.guest(host)
        second, peer_b = await self.guest(host)
        self.assertNotEqual(peer_a, peer_b)
        data = base64.b64encode(bytes(range(256)) * (MAX_CHUNK_BYTES // 256)).decode()
        await send(first, type='data', data=data)
        self.assertEqual(await receive(host), {'type': 'data', 'data': data, 'peer': peer_a})
        await send(host, type='data', data=data, peer=peer_b)
        self.assertEqual(await receive(second), {'type': 'data', 'data': data})
        await send(host, type='disconnect', peer=peer_a)
        self.assertEqual(await receive(first), {'type': 'closed'})
        self.assertEqual(await receive(host), {'type': 'peer_left', 'peer': peer_a})
        await send(host, type='data', data=data, peer=peer_a)  # in flight at disconnect
        await send(second, type='data', data='dHdv')
        self.assertEqual(await receive(host), {'type': 'data', 'data': 'dHdv', 'peer': peer_b})
        await host.close()
        self.assertEqual(await receive(second), {'type': 'closed'})
        new_host = await self.host()
        await self.guest(new_host)

    async def test_registration_token_and_room_limits(self):
        await self.start(admin_token='秘密', max_rooms=1, max_guests=1)
        await self.assert_rejected(await self.socket(HOST), 'invalid host token')
        host = await self.host(token='秘密')
        await self.assert_rejected(await self.socket({**HOST, 'token': '秘密'}), 'room already exists')
        await self.assert_rejected(await self.socket({**HOST, 'token': '秘密', 'room': '2' * 64}),
                                   'relay full')
        await self.assert_rejected(await self.socket({**JOIN, 'room': '2' * 64}), 'room unavailable')
        guest, peer = await self.guest(host)
        await self.assert_rejected(await self.socket(JOIN), 'room full')
        await guest.close()
        self.assertEqual(await receive(host), {'type': 'peer_left', 'peer': peer})
        await self.guest(host)

    async def test_simultaneous_rooms_have_independent_peer_routing(self):
        await self.start()
        other_room = '2' * 64
        first_host = await self.host()
        second_host = await self.host(room=other_room)
        first_guest, first_peer = await self.guest(first_host)
        second_guest, second_peer = await self.guest(second_host, other_room)
        await send(first_host, type='data', peer=second_peer, data='b25l')
        await send(first_host, type='data', peer=first_peer, data='b25l')
        self.assertEqual(await receive(first_guest), {'type': 'data', 'data': 'b25l'})
        await send(second_host, type='data', peer=second_peer, data='dHdv')
        self.assertEqual(await receive(second_guest), {'type': 'data', 'data': 'dHdv'})
        await first_host.close()
        self.assertEqual(await receive(first_guest), {'type': 'closed'})
        await send(second_guest, type='data', data='YWNr')
        self.assertEqual(await receive(second_host), {'type': 'data', 'peer': second_peer, 'data': 'YWNr'})

    async def test_invalid_guest_frames_are_isolated_from_room(self):
        await self.start()
        host = await self.host()
        cases = [
            (b'{}', 'expected text JSON'),
            ('[]', 'expected JSON object'),
            ('{', 'invalid JSON'),
            (json.dumps({'type': 'data', 'data': 'x?++'}), 'invalid base64 data'),
            (json.dumps({'type': 'data', 'data': 'eA==', 'peer': '0' * 24}), 'invalid guest message'),
            (json.dumps({'type': 'data', 'data': base64.b64encode(bytes(MAX_CHUNK_BYTES + 1)).decode()}),
             'invalid chunk size'),
        ]
        for frame, reason in cases:
            with self.subTest(reason=reason):
                guest, peer = await self.guest(host)
                await guest.send(frame)
                await self.assert_rejected(guest, reason)
                self.assertEqual(await receive(host), {'type': 'peer_left', 'peer': peer})

    async def test_oversize_websocket_frame_closes_guest(self):
        await self.start()
        host = await self.host()
        guest, peer = await self.guest(host)
        await guest.send('x' * (MAX_FRAME_BYTES + 1))
        with self.assertRaises(ConnectionClosed):
            await asyncio.wait_for(guest.recv(), 2)
        self.assertEqual(guest.close_code, 1009)
        self.assertEqual(await receive(host), {'type': 'peer_left', 'peer': peer})

    async def test_pending_handshakes_have_capacity_and_timeout(self):
        await self.start(max_handshakes=1, handshake_timeout=0.5)
        idle = await self.socket()
        await self.assert_rejected(await self.socket(), 'relay busy')
        await self.assert_rejected(idle, 'handshake timed out')
        await self.host()

    async def test_host_protocol_failure_closes_guests_and_releases_room(self):
        await self.start()
        host = await self.host()
        guest, _ = await self.guest(host)
        await send(host, type='data', peer='wrong', data='eA==')
        self.assertEqual(await receive(guest), {'type': 'closed'})
        await self.assert_rejected(host, 'invalid peer')
        await self.host()

    async def test_cleartext_bind_requires_loopback(self):
        with self.assertRaisesRegex(ValueError, 'requires --cert and --key'):
            await start_server(TacticalRelay(), '0.0.0.0')

    async def test_explicit_plain_and_tls_bind_modes(self):
        with patch('wows_training.tactical_relay_server.serve', new_callable=AsyncMock) as serve:
            await start_server(TacticalRelay(), '0.0.0.0', 1145, allow_plain_transport=True)
            self.assertEqual(serve.await_args.args[1:], ('0.0.0.0', 1145))
            self.assertIsNone(serve.await_args.kwargs['ssl'])
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            await start_server(TacticalRelay('host token'), '0.0.0.0', ssl_context=context)
            self.assertIs(serve.await_args.kwargs['ssl'], context)
        for host in ('127.0.0.1', '0.0.0.0'):
            with self.assertRaisesRegex(ValueError, 'Unset WOWS_RELAY_HOST_TOKEN'):
                await start_server(TacticalRelay('host token'), host, allow_plain_transport=True)
        with self.assertRaisesRegex(ValueError, 'cannot be combined'):
            await start_server(TacticalRelay(), ssl_context=context, allow_plain_transport=True)

    async def test_plain_health_probe_does_not_take_handshake_slot(self):
        server = await self.enterAsyncContext(await start_server(
            TacticalRelay(max_handshakes=1), allow_plain_transport=True))
        port = server.sockets[0].getsockname()[1]
        self.uri = f'ws://127.0.0.1:{port}/board/relay'
        idle_socket = await self.socket()
        reader, writer = await asyncio.open_connection('127.0.0.1', port)
        try:
            writer.write(b'GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n')
            await writer.drain()
            response = await asyncio.wait_for(reader.read(), 2)
        finally:
            writer.close()
            await writer.wait_closed()
        header, body = response.split(b'\r\n\r\n')
        self.assertEqual(header.splitlines()[0], b'HTTP/1.1 200 OK')
        self.assertEqual(body, b'ok\n')
        await send(idle_socket, **HOST)
        self.assertEqual(await receive(idle_socket), {'type': 'ready'})

    async def test_total_guest_capacity_shared_and_released(self):
        await self.start(max_total_guests=1)
        first = await self.host()
        second_room = '2' * 64
        second = await self.host(room=second_room)
        guest, peer = await self.guest(first)
        await self.assert_rejected(await self.socket({**JOIN, 'room': second_room}), 'relay full')
        await guest.close()
        self.assertEqual(await receive(first), {'type': 'peer_left', 'peer': peer})
        await self.guest(second, second_room)
