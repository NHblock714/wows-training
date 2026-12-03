"""Best-effort temporary TCP port mapping for a directly hosted tactical room."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address, IPv4Network
import secrets
import socket
import threading
import time
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET


_LAN = tuple(map(IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))
_IGD = 'urn:schemas-upnp-org:device:InternetGatewayDevice:1'
_SERVICE_PREFIX = 'urn:schemas-upnp-org:service:'
_SERVICES = {_SERVICE_PREFIX + s for s in ('WANIPConnection:2', 'WANIPConnection:1', 'WANPPPConnection:1')}
_ENVELOPE = 'http://schemas.xmlsoap.org/soap/envelope/'
_MAX_XML = 128 * 1024
_LEASE_SECONDS = 900
_FAILURES = (OSError, HTTPException, ValueError, ET.ParseError)


def _lan_ip(value: str) -> bool:
    addr = IPv4Address(value)
    return any(addr in network for network in _LAN)


def _endpoint(url: str, responder: str) -> str:
    if not url.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in url) or '\\' in url:
        raise ValueError('Invalid device URL')
    parts = urlsplit(url)
    if (parts.scheme != 'http' or parts.hostname != responder or not _lan_ip(responder)
            or parts.username is not None or parts.password is not None or parts.fragment or parts.port == 0):
        raise ValueError('Device URL outside discovered router')
    return url


def _discover(local_ipv4: str | None) -> list[tuple[str, str]]:
    locations = []
    packet = (f'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n'
              f'MAN: "ssdp:discover"\r\nMX: 1\r\nST: {_IGD}\r\n\r\n').encode('ascii')
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        if local_ipv4:
            sock.bind((local_ipv4, 0))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(local_ipv4))
        sock.sendto(packet, ('239.255.255.250', 1900))
        deadline = time.monotonic() + 1.3
        for _ in range(32):
            remaining = deadline - time.monotonic()
            if remaining <= 0 or len(locations) >= 3:
                break
            sock.settimeout(remaining)
            try:
                data, (responder, _) = sock.recvfrom(8192)
            except TimeoutError:
                break
            lines = data.decode('latin-1').split('\r\n')
            if len(data) >= 8192 or lines[0].split()[:2] != ['HTTP/1.1', '200']:
                continue
            headers = {k.lower(): v.strip() for k, sep, v in (line.partition(':') for line in lines[1:]) if sep}
            if headers.get('st') != _IGD:
                continue
            with suppress(ValueError):
                url = _endpoint(headers.get('location', ''), responder)
                if (responder, url) not in locations:
                    locations.append((responder, url))
    return locations


def _parse_xml(raw: bytes) -> ET.Element:
    if not raw or len(raw) > _MAX_XML:
        raise ValueError('Invalid XML size')
    text = raw.decode('utf-8-sig')
    if '\0' in text or '<!DOCTYPE' in text.upper() or '<!ENTITY' in text.upper():
        raise ValueError('Invalid UPnP XML')
    return ET.fromstring(text)


def _request(url: str, local: str, deadline: float, body: bytes | None = None,
             headers: dict[str, str] | None = None) -> tuple[int, ET.Element]:
    parts = urlsplit(url)
    remaining = min(1.5, deadline - time.monotonic())
    if remaining <= 0:
        raise TimeoutError
    # Use the literal discovered address, with no redirects, proxies or DNS.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(remaining)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_DONTROUTE, 1)
        sock.bind((local, 0))
        sock.connect((parts.hostname, parts.port or 80))
        connection = HTTPConnection(parts.hostname, parts.port or 80)
        connection.sock = sock

        def expire() -> None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

        # A socket timeout alone restarts with each fragment of a slow reply.
        timer = threading.Timer(max(0, min(remaining, deadline - time.monotonic())), expire)
        timer.daemon = True
        timer.start()
        try:
            path = parts.path or '/'
            if parts.query:
                path += '?' + parts.query
            connection.request('GET' if body is None else 'POST', path, body, headers or {})
            with connection.getresponse() as response:
                if response.status not in (200, 500):
                    raise ValueError('Unexpected UPnP HTTP response')
                return response.status, _parse_xml(response.read(_MAX_XML + 1))
        finally:
            timer.cancel()
            connection.close()


class _Fault(ValueError):
    def __init__(self, code: str):
        super().__init__(f'UPnP fault {code}')
        self.code = code


@dataclass(frozen=True)
class _Gateway:
    service: str
    url: str
    local: str

    def call(self, action: str, args: dict[str, str], deadline: float) -> dict[str, str]:
        envelope = ET.Element('s:Envelope', {'xmlns:s': _ENVELOPE,
                              's:encodingStyle': 'http://schemas.xmlsoap.org/soap/encoding/'})
        command = ET.SubElement(ET.SubElement(envelope, 's:Body'), f'u:{action}', {'xmlns:u': self.service})
        for name, value in args.items():
            ET.SubElement(command, name).text = value
        status, xml = _request(self.url, self.local, deadline, ET.tostring(envelope, encoding='utf-8'), {
            'Content-Type': 'text/xml; charset="utf-8"', 'SOAPAction': f'"{self.service}#{action}"'})
        if status == 500:
            raise _Fault(xml.findtext('.//{*}errorCode', '').strip())
        result = xml.find(f'{{{_ENVELOPE}}}Body/{{{self.service}}}{action}Response')
        if result is None:
            raise ValueError('Missing UPnP action response')
        return {child.tag.rsplit('}', 1)[-1]: (child.text or '').strip() for child in result}


def _gateways(responder: str, url: str, local_ipv4: str | None, deadline: float):
    # UDP connect selects an address on this machine without sending a packet.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        if local_ipv4:
            route.bind((local_ipv4, 0))
        route.connect((responder, 1900))
        local = route.getsockname()[0]
    if not _lan_ip(local):
        return
    status, root = _request(url, local, deadline)
    if status != 200:
        return
    base = _endpoint(root.findtext('{*}URLBase') or url, responder)
    count = 0
    for node in root.iterfind('.//{*}service'):
        service = node.findtext('{*}serviceType', '').strip()
        control = node.findtext('{*}controlURL', '').strip()
        if service in _SERVICES and control:
            with suppress(ValueError):
                target = _endpoint(urljoin(base, control), responder)
                yield _Gateway(service, target, local)
                count += 1
                if count == 4:
                    break


@dataclass
class DirectPortLease:
    address: str
    port: int
    _gateway: _Gateway
    _internal_port: int
    _description: str
    renew_after: float = field(init=False, default=300)
    _closed: bool = field(init=False, default=False)
    _lock: threading.Lock = field(init=False, default_factory=threading.Lock, repr=False)

    def _key(self) -> dict[str, str]:
        return {'NewRemoteHost': '', 'NewExternalPort': str(self.port), 'NewProtocol': 'TCP'}

    def _entry(self, deadline: float) -> dict[str, str]:
        return self._gateway.call('GetSpecificPortMappingEntry', self._key(), deadline)

    def _mine(self, entry: dict[str, str]) -> bool:
        return (entry.get('NewInternalClient') == self._gateway.local
                and entry.get('NewInternalPort') == str(self._internal_port)
                and entry.get('NewPortMappingDescription') == self._description)

    def _add_verified(self, deadline: float) -> bool:
        args = {**self._key(), 'NewInternalPort': str(self._internal_port), 'NewInternalClient': self._gateway.local,
                'NewEnabled': '1', 'NewPortMappingDescription': self._description, 'NewLeaseDuration': str(_LEASE_SECONDS)}
        try:
            self._gateway.call('AddPortMapping', args, deadline)
        except _Fault:
            raise
        except _FAILURES:
            # An interrupted response can still mean the gateway created the mapping.
            self._release()
            return False
        with suppress(*_FAILURES):
            entry = self._entry(deadline)
            duration = int(entry.get('NewLeaseDuration', '0'))
            # Allow enough time to complete the next renewal, including slow SOAP exchanges.
            if (self._mine(entry) and entry.get('NewEnabled') in ('1', 'true', 'yes')
                    and 15 <= duration <= _LEASE_SECONDS):
                self.renew_after = min(300, duration / 2)
                return True
        self._release()
        return False

    def renew(self) -> bool:
        """Refresh our temporary mapping. False means the endpoint should be withdrawn."""
        with self._lock:
            if self._closed:
                return False
            deadline = time.monotonic() + 5
            try:
                external = self._gateway.call('GetExternalIPAddress', {}, deadline)
                if external.get('NewExternalIPAddress') != self.address or not self._mine(self._entry(deadline)):
                    return False
                return self._add_verified(deadline)
            except _FAILURES:
                return False

    def _release(self) -> None:
        if self._closed:
            return
        self._closed = True
        # A timed-out attempt gets an independent deadline to check ownership and clean up.
        deadline = time.monotonic() + 3
        with suppress(*_FAILURES):
            if self._mine(self._entry(deadline)):
                self._gateway.call('DeletePortMapping', self._key(), deadline)

    def close(self) -> None:
        """Release our entry if still present and owned. A network failure leaves it to expire."""
        with self._lock:
            self._release()


def _reserve(gateway: _Gateway, port: int, deadline: float) -> DirectPortLease | None:
    external = gateway.call('GetExternalIPAddress', {}, deadline)
    address = IPv4Address(external.get('NewExternalIPAddress', ''))
    if not address.is_global or address.is_multicast or address.is_reserved:
        return None
    description = 'WoWS-' + secrets.token_hex(8)
    for attempt in range(3):
        candidate = port if attempt == 0 and port >= 49152 else 49152 + secrets.randbelow(16384)
        lease = DirectPortLease(str(address), candidate, gateway, port, description)
        try:
            lease._entry(deadline)
        except _Fault as fault:
            if fault.code != '714':  # NoSuchEntryInArray is the only proof this port is available.
                raise
        else:
            continue
        try:
            return lease if lease._add_verified(deadline) else None
        except _Fault as fault:
            if fault.code == '718':  # Another client won the port after we checked.
                continue
            raise
    return None


def open_port_mapping(port: int, local_ipv4: str | None = None) -> DirectPortLease | None:
    """Map an existing local TCP listener using a directly discovered home gateway."""
    if type(port) is not int or not 1 <= port <= 65535:
        return None
    deadline = time.monotonic() + 7
    with suppress(*_FAILURES):
        if local_ipv4 is not None and not _lan_ip(local_ipv4):
            return None
        for responder, url in _discover(local_ipv4):
            with suppress(*_FAILURES):
                for gateway in _gateways(responder, url, local_ipv4, deadline):
                    with suppress(*_FAILURES):
                        lease = _reserve(gateway, port, deadline)
                        if lease is not None:
                            return lease
    return None
