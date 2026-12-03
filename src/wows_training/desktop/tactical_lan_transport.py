"""IPv4 on-link room discovery and certificate-pinned WebSockets for tactical boards."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
import json
import math
import re
import secrets

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import (
    QAbstractSocket, QHostAddress, QNetworkInterface, QNetworkProxy, QSsl, QSslCertificate,
    QSslConfiguration, QSslKey, QSslSocket, QUdpSocket,
)
from PySide6.QtWebSockets import QWebSocket, QWebSocketServer


MAX_MESSAGE_BYTES = 4 * 1024 * 1024
_DISCOVERY_PORT = 49736
_PROTOCOL = 'WOWSBOARD-LAN-1'
_CODE = re.compile(r'[A-Z0-9-]{4,64}', re.ASCII)
_INVITE = re.compile(r'wows-lan://([0-9.]{7,15}):([0-9]{1,5})/#([0-9a-f]{64})', re.ASCII)
_LOCAL_RANGES = tuple(map(IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16',
                                        '169.254.0.0/16', '127.0.0.0/8')))


def _interfaces():
    """Prefer a running physical LAN adapter. Loopback also supports single-PC rooms."""
    addresses = []
    for adapter in QNetworkInterface.allInterfaces():
        flags = adapter.flags()
        if not flags & QNetworkInterface.InterfaceFlag.IsUp or not flags & QNetworkInterface.InterfaceFlag.IsRunning:
            continue
        physical = adapter.type() in (QNetworkInterface.InterfaceType.Ethernet, QNetworkInterface.InterfaceType.Wifi)
        for entry in adapter.addressEntries():
            if entry.ip().protocol() != QAbstractSocket.NetworkLayerProtocol.IPv4Protocol or entry.prefixLength() <= 0:
                continue
            interface = IPv4Interface(f'{entry.ip().toString()}/{entry.prefixLength()}')
            if any(interface.ip in network for network in _LOCAL_RANGES):
                addresses.append((interface.ip.is_loopback, not physical, interface.ip.is_link_local, interface))
    return [item[-1] for item in sorted(addresses)]


def _parse_invite(invite, interfaces):
    match = _INVITE.fullmatch(invite)
    if not match:
        raise ValueError('局域网邀请格式无效')
    address, port, pin = match.groups()
    destination = IPv4Address(address)
    if not 1 <= int(port) <= 65535 or not any(
        destination in iface.network and (destination == iface.ip or
        destination not in (iface.network.network_address, iface.network.broadcast_address))
        for iface in interfaces
    ) or not any(destination in network for network in _LOCAL_RANGES):
        raise ValueError('邀请地址不在当前局域网内')
    return address, int(port), pin


def _mac(code, value):
    return hmac.new(code.encode('ascii'), value.encode('ascii'), hashlib.sha256).hexdigest()


def _packets(sock):
    while sock.hasPendingDatagrams():
        size = sock.pendingDatagramSize()
        packet = sock.receiveDatagram(512)
        if 0 < size <= 512 and packet.isValid():
            try:
                yield bytes(packet.data()).decode('ascii'), packet.senderAddress(), packet.senderPort()
            except UnicodeDecodeError:
                pass


def _make_identity(address):
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    except ImportError as exc:
        raise RuntimeError('创建加密房间需要安装桌面依赖 cryptography') from exc

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(address))])
    now = datetime.now(timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=30))
                   .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
                   .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                   .sign(key, hashes.SHA256()))
    der = certificate.public_bytes(serialization.Encoding.DER)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption())
    ssl = _tls_configuration()
    ssl.setLocalCertificate(QSslCertificate(der, QSsl.EncodingFormat.Der))
    ssl.setPrivateKey(QSslKey(private, QSsl.KeyAlgorithm.Rsa))
    if ssl.localCertificate().isNull() or ssl.privateKey().isNull():
        raise RuntimeError('无法初始化房间 TLS 证书')
    return ssl, hashlib.sha256(der).hexdigest()


def _tls_configuration():
    if not QSslSocket.supportsSsl():
        raise RuntimeError('当前 Qt 运行环境缺少 TLS 支持')
    ssl = QSslConfiguration.defaultConfiguration()
    ssl.setProtocol(QSsl.SslProtocol.TlsV1_2OrLater)
    # The invitation pins the exact leaf DER. No CA trust or client certificate is used.
    ssl.setPeerVerifyMode(QSslSocket.PeerVerifyMode.VerifyNone)
    return ssl


def _configure_socket(socket):
    socket.setMaxAllowedIncomingFrameSize(MAX_MESSAGE_BYTES)
    socket.setMaxAllowedIncomingMessageSize(MAX_MESSAGE_BYTES)
    socket.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))


def _receive(socket, raw, deliver):
    def finite(value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError
        return result

    try:
        payload = json.loads(raw, parse_float=finite, parse_constant=finite)
        if not isinstance(payload, dict):
            raise ValueError
    except (ValueError, RecursionError):
        socket.abort()
        return
    deliver(payload)


def _send(socket, payload):
    if socket is None or socket.state() != QAbstractSocket.SocketState.ConnectedState or not isinstance(payload, dict):
        return False
    try:
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        size = len(raw.encode('utf-8'))
    except (TypeError, ValueError, RecursionError):
        return False
    if size > MAX_MESSAGE_BYTES:
        return False
    if socket.bytesToWrite() > 2 * MAX_MESSAGE_BYTES:
        socket.abort()
        return False
    return socket.sendTextMessage(raw) == size


class LanServer(QObject):
    message = Signal(str, object)
    peer_connected = Signal(str)
    peer_disconnected = Signal(str)
    error = Signal(str)

    def __init__(self, room_code: str, parent=None):
        super().__init__(parent)
        self.room_code = room_code.strip().upper()
        if not _CODE.fullmatch(self.room_code):
            raise ValueError('房间号格式无效')
        self.port = 0
        self.invite = ''
        self._server = None
        self._discovery = None
        self._peers = {}

    def start(self, bind_address: str | None = None, port: int = 0) -> str:
        if self._server:
            raise RuntimeError('房间已开启')
        interfaces = _interfaces()
        iface = next((i for i in interfaces if bind_address is None or str(i.ip) == bind_address), None)
        if iface is None or not 0 <= port <= 65535:
            raise ValueError('未找到可用的局域网监听地址')
        ssl, pin = _make_identity(iface.ip)
        server = QWebSocketServer('WOWS Board', QWebSocketServer.SslMode.SecureMode, self)
        server.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        server.setSslConfiguration(ssl)
        server.setHandshakeTimeout(7000)
        server.newConnection.connect(self._accept)
        if not server.listen(QHostAddress(str(iface.ip)), port):
            server.deleteLater()
            raise RuntimeError(f'无法监听局域网地址：{server.errorString()}')
        self._server = server
        self._iface = iface
        self.port = server.serverPort()
        self.invite = f'wows-lan://{iface.ip}:{self.port}/#{pin}'
        self._discovery = QUdpSocket(self)
        self._discovery.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        bind = QHostAddress.SpecialAddress.LocalHost if iface.ip.is_loopback else QHostAddress.SpecialAddress.AnyIPv4
        flags = QAbstractSocket.BindFlag.ShareAddress | QAbstractSocket.BindFlag.ReuseAddressHint
        if self._discovery.bind(QHostAddress(bind), _DISCOVERY_PORT, flags):
            self._discovery.readyRead.connect(self._answer_queries)
        else:
            self.error.emit('房间发现端口不可用，访客可粘贴完整邀请加入')
        return self.invite

    def _answer_queries(self):
        for data, sender, port in _packets(self._discovery):
            if IPv4Address(sender.toIPv4Address()) not in self._iface.network:
                continue
            parts = data.split()
            if len(parts) != 4 or parts[:2] != [_PROTOCOL, 'FIND'] or not re.fullmatch('[0-9a-f]{32}', parts[2]):
                continue
            challenge = ' '.join(parts[:3])
            if not hmac.compare_digest(_mac(self.room_code, challenge), parts[3]):
                continue
            offer = f'{_PROTOCOL} OFFER {parts[2]} {self.invite}'
            self._discovery.writeDatagram(f'{offer} {_mac(self.room_code, offer)}'.encode('ascii'), sender, port)

    def _allows_peer(self, address):
        return IPv4Address(address.toIPv4Address()) in self._iface.network

    def _accept(self):
        while self._server and self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if not socket:
                continue
            socket.setParent(self)
            if not self._allows_peer(socket.peerAddress()) or len(self._peers) >= 64:
                socket.abort()
                socket.deleteLater()
                continue
            _configure_socket(socket)
            peer = secrets.token_hex(12)
            self._peers[peer] = socket
            socket.disconnected.connect(lambda p=peer: self._lost(p))
            socket.textMessageReceived.connect(lambda raw, s=socket, p=peer: _receive(
                s, raw, lambda payload: self.message.emit(p, payload)))
            socket.binaryMessageReceived.connect(lambda unused, s=socket: s.abort())
            self.peer_connected.emit(peer)

    def _lost(self, peer):
        socket = self._peers.pop(peer, None)
        if socket:
            socket.deleteLater()
            self.peer_disconnected.emit(peer)

    def send(self, peer_id, payload):
        return _send(self._peers.get(peer_id), payload)

    def disconnect(self, peer_id):
        socket = self._peers.get(peer_id)
        if socket:
            socket.close()

    def close(self):
        if self._discovery:
            self._discovery.close()
            self._discovery.deleteLater()
            self._discovery = None
        if self._server:
            self._server.close()
            self._server.deleteLater()
            self._server = None
        for peer, socket in list(self._peers.items()):
            socket.close()
            self._lost(peer)
        self.port = 0
        self.invite = ''


class LanClient(QObject):
    connected = Signal()
    message = Signal(object)
    disconnected = Signal()
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.invite = ''
        self._socket = None
        self._discovery = None
        self._ready = False
        self._deadline = QTimer(self)
        self._deadline.setSingleShot(True)
        self._deadline.timeout.connect(lambda: self._fail('局域网连接超时，可尝试粘贴完整邀请'))
        self._retry = QTimer(self)
        self._retry.setInterval(650)
        self._retry.timeout.connect(self._query)

    def join(self, code_or_invite: str):
        self.close()
        self.invite = ''
        value = code_or_invite.strip()
        self._interfaces = _interfaces()
        if _CODE.fullmatch(value.upper()):
            self._code = value.upper()
            self._nonce = secrets.token_hex(16)
            self._discovery = QUdpSocket(self)
            self._discovery.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
            if not self._discovery.bind(QHostAddress(QHostAddress.SpecialAddress.AnyIPv4), 0):
                self._fail('无法启动局域网发现')
                return
            self._discovery.readyRead.connect(self._read_offers)
            self._deadline.start(5000)
            self._retry.start()
            self._query()
        else:
            self._connect_invite(value)

    def _query(self):
        frame = f'{_PROTOCOL} FIND {self._nonce}'
        request = f'{frame} {_mac(self._code, frame)}'.encode('ascii')
        targets = {iface.ip for iface in self._interfaces}
        targets.update(iface.network.broadcast_address for iface in self._interfaces
                       if not iface.ip.is_loopback and iface.network.prefixlen < 31)
        for address in targets:
            self._discovery.writeDatagram(request, QHostAddress(str(address)), _DISCOVERY_PORT)

    def _read_offers(self):
        for data, sender, _ in _packets(self._discovery):
            parts = data.split()
            if len(parts) != 5 or parts[:3] != [_PROTOCOL, 'OFFER', self._nonce]:
                continue
            if not hmac.compare_digest(_mac(self._code, ' '.join(parts[:4])), parts[4]):
                continue
            try:
                address, _, _ = _parse_invite(parts[3], self._interfaces)
            except ValueError:
                continue
            if IPv4Address(address) != IPv4Address(sender.toIPv4Address()):
                continue
            self._stop_discovery()
            self._connect_invite(parts[3])
            return

    def _connect_invite(self, invite):
        try:
            address, port, pin = _parse_invite(invite, self._interfaces)
            ssl = _tls_configuration()
        except (ValueError, RuntimeError) as exc:
            self._fail(str(exc))
            return
        socket = QWebSocket(parent=self)
        self._socket = socket
        _configure_socket(socket)
        socket.setSslConfiguration(ssl)
        socket.connected.connect(lambda: self._verify(socket, pin, invite))
        socket.disconnected.connect(lambda: self._closed(socket))
        socket.errorOccurred.connect(lambda unused: self._socket_error(socket))
        socket.textMessageReceived.connect(lambda raw: self._read_message(socket, raw))
        socket.binaryMessageReceived.connect(lambda unused: socket.abort())
        self._deadline.start(7000)
        socket.open(QUrl(f'wss://{address}:{port}/'))

    def _verify(self, socket, pin, invite):
        if socket is not self._socket:
            return
        certificate = socket.sslConfiguration().peerCertificate()
        if certificate.isNull() or not hmac.compare_digest(hashlib.sha256(bytes(certificate.toDer())).hexdigest(), pin):
            self._fail('房主证书指纹不匹配，连接已关闭')
            return
        self.invite = invite
        self._deadline.stop()
        self._ready = True
        self.connected.emit()

    def _read_message(self, socket, raw):
        if socket is self._socket and self._ready:
            _receive(socket, raw, self.message.emit)

    def _socket_error(self, socket):
        if socket is self._socket:
            self._fail(socket.errorString())

    def _closed(self, socket):
        if socket is self._socket:
            self.close()

    def _fail(self, message):
        active = self._reset()
        self.error.emit(message)
        if active and self._socket is None and self._discovery is None:
            self.disconnected.emit()

    def send(self, payload):
        return self._ready and _send(self._socket, payload)

    def _stop_discovery(self):
        self._retry.stop()
        if self._discovery:
            self._discovery.close()
            self._discovery.deleteLater()
            self._discovery = None

    def _reset(self):
        active = self._socket is not None or self._discovery is not None
        self._ready = False
        self._deadline.stop()
        self._stop_discovery()
        socket, self._socket = self._socket, None
        if socket:
            socket.abort()
            socket.deleteLater()
        return active

    def close(self):
        if self._reset():
            self.disconnected.emit()
