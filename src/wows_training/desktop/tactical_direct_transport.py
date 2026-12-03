"""Direct TCP/TLS tactical rooms with out-of-band, certificate-pinned invitations."""
from __future__ import annotations

import base64
import hashlib
import hmac
from ipaddress import IPv4Address, ip_address, ip_network
import json
import re

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QHostAddress, QNetworkInterface, QNetworkProxy
from PySide6.QtWebSockets import QWebSocket, QWebSocketServer

from .tactical_lan_transport import (
    LanServer, _configure_socket, _make_identity, _receive, _send, _tls_configuration,
)


_SCHEME = 'wows-direct://'
_MAX_ENDPOINTS = 8
_MAX_INVITE_LENGTH = 2048
_RACE_INTERVAL_MS = 200
_CONNECT_TIMEOUT_MS = 7000
_LOCAL_V4 = tuple(map(ip_network, (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10', '169.254.0.0/16',
)))
_LOCAL_V6 = ip_network('fc00::/7')


def _address(host):
    if not isinstance(host, str) or '%' in host:
        raise ValueError('直连地址须为 IPv4 或 IPv6 地址')
    address = ip_address(host)
    if address.is_multicast or address.is_unspecified:
        raise ValueError('直连地址须为单播地址')
    if address.version == 6 and address.ipv4_mapped is not None:
        raise ValueError('请直接使用 IPv4 地址')
    if address.is_loopback or (address.is_global and not address.is_reserved):
        return address
    if isinstance(address, IPv4Address) and any(address in network for network in _LOCAL_V4):
        return address
    if address.version == 6 and address in _LOCAL_V6:
        return address
    raise ValueError('无效或不可跨设备使用的直连地址')


def _endpoint(host, port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('无效的直连端口')
    return str(_address(host)), port


def _encode_invite(endpoints, pin):
    raw = json.dumps({'v': 1, 'endpoints': endpoints, 'pin': pin}, separators=(',', ':')).encode('ascii')
    return _SCHEME + base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _parse_invite(value):
    if (not isinstance(value, str) or len(value) > _MAX_INVITE_LENGTH
            or value[:len(_SCHEME)].lower() != _SCHEME):
        raise ValueError('直连邀请格式无效，请粘贴完整邀请')
    token = value[len(_SCHEME):]
    if not re.fullmatch(r'[A-Za-z0-9_-]+', token):
        raise ValueError('直连邀请编码无效')
    try:
        raw = base64.urlsafe_b64decode(token + '=' * (-len(token) % 4))
        data = json.loads(raw.decode('ascii'))
    except (ValueError, RecursionError) as exc:
        raise ValueError('直连邀请编码无效') from exc
    if not isinstance(data, dict) or data.keys() != {'v', 'endpoints', 'pin'}:
        raise ValueError('直连邀请内容无效')
    if type(data['v']) is not int or data['v'] != 1:
        raise ValueError('直连邀请版本不兼容')
    pin, entries = data['pin'], data['endpoints']
    if not isinstance(pin, str) or not re.fullmatch(r'[0-9a-f]{64}', pin):
        raise ValueError('直连邀请的证书指纹无效')
    if not isinstance(entries, list) or not 1 <= len(entries) <= _MAX_ENDPOINTS:
        raise ValueError('直连邀请中的地址数量无效')
    endpoints = []
    for entry in entries:
        if not isinstance(entry, list) or len(entry) != 2:
            raise ValueError('直连邀请中的地址格式无效')
        endpoint = _endpoint(*entry)
        if endpoint not in endpoints:
            endpoints.append(endpoint)
    return endpoints, pin


def _interface_addresses(family=None):
    addresses = {}
    for adapter in QNetworkInterface.allInterfaces():
        flags = adapter.flags()
        if not flags & QNetworkInterface.InterfaceFlag.IsUp or not flags & QNetworkInterface.InterfaceFlag.IsRunning:
            continue
        physical = adapter.type() in (QNetworkInterface.InterfaceType.Ethernet, QNetworkInterface.InterfaceType.Wifi)
        for entry in adapter.addressEntries():
            try:
                address = _address(entry.ip().toString())
            except ValueError:
                continue
            if address.is_loopback or (family is not None and address.version != family):
                continue
            rank = (not address.is_global, not physical, address.is_link_local, entry.isTemporary(), address.version)
            addresses[address] = min(rank, addresses.get(address, rank))
    if not addresses:
        return [ip_address('::1' if family == 6 else '127.0.0.1')]
    return sorted(addresses, key=addresses.get)


class DirectServer(LanServer):
    """Use the LAN peer limit and message framing on a listener reachable across networks."""

    def __init__(self, room_code, parent=None):
        super().__init__(room_code, parent)
        self._pin = ''
        self._local_endpoints = []
        self._mapped_endpoints = []
        self._published = []

    def start(self, bind_address=None, port=0):
        if self._server:
            raise RuntimeError('房间已开启')
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError('无效的直连监听端口')
        bind = ip_address(bind_address) if bind_address is not None else None
        if bind is not None and not bind.is_unspecified:
            addresses = [_address(str(bind))]
        else:
            addresses = _interface_addresses(bind.version if bind is not None else None)
        ssl, pin = _make_identity(addresses[0])
        server = QWebSocketServer('WOWS Board Direct', QWebSocketServer.SslMode.SecureMode, self)
        server.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        server.setSslConfiguration(ssl)
        server.setHandshakeTimeout(_CONNECT_TIMEOUT_MS)
        server.setMaxPendingConnections(64)
        server.newConnection.connect(self._accept)
        listen = QHostAddress(str(bind)) if bind is not None else QHostAddress(QHostAddress.SpecialAddress.Any)
        if not server.listen(listen, port):
            # IPv4-only systems may not support Qt's dual-stack wildcard.
            if bind is not None or not server.listen(QHostAddress(QHostAddress.SpecialAddress.AnyIPv4), port):
                reason = server.errorString()
                server.deleteLater()
                raise RuntimeError(f'无法监听直连房间端口：{reason}')
            addresses = _interface_addresses(4)
        self._server, self._pin = server, pin
        self.port = server.serverPort()
        self._local_endpoints = [(str(address), self.port) for address in addresses]
        return self._refresh_invite()

    def _allows_peer(self, address):
        return True

    def disconnect(self, peer_id):
        # PySide exposes QObject.disconnect ahead of inherited Python methods of this name.
        LanServer.disconnect(self, peer_id)

    @property
    def has_public_endpoint(self):
        return any(ip_address(host).is_global for host, _ in self._published)

    @property
    def has_public_ipv4(self):
        return any(ip_address(host).is_global and ip_address(host).version == 4 for host, _ in self._published)

    def _refresh_invite(self):
        endpoints = list(dict.fromkeys(self._mapped_endpoints + self._local_endpoints))
        public = [entry for entry in endpoints if ip_address(entry[0]).is_global]
        private = [entry for entry in endpoints if not ip_address(entry[0]).is_global]
        # Preserve a same-LAN fallback even on adapters with numerous temporary IPv6 addresses.
        self._published = (public[:_MAX_ENDPOINTS - bool(private)] + private)[:_MAX_ENDPOINTS]
        self.invite = _encode_invite(self._published, self._pin)
        return self.invite

    def add_public_endpoint(self, ip, port):
        if self._server is None:
            raise RuntimeError('直连房间尚未开启')
        endpoint = _endpoint(ip, port)
        if not ip_address(endpoint[0]).is_global:
            raise ValueError('路由器返回的地址不是公网地址')
        if endpoint not in self._mapped_endpoints:
            self._mapped_endpoints.insert(0, endpoint)
            del self._mapped_endpoints[_MAX_ENDPOINTS:]
        return self._refresh_invite()

    def remove_public_endpoint(self, ip, port):
        endpoint = _endpoint(ip, port)
        if endpoint in self._mapped_endpoints:
            self._mapped_endpoints.remove(endpoint)
            return self._refresh_invite()
        return self.invite

    def close(self):
        super().close()
        self._local_endpoints.clear()
        self._mapped_endpoints.clear()
        self._published.clear()
        self._pin = ''


class DirectClient(QObject):
    connected = Signal()
    message = Signal(object)
    disconnected = Signal()
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.invite = ''
        self._target = self._pin = ''
        self._ssl = None
        self._socket = None
        self._remaining = []
        self._attempts = set()
        self._pin_failed = False
        self._stagger = QTimer(self, singleShot=True, interval=_RACE_INTERVAL_MS)
        self._stagger.timeout.connect(self._try_next)
        self._deadline = QTimer(self, singleShot=True, interval=_CONNECT_TIMEOUT_MS)
        self._deadline.timeout.connect(self._exhausted)

    def join(self, invite):
        self.close()
        self.invite = ''
        try:
            target = invite.strip() if isinstance(invite, str) else invite
            endpoints, self._pin = _parse_invite(target)
            self._ssl = _tls_configuration()
        except (ValueError, RuntimeError) as exc:
            self.error.emit(str(exc))
            return
        self._target = target
        self._remaining = endpoints
        self._pin_failed = False
        self._deadline.start()
        self._try_next()

    def _try_next(self):
        if not self._remaining:
            return
        host, port = self._remaining.pop(0)
        socket = QWebSocket(parent=self)
        self._attempts.add(socket)
        _configure_socket(socket)
        socket.setSslConfiguration(self._ssl)
        socket.connected.connect(lambda: self._verify(socket))
        socket.disconnected.connect(lambda: self._lost(socket))
        socket.errorOccurred.connect(lambda unused: self._lost(socket))
        socket.textMessageReceived.connect(lambda raw: self._read_message(socket, raw))
        socket.binaryMessageReceived.connect(lambda unused: socket.abort())
        if self._remaining:
            self._stagger.start(_RACE_INTERVAL_MS)
        url = QUrl()
        url.setScheme('wss')
        url.setHost(host)
        url.setPort(port)
        url.setPath('/')
        socket.open(url)

    def _verify(self, socket):
        if socket not in self._attempts:
            return
        cert = socket.sslConfiguration().peerCertificate()
        if cert.isNull() or not hmac.compare_digest(hashlib.sha256(bytes(cert.toDer())).hexdigest(), self._pin):
            self._pin_failed = True
            self._lost(socket)
            return
        self._attempts.remove(socket)
        self._socket = socket
        self._cancel_attempts()
        self.invite = self._target
        self.connected.emit()

    def _read_message(self, socket, raw):
        if socket is self._socket:
            _receive(socket, raw, self.message.emit)

    def _lost(self, socket):
        if socket is self._socket:
            self.close()
            return
        if socket not in self._attempts:
            return
        self._attempts.remove(socket)
        socket.abort()
        socket.deleteLater()
        if not self._attempts:
            if self._remaining:
                self._stagger.start(0)
            else:
                self._exhausted()

    def _exhausted(self):
        self._cancel_attempts()
        if self._pin_failed:
            self.error.emit('房主证书指纹不匹配，未能建立直连')
        else:
            self.error.emit('直连失败，请确认房主在线且监听端口可达')
        if self._socket is None and not self._deadline.isActive():
            self.disconnected.emit()

    def _cancel_attempts(self):
        self._deadline.stop()
        self._stagger.stop()
        self._remaining.clear()
        sockets, self._attempts = self._attempts, set()
        for socket in sockets:
            socket.abort()
            socket.deleteLater()

    def send(self, payload):
        return _send(self._socket, payload)

    def close(self):
        active = self._socket is not None or self._deadline.isActive()
        self._cancel_attempts()
        socket, self._socket = self._socket, None
        if socket is not None:
            socket.abort()
            socket.deleteLater()
        if active:
            self.disconnected.emit()
