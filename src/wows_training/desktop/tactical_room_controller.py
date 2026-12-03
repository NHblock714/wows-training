"""Host-authoritative sessions for locally or remotely shared tactical boards."""
from __future__ import annotations

from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import json
import secrets
import time
import unicodedata

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

from ..tactical_board_document import TacticalBoardDocument
from ..tactical_direct_mapping import open_port_mapping
from ..tactical_room_state import RoomConflict, apply_board_delta, board_delta


_PROTOCOL = 1
_MEMBER_LIMIT = 16
_ROOM_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
_GUEST_ROLES = ('viewer', 'editor')
_PING_INTERVAL = .22
_CHAT_LENGTH = 300
_CHAT_HISTORY = 60
_MAPPING_WORKERS = ThreadPoolExecutor(max_workers=2, thread_name_prefix='room-mapping')


@dataclass
class _Member:
    name: str
    token: str
    peer: str | None
    role: str = 'viewer'
    last_seen: float = field(default_factory=time.monotonic)
    replies: OrderedDict = field(default_factory=OrderedDict)
    last_ping: float = -_PING_INTERVAL
    chat_times: deque = field(default_factory=deque)


def _name(value):
    if not isinstance(value, str):
        raise ValueError('请输入房间昵称')
    value = value.strip()
    if not 1 <= len(value) <= 24 or any(unicodedata.category(c).startswith('C') for c in value):
        raise ValueError('房间昵称须为 1–24 个可显示字符')
    return value


def _password(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 128 or '\x00' in value:
        raise ValueError('请输入房间密码（1–128 个字符）')
    return value.encode('utf-8')


def _verifier(password, salt):
    return hashlib.pbkdf2_hmac('sha256', _password(password), salt, 100_000)


def _board_snapshot(board):
    return TacticalBoardDocument.from_snapshot(board).snapshot()


def _operation_id(value):
    return isinstance(value, str) and len(value) == 24 and all(c in '0123456789abcdef' for c in value)


def _room_view(view):
    if not isinstance(view, dict) or view.keys() != {'zoom', 'u', 'v', 'seconds'}:
        raise ValueError('房间镜头格式无效')
    for field, low, high in (('zoom', 1, 6), ('u', 0, 1), ('v', 0, 1), ('seconds', 0, 86_400)):
        value = view[field]
        if field == 'seconds' and value is None:
            continue
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError('房间镜头参数无效')
    return dict(view)


def _room_ping(ping):
    if not isinstance(ping, dict) or ping.keys() != {'u', 'v'}:
        return None
    if any(type(value) not in (int, float) or not 0 <= value <= 1 for value in ping.values()):
        return None
    return dict(u=round(ping['u'], 5), v=round(ping['v'], 5))


def _chat_text(value):
    if not isinstance(value, str) or not 1 <= len(value) <= _CHAT_LENGTH:
        return ''
    if any(unicodedata.category(char) in ('Cc', 'Cs', 'Zl', 'Zp') for char in value):
        return ''
    return value.strip()


def _chat_entry(entry):
    if not isinstance(entry, dict) or entry.keys() != {'name', 'role', 'text', 'time'}:
        return None
    role, stamp = entry['role'], entry['time']
    if role not in ('host', *_GUEST_ROLES) or type(stamp) is not int or not 0 <= stamp <= 4_102_444_800:
        return None
    value = _chat_text(entry['text'])
    if not value:
        return None
    try:
        return dict(name=_name(entry['name']), role=role, text=value, time=stamp)
    except ValueError:
        return None


def _close_mapping(lease, pending=None):
    if pending is not None:
        try:
            result = pending.result()
        except (OSError, RuntimeError, ValueError):
            result = None
        if lease is None:
            lease = result
    if lease is not None:
        lease.close()


class TacticalRoomController(QObject):
    """Coordinate board snapshots, membership, pointers, and room chat."""

    changed = Signal()
    notice = Signal(str)
    board_received = Signal(dict)
    view_received = Signal(dict)
    ping_received = Signal(dict)
    chat_received = Signal(dict)
    chat_history_received = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mode = 'idle'
        self.network = 'lan'
        self.role = ''
        self.room_code = ''
        self.invite = ''
        self.connected = False
        self.busy = False
        self.direct_status = ''
        self.direct_private_only = False
        self._server = self._client = None
        self._board = None
        self._view = None
        self._last_ping = -_PING_INTERVAL
        self._chat_history = deque(maxlen=_CHAT_HISTORY)
        self._chat_supported = False
        self._last_chat = -1.
        self._rev = 0
        self._host_name = self._guest_name = ''
        self._salt = self._secret = None
        self._host_members = {}
        self._by_peer = {}
        self._blocked = set()
        self._attempts = deque()
        self._history = OrderedDict()
        self._guest_members = []
        self._guest_id = self._token = self._join_password = None
        self._join_target = ''
        self._relay_url = None
        self._pending = None
        self._retry_count = 0
        self._mapping = self._mapping_endpoint = self._mapping_task = None
        self._mapping_poll = QTimer(self, interval=100)
        self._mapping_poll.timeout.connect(self._finish_mapping_task)
        self._mapping_renewal = QTimer(self, singleShot=True)
        self._mapping_renewal.timeout.connect(self._renew_mapping)
        self._request = QTimer(self, singleShot=True, interval=9000)
        self._request.timeout.connect(self._request_timed_out)
        self._retry = QTimer(self, singleShot=True)
        self._retry.timeout.connect(self.reconnect)

    @property
    def can_edit(self):
        return self.mode == 'host' or (self.mode == 'guest' and self.connected and self.role == 'editor'
                                        and self._pending is None)

    @property
    def members(self):
        if self.mode == 'host':
            return [{'id': 'host', 'name': self._host_name, 'role': 'host', 'online': True}] + [
                {'id': identifier, 'name': member.name, 'role': member.role, 'online': member.peer is not None}
                for identifier, member in self._host_members.items()]
        return deepcopy(self._guest_members)

    @property
    def revision(self):
        return self._rev

    @property
    def last_view(self):
        return dict(self._view) if self._view is not None else None

    @property
    def chat_available(self):
        return self.connected and (self.mode == 'host' or self._chat_supported)

    def send_chat(self, value):
        if not self.chat_available or not (value := _chat_text(value)):
            return False
        now = time.monotonic()
        if now - self._last_chat < .45:
            return False
        if self.mode == 'host':
            self._broadcast_chat(self._host_name, 'host', value)
        elif self._client is None or not self._client.send({'type': 'chat', 'text': value}):
            return False
        self._last_chat = now
        return True

    def _broadcast_chat(self, name, role, value):
        entry = dict(name=name, role=role, text=value, time=int(time.time()))
        self._chat_history.append(entry)
        for peer in tuple(self._by_peer):
            self._server.send(peer, {'type': 'chat', 'entry': entry})
        self.chat_received.emit(entry)

    def publish_view(self, view):
        if self.mode != 'host':
            return False
        view = _room_view(view)
        if view != self._view:
            self._view = view
            for peer in tuple(self._by_peer):
                self._server.send(peer, {'type': 'view', 'view': view})
        return True

    def publish_ping(self, u, v):
        if not self.connected or self.role not in ('host', 'editor'):
            return False
        ping = _room_ping({'u': u, 'v': v})
        now = time.monotonic()
        if ping is None or now - self._last_ping < _PING_INTERVAL:
            return False
        self._last_ping = now
        if self.mode == 'host' and self._server is not None:
            self._broadcast_ping(ping)
            return True
        if self.mode == 'guest' and self._client is not None:
            return self._client.send({'type': 'ping', 'ping': ping})
        return False

    def _broadcast_ping(self, ping, *, origin=None):
        for peer in tuple(self._by_peer):
            if peer != origin:
                self._server.send(peer, {'type': 'ping', 'ping': ping})

    def start_host(self, board, name, password, address=None, *, direct=False, auto_map=True, relay_url=None):
        if self.mode != 'idle':
            return False
        transport = None
        relayed = relay_url is not None
        try:
            if relayed and (direct or address is not None):
                raise ValueError('请为战术室选择一种连接方式')
            source = _board_snapshot(board)
            name = _name(name)
            salt = secrets.token_bytes(16)
            secret = _verifier(password, salt)
            code = ''.join(secrets.choice(_ROOM_ALPHABET) for _ in range(20 if relayed else 12))
            if relayed:
                from .tactical_relay_transport import RelayServer

                transport = RelayServer(code, relay_url, parent=self)
                invite = ''
            elif direct:
                from .tactical_direct_transport import DirectServer

                transport = DirectServer(code, self)
                invite = transport.start(bind_address=address)
            else:
                from .tactical_lan_transport import LanServer

                transport = LanServer(code, self)
                invite = transport.start(bind_address=address)
        except (ValueError, RuntimeError, OSError, ImportError) as error:
            if transport is not None:
                transport.close()
                transport.deleteLater()
            self.notice.emit(str(error) if not isinstance(error, ImportError) else '此客户端缺少房间网络组件')
            return False
        self._server = transport
        transport.message.connect(self._on_host_message)
        transport.peer_connected.connect(self._peer_connected)
        transport.peer_disconnected.connect(self._peer_disconnected)
        if relayed:
            transport.ready.connect(lambda: self._relay_ready(transport))
            transport.error.connect(lambda error: self._relay_host_lost(transport, error))
            transport.disconnected.connect(lambda: self._relay_host_lost(transport, '已与中央服务器断开，请重新创建房间'))
        else:
            transport.error.connect(self.notice.emit)
        self._host_name, self._salt, self._secret = name, salt, secret
        self.room_code, self.invite = code, invite
        self.mode = self.role = 'host'
        self.network = 'relay' if relayed else 'direct' if direct else 'lan'
        self.connected, self.busy = not relayed, relayed
        self._remember(0, source)
        if direct and auto_map and address is None and not transport.has_public_ipv4:
            self.direct_status = '正在检测路由器能否临时开放直连接入'
            self.connected, self.busy = False, True
            self._mapping_task = _MAPPING_WORKERS.submit(open_port_mapping, transport.port)
            self._mapping_poll.start()
        elif direct:
            self._update_direct_invite()
        self.changed.emit()
        if relayed:
            if self._server is not transport:
                return False
            try:
                transport.start()
            except (ValueError, RuntimeError, OSError, ImportError) as error:
                self._relay_host_lost(transport, str(error))
                return False
            return self._server is transport
        return True

    def _relay_ready(self, transport):
        if self._server is transport:
            self.invite = transport.invite
            self.connected, self.busy = True, False
            self.changed.emit()

    def _relay_host_lost(self, transport, message):
        if self._server is transport:
            self.leave()
            self.notice.emit(message)

    def _update_direct_invite(self):
        self.invite = self._server.invite
        self.direct_private_only = not self._server.has_public_endpoint
        if self.direct_private_only:
            self.direct_status = '当前邀请只有本地地址。跨网需要可入站的公网 IPv4 或 IPv6。'
        elif self._mapping is not None:
            self.direct_status = '路由器已临时开放直连端口，复制邀请即可分享。'
        else:
            self.direct_status = '邀请已包含公网地址，请确认房主网络允许入站连接。'

    def _finish_mapping_task(self):
        task = self._mapping_task
        if task is None or not task.done():
            return
        self._mapping_poll.stop()
        self._mapping_task = None
        try:
            result = task.result()
        except (OSError, RuntimeError, ValueError):
            result = None
        mapping_lost = self._mapping is not None and not result
        if self._mapping is None:
            if result is not None:
                endpoint = (result.address, result.port)
                try:
                    self._server.add_public_endpoint(*endpoint)
                except ValueError:
                    _MAPPING_WORKERS.submit(_close_mapping, result)
                else:
                    self._mapping = result
                    self._mapping_endpoint = endpoint
        elif mapping_lost:
            lease, self._mapping = self._mapping, None
            self._server.remove_public_endpoint(*self._mapping_endpoint)
            self._mapping_endpoint = None
            _MAPPING_WORKERS.submit(_close_mapping, lease)
        if self._mapping is not None:
            self._mapping_renewal.start(max(1000, int(self._mapping.renew_after * 1000)))
        self.connected, self.busy = True, False
        self._update_direct_invite()
        self.changed.emit()
        if mapping_lost:
            self.notice.emit('路由器映射已失效，新的访客请使用当前邀请。')

    def _renew_mapping(self):
        if self._mapping is not None:
            self._mapping_task = _MAPPING_WORKERS.submit(self._mapping.renew)
            self._mapping_poll.start()

    def join(self, target, name, password, *, relay_url=None):
        if self.mode != 'idle':
            return False
        try:
            name = _name(name)
            _password(password)
            if not isinstance(target, str) or not 1 <= len(target.strip()) <= 2048:
                raise ValueError('请输入房间号或邀请地址')
            display = target.strip().casefold()
            if display.startswith(('wows-relay://', 'wows-relay+ws://')) or ('://' not in display and relay_url is not None):
                network = 'relay'
            elif display.startswith('wows-direct://'):
                network = 'direct'
            elif '://' not in display or display.startswith('wows-lan://'):
                network = 'lan'
            else:
                raise ValueError('无法识别此邀请，请房主重新复制战术室邀请')
        except ValueError as error:
            self.notice.emit(str(error))
            return False
        self.mode = 'guest'
        self.role = 'viewer'
        self._guest_name = name
        self._join_target, self._join_password = target.strip(), password
        self._relay_url = relay_url if network == 'relay' else None
        self.network = network
        return self._dial()

    def reconnect(self):
        if self.mode != 'guest' or self.connected or self.busy or not self._token:
            return False
        self._retry.stop()
        return self._dial()

    def _dial(self):
        try:
            if self.network == 'relay':
                from .tactical_relay_transport import RelayClient

                client = RelayClient(self)
            elif self.network == 'direct':
                from .tactical_direct_transport import DirectClient

                client = DirectClient(self)
            else:
                from .tactical_lan_transport import LanClient

                client = LanClient(self)
        except (RuntimeError, ImportError):
            self.leave()
            self.notice.emit('此客户端缺少房间网络组件')
            return False
        self._client = client
        client.connected.connect(lambda: self._send_hello(client))
        client.disconnected.connect(lambda: self._disconnected(client))
        client.error.connect(lambda message: self._client_error(client, message))
        client.message.connect(lambda payload: self._on_guest_message(client, payload))
        self.busy = True
        self._request.start(15000 if self.network == 'relay' else 9000)
        self.changed.emit()
        try:
            if self.network == 'relay':
                client.join(self.invite or self._join_target, self._relay_url)
            else:
                client.join(self.invite or self._join_target)
        except (ValueError, RuntimeError, OSError) as error:
            self._client_error(client, str(error))
            return False
        return self.mode == 'guest'

    def _send_hello(self, client):
        if client is not self._client:
            return
        hello = {'type': 'hello', 'protocol': _PROTOCOL, 'name': self._guest_name}
        if self._token:
            hello['resume'] = self._token
        else:
            hello['password'] = self._join_password
        if not client.send(hello):
            self._client_error(client, '无法发送加入请求')

    def _close_client(self):
        client, self._client = self._client, None
        if client is not None:
            client.close()
            # Its deferred socket cleanup can outlive this page's controller.
            client.setParent(QCoreApplication.instance())
            client.deleteLater()

    def leave(self):
        if self.mode == 'idle':
            return
        self._request.stop()
        self._retry.stop()
        self._mapping_poll.stop()
        self._mapping_renewal.stop()
        mapping, task = self._mapping, self._mapping_task
        self._mapping = self._mapping_task = self._mapping_endpoint = None
        if task is not None and task.cancel():
            task = None
        if mapping is not None or task is not None:
            _MAPPING_WORKERS.submit(_close_mapping, mapping, task)
        if self.mode == 'guest' and self.connected and self._client is not None:
            self._client.send({'type': 'leave'})
        server, self._server = self._server, None
        if server is not None:
            for peer in tuple(self._by_peer):
                server.send(peer, {'type': 'closed'})
            server.close()
            server.setParent(QCoreApplication.instance())
            server.deleteLater()
        self._close_client()
        self.mode = 'idle'
        self.network = 'lan'
        self.role = self.room_code = self.invite = ''
        self.connected = self.busy = False
        self.direct_status = ''
        self.direct_private_only = False
        self._board = None
        self._view = None
        self._last_ping = -_PING_INTERVAL
        self._chat_history.clear()
        self._chat_supported = False
        self._last_chat = -1.
        self._rev = 0
        self._salt = self._secret = None
        self._host_name = self._guest_name = ''
        self._host_members.clear()
        self._by_peer.clear()
        self._blocked.clear()
        self._attempts.clear()
        self._history.clear()
        self._guest_members.clear()
        self._guest_id = self._token = self._join_password = None
        self._join_target = ''
        self._relay_url = None
        self._pending = None
        self._retry_count = 0
        self.changed.emit()

    def _peer_connected(self, peer):
        server = self._server

        def expire():
            if self._server is server and peer not in self._by_peer:
                server.disconnect(peer)

        QTimer.singleShot(7000, self, expire)

    def _peer_disconnected(self, peer):
        if self._server is None:
            return
        self._blocked.discard(peer)
        identifier = self._by_peer.pop(peer, None)
        member = self._host_members.get(identifier)
        if member is not None and member.peer == peer:
            member.peer = None
            member.last_seen = time.monotonic()
            self._broadcast_members()

    def _deny_peer(self, peer, reason, kind='denied'):
        server = self._server
        self._blocked.add(peer)
        server.send(peer, {'type': kind, 'reason': reason})
        QTimer.singleShot(100, self, lambda: server.disconnect(peer) if self._server is server else None)

    def _admit(self, peer, message):
        if message.get('type') != 'hello' or type(message.get('protocol')) is not int or message['protocol'] != _PROTOCOL:
            self._deny_peer(peer, '房间协议版本不一致')
            return
        now = time.monotonic()
        while self._attempts and now - self._attempts[0] > 30:
            self._attempts.popleft()
        if len(self._attempts) >= 24:
            self._deny_peer(peer, '加入尝试过于频繁，请稍后重试')
            return
        self._attempts.append(now)
        resume = message.get('resume')
        if resume is not None:
            identifier = next((key for key, member in self._host_members.items()
                               if isinstance(resume, str) and resume.isascii() and len(resume) == 64
                               and secrets.compare_digest(resume, member.token)), None)
            if identifier is None:
                self._deny_peer(peer, '房间重连已失效，请重新加入')
                return
            member = self._host_members[identifier]
            if member.peer is not None:
                self._deny_peer(peer, '该访客还在房间中')
                return
        else:
            try:
                name = _name(message.get('name'))
                valid = secrets.compare_digest(_verifier(message.get('password'), self._salt), self._secret)
            except (ValueError, UnicodeError):
                valid = False
            if not valid:
                self._deny_peer(peer, '房间密码无效')
                return
            same_name = next(((key, entry) for key, entry in self._host_members.items()
                              if entry.name.casefold() == name.casefold()), None)
            if name.casefold() == self._host_name.casefold() or (same_name and same_name[1].peer is not None):
                self._deny_peer(peer, '这个房间昵称已被占用')
                return
            if same_name is not None:
                # A fresh join is a new viewer, even if it reuses an offline nickname.
                self._host_members.pop(same_name[0])
            if len(self._host_members) >= _MEMBER_LIMIT:
                expired = min(((m.last_seen, key) for key, m in self._host_members.items()
                               if m.peer is None and now - m.last_seen > 900), default=None)
                if expired is None:
                    self._deny_peer(peer, '房间人数已满')
                    return
                self._host_members.pop(expired[1])
            identifier = secrets.token_hex(12)
            member = self._host_members[identifier] = _Member(name, secrets.token_hex(32), None)
        member.peer = peer
        member.last_seen = now
        self._by_peer[peer] = identifier
        self._server.send(peer, {'type': 'welcome', 'id': identifier, 'token': member.token,
                                 'code': self.room_code, 'members': self.members,
                                 'revision': self._rev, 'board': self._board, 'view': self._view,
                                 'chat_enabled': True})
        self._server.send(peer, {'type': 'chat_history', 'entries': list(self._chat_history)})
        self._broadcast_members()

    def _broadcast_members(self):
        public = {'type': 'members', 'members': self.members}
        for peer in tuple(self._by_peer):
            self._server.send(peer, public)
        self.changed.emit()

    def set_role(self, identifier, role):
        member = self._host_members.get(identifier) if isinstance(identifier, str) else None
        if self.mode != 'host' or member is None or role not in _GUEST_ROLES:
            return False
        member.role = role
        self._broadcast_members()
        return True

    def kick(self, identifier):
        if self.mode != 'host' or not isinstance(identifier, str):
            return False
        member = self._host_members.pop(identifier, None)
        if member is None:
            return False
        if member.peer is not None:
            self._by_peer.pop(member.peer, None)
            self._deny_peer(member.peer, '房主已移除你', kind='kicked')
        self._broadcast_members()
        return True

    def _remember(self, revision, board):
        self._rev = revision
        self._board = board
        size = len(json.dumps(board, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
        self._history[revision] = (board, size)
        while len(self._history) > 1 and (len(self._history) > 24
                                        or sum(count for _, count in self._history.values()) > 12 * 1024 * 1024):
            self._history.popitem(last=False)

    def _state_message(self, operation=None, reason=None):
        return {'type': 'state', 'revision': self._rev, 'board': self._board,
                'operation': operation, 'reason': reason}

    def _broadcast_board(self, author=None, operation=None):
        base = self._state_message()
        for peer in tuple(self._by_peer):
            self._server.send(peer, dict(base, operation=operation) if peer == author else base)

    def _on_host_message(self, peer, message):
        if self._server is None or peer in self._blocked:
            return
        member = self._host_members.get(self._by_peer.get(peer))
        if member is None:
            self._admit(peer, message)
            return
        kind = message.get('type')
        if kind == 'leave':
            self._host_members.pop(self._by_peer.pop(peer))
            self._blocked.add(peer)
            self._server.disconnect(peer)
            self._broadcast_members()
            return
        if kind == 'ping':
            ping = _room_ping(message.get('ping'))
            now = time.monotonic()
            if member.role == 'editor' and ping is not None and now - member.last_ping >= _PING_INTERVAL:
                member.last_ping = now
                self._broadcast_ping(ping, origin=peer)
                self.ping_received.emit(ping)
            return
        if kind == 'chat':
            now = time.monotonic()
            while member.chat_times and now - member.chat_times[0] >= 3.:
                member.chat_times.popleft()
            if len(member.chat_times) < 7 and (value := _chat_text(message.get('text'))):
                member.chat_times.append(now)
                self._broadcast_chat(member.name, member.role, value)
            return
        if kind != 'edit':
            return
        operation = message.get('operation')
        if not _operation_id(operation):
            return
        if operation in member.replies:
            self._server.send(peer, self._state_message(operation, member.replies[operation]))
            return
        reason = None
        revision = message.get('base_revision')
        basis = self._history.get(revision) if type(revision) is int else None
        if member.role != 'editor':
            reason = '当前权限为只读，编辑未提交'
        elif basis is None:
            reason = '画布已更新，请在最新画布上重试'
        else:
            try:
                changes = board_delta(basis[0], message.get('board'))
                if changes.layout is not None:
                    raise RoomConflict('据点布局由房主管理')
                merged = apply_board_delta(self._board, changes)
            except RoomConflict:
                reason = '图元已由另一位编辑者更新，请在最新画布上重试'
            except (ValueError, KeyError, TypeError, OverflowError):
                reason = '房间拒绝了无效图元'
            else:
                if merged != self._board:
                    self._remember(self._rev + 1, merged)
                    self._broadcast_board(author=peer, operation=operation)
                    self.board_received.emit(deepcopy(merged))
                else:
                    self._server.send(peer, self._state_message(operation))
        if reason is not None:
            self._server.send(peer, self._state_message(operation, reason))
        member.replies[operation] = reason
        if len(member.replies) > 64:
            member.replies.popitem(last=False)

    def submit_local(self, board):
        if not self.can_edit:
            return False
        if board == self._board:
            return True
        if self.mode == 'host':
            try:
                changed = apply_board_delta(self._board, board_delta(self._board, board))
            except (ValueError, KeyError, TypeError, OverflowError) as error:
                self.notice.emit(str(error))
                self.board_received.emit(deepcopy(self._board))
                return False
            self._remember(self._rev + 1, changed)
            self._broadcast_board()
            return True
        operation = secrets.token_hex(12)
        if self._client is None or not self._client.send({'type': 'edit', 'operation': operation,
                                                         'base_revision': self._rev, 'board': board}):
            self.board_received.emit(deepcopy(self._board))
            self.notice.emit('无法提交本次编辑')
            return False
        self._pending = operation
        self._request.start()
        self.changed.emit()
        return True

    def _read_members(self, payload):
        if not isinstance(payload, list) or len(payload) > _MEMBER_LIMIT + 1:
            raise ValueError('无效的房间成员清单')
        members = []
        seen = set()
        for row in payload:
            if not isinstance(row, dict):
                raise ValueError('无效的房间成员')
            identifier, role = row.get('id'), row.get('role')
            if (not isinstance(identifier, str) or not 1 <= len(identifier) <= 24 or identifier in seen
                    or role not in ('host', *_GUEST_ROLES) or type(row.get('online')) is not bool):
                raise ValueError('无效的房间权限')
            seen.add(identifier)
            members.append({'id': identifier, 'name': _name(row.get('name')), 'role': role, 'online': row['online']})
        self._guest_members = members
        self.role = next((item['role'] for item in members
                          if item['id'] == self._guest_id and item['role'] in _GUEST_ROLES), 'viewer')

    def _on_guest_message(self, client, message):
        if self._client is not client:
            return
        kind = message.get('type')
        if kind in ('closed', 'denied', 'kicked'):
            reason = message.get('reason')
            self.leave()
            self.notice.emit(reason[:128] if isinstance(reason, str) else '房间已关闭')
            return
        try:
            if kind == 'welcome' and not self.connected:
                identifier, token, code = (message.get(key) for key in ('id', 'token', 'code'))
                code_length = 20 if self.network == 'relay' else 12
                if not (_operation_id(identifier) and isinstance(token, str) and len(token) == 64
                        and isinstance(code, str) and len(code) == code_length
                        and all(c in _ROOM_ALPHABET for c in code)):
                    raise ValueError('房间身份无效')
                if self._guest_id and identifier != self._guest_id:
                    raise ValueError('重连身份无效')
                self._guest_id, self._token, self.room_code = identifier, token, code
                self._read_members(message.get('members'))
                self._chat_supported = message.get('chat_enabled') is True
                self.connected, self.busy = True, False
                self._request.stop()
                self._retry_count = 0
                self.invite = client.invite or self.invite
                self._join_password = None
                self._accept_state(message, welcome=True)
                if self.mode == 'guest' and not self._chat_supported:
                    self.chat_history_received.emit([])
                if self.mode == 'guest' and message.get('view') is not None:
                    self._receive_view(message['view'])
            elif self.connected and kind == 'members':
                self._read_members(message.get('members'))
                self.changed.emit()
            elif self.connected and kind == 'state':
                self._accept_state(message)
            elif self.connected and kind == 'view':
                self._receive_view(message.get('view'))
            elif self.connected and kind == 'ping':
                if (ping := _room_ping(message.get('ping'))) is not None:
                    self.ping_received.emit(ping)
            elif self.chat_available and kind == 'chat':
                if (entry := _chat_entry(message.get('entry'))) is not None:
                    self.chat_received.emit(entry)
            elif self.chat_available and kind == 'chat_history':
                entries = message.get('entries')
                if isinstance(entries, list) and len(entries) <= _CHAT_HISTORY:
                    self.chat_history_received.emit([entry for row in entries if (entry := _chat_entry(row))])
        except (ValueError, KeyError, TypeError, OverflowError):
            self.leave()
            self.notice.emit('房间发来的资料无效')

    def _receive_view(self, payload):
        self._view = _room_view(payload)
        self.view_received.emit(dict(self._view))

    def _accept_state(self, message, *, welcome=False):
        revision = message.get('revision')
        if type(revision) is not int or revision < self._rev:
            raise ValueError('房间版本无效')
        board = _board_snapshot(message.get('board'))
        resolved = self._pending is not None and message.get('operation') == self._pending
        if resolved:
            self._pending = None
            self._request.stop()
        changed = board != self._board
        self._board, self._rev = board, revision
        if changed or resolved or welcome:
            self.board_received.emit(deepcopy(board))
        reason = message.get('reason')
        if resolved and isinstance(reason, str) and reason:
            self.notice.emit(reason[:128])
        self.changed.emit()

    def _client_error(self, client, message):
        if client is self._client:
            self._disconnected(client, message)

    def _disconnected(self, client, message=''):
        if client is not self._client:
            return
        self._request.stop()
        self._close_client()
        if not self._token:
            self.leave()
            self.notice.emit(message or '无法加入房间')
            return
        pending = self._pending is not None
        self._pending = None
        self.connected = self.busy = False
        if pending and self._board is not None:
            self.board_received.emit(deepcopy(self._board))
        self.changed.emit()
        if self._retry_count < 3:
            self._retry.start(1500 * 2 ** self._retry_count)
            self._retry_count += 1
        self.notice.emit(message or '房间连接已断开，重新连上后会同步画布')

    def _request_timed_out(self):
        if self._client is not None:
            self._disconnected(self._client, '房间响应超时')
