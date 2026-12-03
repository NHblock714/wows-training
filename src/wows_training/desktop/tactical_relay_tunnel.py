"""Per-guest TLS and length-prefixed board messages, independent of the relay socket."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import math
from pathlib import Path
import secrets
import ssl
import tempfile


MAX_CHUNK_BYTES = 64 * 1024
MAX_MESSAGE_BYTES = 4 * 1024 * 1024


class TunnelIdentityError(ValueError):
    """The peer failed room authentication."""


def room_lookup(code):
    return hashlib.sha256(code.encode('ascii')).hexdigest()


def room_proof(code, pin, purpose):
    statement = f'WOWSBOARD-RELAY-1 {purpose} {room_lookup(code)} {pin}'
    return hmac.digest(code.encode('ascii'), statement.encode('ascii'), 'sha256')


def server_identity():
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
    except ImportError as exc:
        raise RuntimeError('创建加密房间需要安装桌面依赖 cryptography') from exc

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'WOWS Board')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=30))
            .sign(key, hashes.SHA256()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.num_tickets = 0
    # load_cert_chain requires a file. Keep the temporary private key encrypted even on disk.
    passphrase = secrets.token_hex(32).encode('ascii')
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(passphrase))
    with tempfile.TemporaryDirectory(prefix='wows-relay-') as directory:
        pem = Path(directory) / 'identity.pem'
        pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + private)
        context.load_cert_chain(pem, password=passphrase)
    return context, cert.fingerprint(hashes.SHA256()).hex()


def client_context():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.check_hostname = False
    # The room-code-authenticated pin is checked immediately after the TLS handshake.
    context.verify_mode = ssl.CERT_NONE
    return context


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('无效数值')
    return number


def encode_message(payload):
    if not isinstance(payload, dict):
        raise ValueError('房间消息格式无效')
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ValueError('房间消息过大')
    return len(raw).to_bytes(4, 'big') + raw


class Tunnel:
    def __init__(self, context, code, pin, *, server):
        self.server = server
        self.pin = pin
        self._guest_proof = room_proof(code, pin, 'guest')
        self._input = ssl.MemoryBIO()
        self._output = ssl.MemoryBIO()
        self._tls = context.wrap_bio(self._input, self._output, server_side=server)
        self._handshake_done = False
        self._buffer = bytearray()
        self.ready = False

    def ciphertext(self):
        while self._output.pending:
            yield self._output.read(MAX_CHUNK_BYTES)

    def write(self, frame):
        if not self.ready:
            raise ValueError('房间加密连接尚未就绪')
        if self._tls.write(frame) != len(frame):
            raise OSError('房间消息写入失败')

    def feed(self, data):
        """Advance TLS, verify identity and yield complete application messages in order."""
        self._input.write(data)
        if not self._handshake_done:
            try:
                self._tls.do_handshake()
            except ssl.SSLWantReadError:
                return
            self._handshake_done = True
            if not self.server:
                der = self._tls.getpeercert(binary_form=True)
                if not der or not hmac.compare_digest(hashlib.sha256(der).hexdigest(), self.pin):
                    raise TunnelIdentityError('房主证书指纹不匹配')
                # Only a room-code holder can register as a guest, even if the relay initiates TLS.
                self._tls.write(self._guest_proof)
                self.ready = True
        while True:
            try:
                chunk = self._tls.read(MAX_CHUNK_BYTES)
            except ssl.SSLWantReadError:
                return
            if not chunk:
                raise ValueError('房间加密连接已关闭')
            self._buffer.extend(chunk)
            if not self.ready:
                size = len(self._guest_proof)
                if len(self._buffer) < size:
                    continue
                if not hmac.compare_digest(self._buffer[:size], self._guest_proof):
                    raise TunnelIdentityError('访客房间号验证失败')
                del self._buffer[:size]
                self.ready = True
            while len(self._buffer) >= 4:
                size = int.from_bytes(self._buffer[:4], 'big')
                if not 0 < size <= MAX_MESSAGE_BYTES:
                    raise ValueError('房间消息大小无效')
                if len(self._buffer) < 4 + size:
                    break
                raw = self._buffer[4:4 + size].decode('utf-8')
                del self._buffer[:4 + size]
                payload = json.loads(raw, parse_float=_finite, parse_constant=_finite)
                if not isinstance(payload, dict):
                    raise ValueError('房间消息格式无效')
                yield payload
