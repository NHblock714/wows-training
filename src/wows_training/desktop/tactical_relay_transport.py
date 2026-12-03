"""Desktop WebSocket relay with a separate, room-authenticated TLS channel for each guest."""
from __future__ import annotations

import base64
import hmac
from ipaddress import ip_address
import json
import re

from PySide6.QtCore import QCoreApplication, QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QAbstractSocket, QNetworkProxy, QSsl, QSslSocket
from PySide6.QtWebSockets import QWebSocket

from .tactical_relay_tunnel import (
    MAX_CHUNK_BYTES, MAX_MESSAGE_BYTES, Tunnel, TunnelIdentityError, client_context, encode_message, room_lookup,
    room_proof, server_identity,
)


_CODE = re.compile(r'[0-9A-HJKMNP-TV-Z]{20}', re.ASCII)
_HEX = re.compile(r'[0-9a-f]{64}', re.ASCII)
_PEER = re.compile(r'[0-9a-f]{24}', re.ASCII)
_SCHEMES = {'wss': 'wows-relay', 'ws': 'wows-relay+ws'}
_MANAGED_HOST = 'owl5.vipi9.top'
_MANAGED_PORT = 15125
DEFAULT_TACTICAL_RELAY_URL = f'ws://{_MANAGED_HOST}:{_MANAGED_PORT}/'
_ERRORS = {
    'invalid host token': '中继建房令牌无效',
    'room already exists': '中继房间号已被使用',
    'relay busy': '中继服务正忙',
    'relay full': '中继房间数量已满',
    'room unavailable': '中继上找不到此房间',
    'room full': '中继房间人数已满',
    'handshake timed out': '中继握手超时',
}


def _code(value):
    if not isinstance(value, str) or len(value) > 64 or not value.isascii():
        raise ValueError('中继房间号格式无效')
    code = value.strip().replace('-', '').upper()
    if not _CODE.fullmatch(code):
        raise ValueError('中继房间号应为 20 位')
    return code


def normalize_relay_url(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 1024:
        raise ValueError('请输入战术室服务器地址')
    value = value.strip()
    url = QUrl(value, QUrl.ParsingMode.StrictMode)
    if (not url.isValid() or url.scheme() not in _SCHEMES or not url.host() or
            url.port() == 0 or '@' in url.authority() or url.hasQuery() or url.hasFragment() or
            '\\' in value or any(ord(character) < 32 for character in value)):
        raise ValueError('服务器地址格式无效，请填写无账号、查询参数与片段的 WebSocket 地址')
    if not url.path():
        url.setPath('/')
    if url.scheme() == 'ws':
        if url.host() == 'localhost':
            url.setHost('127.0.0.1')
        try:
            local = ip_address(url.host()).is_loopback
        except ValueError:
            local = False
        managed = url.host() == _MANAGED_HOST and url.port() == _MANAGED_PORT and url.path() == '/'
        if not (local or managed):
            raise ValueError('自定义公网服务器请使用 WSS 地址')
    canonical = bytes(url.toEncoded()).decode('ascii')
    if len(canonical) > 1024:
        raise ValueError('中继地址过长')
    return canonical


def _invite(url, code):
    scheme, rest = url.split('://', 1)
    return f'{_SCHEMES[scheme]}://{rest}#{code}'


def parse_relay_invite(value):
    if not isinstance(value, str) or len(value) > 1100:
        raise ValueError('中继邀请格式无效')
    scheme, sep, rest = value.strip().partition('://')
    target, fragment, code = rest.partition('#')
    for protocol, invite_scheme in _SCHEMES.items():
        if scheme.lower() == invite_scheme and sep and fragment:
            return normalize_relay_url(f'{protocol}://{target}'), _code(code)
    raise ValueError('中继邀请格式无效')


def _chunk(frame):
    data = frame.get('data')
    if not isinstance(data, str) or len(data) > 4 * ((MAX_CHUNK_BYTES + 2) // 3):
        raise ValueError('中继数据块无效')
    raw = base64.b64decode(data, validate=True)
    if not 0 < len(raw) <= MAX_CHUNK_BYTES:
        raise ValueError('中继数据块无效')
    return raw


class _RelayEndpoint(QObject):
    disconnected = Signal()
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.invite = ''
        self._socket = None
        self._deadline = QTimer(self)
        self._deadline.setSingleShot(True)
        self._deadline.timeout.connect(lambda: self._finish('中继连接超时'))

    def _open(self, endpoint, hello):
        socket = QWebSocket(parent=self)
        socket.setMaxAllowedIncomingFrameSize(128 * 1024)
        socket.setMaxAllowedIncomingMessageSize(128 * 1024)
        if endpoint.startswith('wss:'):
            if not QSslSocket.supportsSsl():
                socket.deleteLater()
                raise RuntimeError('当前 Qt 运行环境缺少 TLS 支持')
            config = socket.sslConfiguration()
            config.setPeerVerifyMode(QSslSocket.PeerVerifyMode.VerifyPeer)
            config.setProtocol(QSsl.SslProtocol.TlsV1_2OrLater)
            socket.setSslConfiguration(config)
        else:
            socket.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self._socket = socket
        socket.connected.connect(lambda: self._hello(socket, hello))
        socket.disconnected.connect(lambda: self._end_socket(socket))
        socket.errorOccurred.connect(lambda _: self._end_socket(socket, socket.errorString()))
        socket.binaryMessageReceived.connect(lambda _: self._end_socket(socket, '中继消息格式无效'))
        socket.textMessageReceived.connect(lambda raw: self._read(socket, raw))
        self._deadline.start(12000)
        socket.open(QUrl(endpoint))

    def _hello(self, socket, hello):
        if socket is self._socket and not self._packet(hello):
            self._finish('中继握手发送失败')

    def _end_socket(self, socket, reason=None):
        if socket is self._socket:
            self._finish(reason)

    def _read(self, socket, raw):
        if socket is not self._socket:
            return
        try:
            frame = json.loads(raw)
            if not isinstance(frame, dict) or not isinstance(frame.get('type'), str):
                raise ValueError
            if frame['type'] == 'error':
                self._finish(_ERRORS.get(str(frame.get('reason')), '中继拒绝了请求'))
            elif frame['type'] == 'closed':
                self._finish('中继房间连接已关闭')
            else:
                self._handle(frame)
        except TunnelIdentityError as error:
            self._finish(str(error))
        except (ValueError, TypeError, RecursionError, OSError):
            self._finish('中继消息或加密握手无效')

    def _packet(self, frame):
        socket = self._socket
        if socket is None or socket.state() != QAbstractSocket.SocketState.ConnectedState:
            return False
        raw = json.dumps(frame, separators=(',', ':'))
        return socket.sendTextMessage(raw) == len(raw)

    def _flush(self, tunnel, peer):
        for chunk in tunnel.ciphertext():
            frame = {'type': 'data', 'data': base64.b64encode(chunk).decode('ascii')}
            if peer is not None:
                frame['peer'] = peer
            if not self._packet(frame):
                raise OSError('中继连接写入失败')

    def _send(self, tunnel, payload, peer=None):
        if self._socket is None or tunnel is None or not tunnel.ready:
            return False
        try:
            frame = encode_message(payload)
        except (TypeError, ValueError, RecursionError):
            return False
        try:
            if self._socket.bytesToWrite() > 8 * MAX_MESSAGE_BYTES:
                raise OSError('中继发送队列已满')
            tunnel.write(frame)
            self._flush(tunnel, peer)
        except (ValueError, OSError):
            if peer is None:
                self._finish('中继消息发送失败')
            else:
                self.disconnect(peer)
            return False
        return True

    def _finish(self, reason=None, *, graceful=False):
        socket, self._socket = self._socket, None
        if socket is None:
            return
        self._deadline.stop()
        if graceful and socket.state() == QAbstractSocket.SocketState.ConnectedState:
            # Allow queued leave/closed frames to reach the relay even if the controller is deleted.
            socket.setParent(QCoreApplication.instance())
            socket.disconnected.connect(socket.deleteLater)
            QTimer.singleShot(3000, socket, socket.deleteLater)
            socket.close()
        else:
            socket.abort()
            socket.deleteLater()
        self._clear()
        if reason:
            self.error.emit(reason)
        if self._socket is None:
            self.disconnected.emit()

    def close(self):
        self._finish(graceful=True)


class RelayServer(_RelayEndpoint):
    ready = Signal()
    message = Signal(str, object)
    peer_connected = Signal(str)
    peer_disconnected = Signal(str)

    def __init__(self, room_code, relay_url, host_token=None, parent=None):
        super().__init__(parent)
        self.room_code = _code(room_code)
        self.relay_url = normalize_relay_url(relay_url)
        if host_token is not None and (not isinstance(host_token, str) or len(host_token) > 512):
            raise ValueError('中继建房令牌无效')
        if host_token and self.relay_url == DEFAULT_TACTICAL_RELAY_URL:
            raise ValueError('此映射服务器使用房间加密通道，管理令牌需通过 WSS 发送')
        self._token = host_token
        self._registered = False
        self._peers = {}
        self._handshakes = {}
        self._context = None
        self._pin = ''

    def start(self):
        if self._socket is not None:
            raise RuntimeError('中继房间已开启')
        self._context, self._pin = server_identity()
        hello = {'type': 'host', 'room': room_lookup(self.room_code), 'pin': self._pin,
                 'proof': room_proof(self.room_code, self._pin, 'host').hex()}
        if self._token:
            hello['token'] = self._token
        self.invite = _invite(self.relay_url, self.room_code)
        self._open(self.relay_url, hello)
        return self.invite

    def _handle(self, frame):
        kind = frame['type']
        if not self._registered:
            if kind != 'ready':
                raise ValueError
            self._deadline.stop()
            self._registered = True
            self.ready.emit()
            return
        peer = frame.get('peer')
        if not isinstance(peer, str) or not _PEER.fullmatch(peer):
            raise ValueError
        if kind == 'peer_joined':
            if peer in self._peers or len(self._peers) >= 64:
                self.disconnect(peer)
                return
            self._peers[peer] = Tunnel(self._context, self.room_code, self._pin, server=True)
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self.disconnect(peer))
            self._handshakes[peer] = timer
            timer.start(10000)
        elif kind == 'peer_left':
            self._drop(peer)
        elif kind == 'data':
            tunnel = self._peers.get(peer)
            if tunnel is None:
                return  # Queued data may follow a local disconnect.
            try:
                messages = list(tunnel.feed(_chunk(frame)))
                self._flush(tunnel, peer)
            except (ValueError, OSError, RecursionError):
                self.disconnect(peer)
                return
            if tunnel.ready and self._stop_handshake(peer):
                self.peer_connected.emit(peer)
            for message in messages:
                if self._peers.get(peer) is tunnel:
                    self.message.emit(peer, message)
        else:
            raise ValueError

    def _stop_handshake(self, peer):
        timer = self._handshakes.pop(peer, None)
        if timer is None:
            return False
        timer.stop()
        timer.deleteLater()
        return True

    def _drop(self, peer):
        pending = self._stop_handshake(peer)
        if self._peers.pop(peer, None) is not None and not pending:
            self.peer_disconnected.emit(peer)

    def _clear(self):
        self._registered = False
        self._context = None
        self.invite = ''
        for peer in tuple(self._peers):
            self._drop(peer)

    def send(self, peer_id, payload):
        return self._send(self._peers.get(peer_id), payload, peer_id)

    def disconnect(self, peer_id):
        if isinstance(peer_id, str) and _PEER.fullmatch(peer_id):
            self._packet({'type': 'disconnect', 'peer': peer_id})
            self._drop(peer_id)


class RelayClient(_RelayEndpoint):
    connected = Signal()
    message = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tunnel = None
        self._code = ''
        self._target = ''

    def join(self, code_or_invite, relay_url=None):
        self.close()
        self.invite = ''
        if isinstance(code_or_invite, str) and '://' in code_or_invite:
            endpoint, code = parse_relay_invite(code_or_invite)
        else:
            endpoint, code = normalize_relay_url(relay_url), _code(code_or_invite)
        self._code = code
        self._target = _invite(endpoint, code)
        self._open(endpoint, {'type': 'join', 'room': room_lookup(code)})

    def _handle(self, frame):
        if self._tunnel is None:
            pin, proof = frame.get('pin'), frame.get('proof')
            if (frame['type'] != 'ready' or not isinstance(pin, str) or not _HEX.fullmatch(pin)
                    or not isinstance(proof, str) or not _HEX.fullmatch(proof)
                    or not hmac.compare_digest(room_proof(self._code, pin, 'host').hex(), proof)):
                self._finish('房间号与房主证书签名不匹配')
                return
            self._tunnel = Tunnel(client_context(), self._code, pin, server=False)
            data = b''
        elif frame['type'] == 'data':
            data = _chunk(frame)
        else:
            raise ValueError
        tunnel = self._tunnel
        was_ready = tunnel.ready
        messages = list(tunnel.feed(data))
        self._flush(tunnel, None)
        if tunnel.ready and not was_ready:
            self._deadline.stop()
            self.invite = self._target
            self.connected.emit()
        for message in messages:
            if self._tunnel is tunnel:
                self.message.emit(message)

    def send(self, payload):
        return self._send(self._tunnel, payload)

    def _clear(self):
        self._tunnel = None
        self._code = self._target = ''
