"""Host-authoritative matches with two competitors and independently seated observers."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
import json
import re
import secrets
import time

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

from ..duel_card_rating import TEST_SHIP_IDS, duel_rarity_bonus
from ..duel_engine import CATALOG, DEFAULT_ACHIEVEMENTS, DEFAULT_SHIPS, RULES_VERSION, SHIP_KEYS, DuelGame, validate_roster
from ..duel_engine import validate_match_roster
from ..duel_match import DEFAULT_MATCH, MAX_SHIP_COUNT, command_power_band, match_config
from ..version import VERSION
from .duel_turn_clock import DuelTurnClock
from .duel_avatar import TILE_LENGTH, accepted_avatar
from .tactical_relay_transport import DEFAULT_TACTICAL_RELAY_URL, RelayClient, RelayServer, parse_relay_invite
from .tactical_relay_tunnel import MAX_MESSAGE_BYTES
from .tactical_room_controller import _name, _password, _verifier


_PROTOCOL = 'harbor-card-duel/3'
_CODE_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
_TOKEN = re.compile(r'[0-9a-f]{64}')
_REQUEST = re.compile(r'[0-9a-f]{24}')
_VERSION_FORMAT = re.compile(r'\d{1,5}\.\d{1,5}\.\d{1,5}', re.ASCII)
_GRACE_MS = 45_000
DEFAULT_ROOM_RULESET = 'career'
ROOM_RULESETS = {'career': '好友舰历约战', 'standard': '标准演习'}


@dataclass
class _Member:
    id: str
    name: str
    avatar: str = ''
    seat: int | None = None
    host: bool = False
    peer: str | None = None
    resume: str = ''
    watching: int = 0
    disconnect_count: int = 0
    requests: deque = field(default_factory=lambda: deque(maxlen=64))
    report: dict | None = None

    @property
    def online(self):
        return self.host or self.peer is not None


def _packet(kind, **data):
    return {'type': _PROTOCOL, 'op': kind, **data}


def _display_version(value):
    return value if isinstance(value, str) and _VERSION_FORMAT.fullmatch(value) else '未知'


def _bounded_object(value, limit, *, wire_format=False):
    if not isinstance(value, dict):
        return False
    try:
        separators = (',', ':') if wire_format else None
        return len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=separators).encode('utf-8')) <= limit
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return False


def _room_loadout(grades, lineup):
    if not isinstance(grades, dict) or len(grades) > MAX_SHIP_COUNT or not isinstance(lineup, (list, tuple)):
        raise ValueError('房间舰历档位格式无效')
    loadout = {}
    for key, grade in grades.items():
        if (key not in SHIP_KEYS or key not in lineup or not isinstance(grade, str)
                or duel_rarity_bonus(grade)[0] is None):
            raise ValueError('舰历只能为编成中的舰船指定有效稀有度')
        loadout[key] = {'name': CATALOG[key].name, 'rarity': grade}
    return loadout


class DuelRoomController(QObject):
    changed = Signal()
    view_changed = Signal(dict)
    notice = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._client_version = VERSION
        self.role = self.status = 'idle'
        self.ruleset = DEFAULT_ROOM_RULESET
        self._requested_ruleset = None
        self.config = DEFAULT_MATCH.as_dict()
        self.clock = DuelTurnClock(self._turn_timeout, self)
        self.room_code = self.invite = self.message = ''
        self.names = ['', '']
        self.avatars = ['', '']
        self.account_name = self._local_avatar = ''
        self.seat = None
        self.current_view = None
        self._view_received_at = 0.0
        self._transport = self._game = None
        self._resume = self._secret = self._salt = None
        self.member_id = self.series_id = self._previous_group = ''
        self.members = []
        self._members = {}
        self.view_seat = 0
        self.last_result = None
        self._spectate = False
        self._joining_name = ''
        self._deck_identity = None
        self._password_text = self._target = self._relay_url = ''
        self._candidates = set()
        self._attempts = deque()
        self._lineup, self._honors = DEFAULT_SHIPS, DEFAULT_ACHIEVEMENTS
        self._grades = {}
        self._command_band = 0
        self.ready = [False, False]
        self._decks = [None, None]
        self._pending = None
        self._pending_op = None
        self._auth_sent = False
        self._deadline = QTimer(self, singleShot=True, interval=14_000)
        self._deadline.timeout.connect(self._request_timeout)
        self._grace = QTimer(self, singleShot=True, interval=_GRACE_MS)
        self._grace.timeout.connect(lambda: self._end('重连时间已到'))
        self._retry = QTimer(self, singleShot=True, interval=1200)
        self._retry.timeout.connect(self.reconnect)
        self._observer_push = QTimer(self, singleShot=True, interval=32)
        self._observer_push.timeout.connect(self._flush_observers)
        self._observer_snapshot = None

    @property
    def pending(self):
        return self._pending is not None

    @property
    def is_observer(self):
        return self.role != 'idle' and self.seat is None

    @property
    def lineup_count(self):
        return len(self._lineup)

    @property
    def can_prepare(self):
        return (self.status in ('waiting', 'preparing') and self.seat in (0,1)
                and not self.ready[self.seat] and not self.pending)

    def set_identity(self, account_name, avatar=''):
        if self.role != 'idle':
            return self._feedback('入座后不能更换账号')
        try:
            self.account_name = _name(account_name) if account_name else ''
        except ValueError as error:
            return self._feedback(str(error))
        self._local_avatar = accepted_avatar(avatar)
        return True

    def _feedback(self, text):
        self.message = text
        self.notice.emit(text)
        return False

    def set_deck(self, lineup=None, achievements=None, loadout=None, *, account_name='', avatar='', account_power=None):
        """Edit the seat's private draft. Only submit_deck() sends it to the host."""
        if self.role != 'idle' and not self.can_prepare:
            return self._feedback('房间内的编成已锁定')
        lineup = DEFAULT_SHIPS if lineup is None else lineup
        achievements = DEFAULT_ACHIEVEMENTS if achievements is None else achievements
        try:
            validate_roster(lineup, achievements)
            name = _name(account_name) if account_name else ''
            band = command_power_band(account_power)
        except ValueError as error:
            return self._feedback(str(error))
        self._lineup, self._honors = tuple(lineup), tuple(achievements)
        if self.role == 'idle':
            self.account_name, self._local_avatar = name, accepted_avatar(avatar)
        self._deck_identity = dict(name=name,avatar=accepted_avatar(avatar)) if name else None
        self._command_band = band
        self._grades = {key: loadout[key]['rarity'] for key in self._lineup if loadout and key in loadout}
        return True

    def host(self, name, password, *, relay_url=DEFAULT_TACTICAL_RELAY_URL, ruleset=DEFAULT_ROOM_RULESET, config=None, spectate=False):
        if self.role != 'idle':
            return self._feedback('请先离开当前房间')
        if not isinstance(ruleset, str) or ruleset not in ROOM_RULESETS:
            return self._feedback('请选择有效的房间规则')
        try:
            config = match_config(config)
            name = self.account_name or _name(name)
            salt = secrets.token_bytes(16)
            verifier = _verifier(password, salt)
            code = ''.join(secrets.choice(_CODE_ALPHABET) for _ in range(20))
            server = RelayServer(code, relay_url, parent=self)
        except (RuntimeError, ImportError, ValueError) as error:
            return self._feedback(str(error))
        self.role, self.status = 'host', 'connecting'
        self.series_id = secrets.token_hex(12)
        self.member_id = secrets.token_hex(8)
        self._members[self.member_id] = _Member(self.member_id, name, self._local_avatar,
                                                 seat=None if spectate else 0, host=True)
        self.ruleset = ruleset
        self.config = config.as_dict()
        self.room_code = code
        self._refresh_roster()
        self.status = 'connecting'
        self._transport, self._salt, self._secret = server, salt, verifier
        self.message = ''
        server.ready.connect(lambda: self._host_ready(server))
        server.peer_connected.connect(self._new_peer)
        server.message.connect(self._host_message)
        server.peer_disconnected.connect(self._peer_lost)
        server.error.connect(lambda message: self._transport_lost(server, message))
        server.disconnected.connect(lambda: self._transport_lost(server, '已与中继服务器断开'))
        self.changed.emit()
        try:
            server.start()
        except (RuntimeError, OSError, ValueError, ImportError) as error:
            self._end(str(error))
            return False
        return self._transport is server

    def _host_ready(self, server):
        if server is self._transport:
            self.invite, self.status = server.invite, 'waiting'
            self.changed.emit()

    def join(self, target, name, password, *, relay_url=DEFAULT_TACTICAL_RELAY_URL, ruleset=None, spectate=False):
        if self.role != 'idle':
            return self._feedback('请先离开当前房间')
        if ruleset is not None and (not isinstance(ruleset, str) or ruleset not in ROOM_RULESETS):
            return self._feedback('请选择有效的房间规则')
        try:
            name = self.account_name or _name(name)
            _password(password)
            if not isinstance(target, str) or not 1 <= len(target.strip()) <= 1100:
                raise ValueError('请输入房间号或完整邀请')
        except ValueError as error:
            return self._feedback(str(error))
        self.role, self.status, self.seat = 'guest', 'connecting', None
        self._spectate = bool(spectate)
        self._joining_name = name
        self._requested_ruleset = ruleset
        self.ruleset = ruleset or DEFAULT_ROOM_RULESET
        self.message = ''
        self.avatars = ['', self._local_avatar]
        self._target, self._relay_url, self._password_text = target.strip(), relay_url, password
        return self._dial()

    def _dial(self):
        client = self._transport = RelayClient(self)
        self._auth_sent = False
        client.message.connect(lambda message: self._guest_message(client, message))
        client.error.connect(lambda reason: self._transport_lost(client, reason))
        client.disconnected.connect(lambda: self._transport_lost(client, '与房主的连接中断'))
        self._deadline.start()
        self.changed.emit()
        try:
            client.join(self._target, self._relay_url)
        except (ValueError, OSError, RuntimeError, ImportError) as error:
            self._end(str(error))
            return False
        return self._transport is client

    def reconnect(self):
        if self.role != 'guest' or self.status != 'reconnecting' or self._transport is not None:
            return False
        self._retry.stop()
        return self._dial()

    def _new_peer(self, peer):
        server = self._transport
        if self.role != 'host' or server is None:
            return
        self._candidates.add(peer)
        server.send(peer, _packet('challenge', version=self._client_version, rules=RULES_VERSION,
                                  ruleset=self.ruleset, config=self.config))

        def expire():
            if self._transport is server and peer in self._candidates:
                self._deny(peer, '加入房间超时')

        QTimer.singleShot(8000, self, expire)

    def _deny(self, peer, reason):
        server = self._transport
        self._candidates.discard(peer)
        if server is not None:
            server.send(peer, _packet('denied', reason=reason))
            QTimer.singleShot(120, self, lambda: server.disconnect(peer) if self._transport is server else None)

    def _refresh_roster(self):
        self.members = [dict(id=m.id, name=m.name, host=m.host, seat=m.seat, online=m.online,
                             ready=m.seat is not None and self.ready[m.seat])
                        for m in self._members.values()]
        local = self._members[self.member_id]
        self.seat = local.seat
        self.view_seat = local.watching if local.seat is None else local.seat
        if self._game is None:
            self.names = ['', '']
            self.avatars = ['', '']
            for member in self._members.values():
                if member.seat is not None:
                    self.names[member.seat] = member.name
                    self.avatars[member.seat] = member.avatar
        missing = any(not m.online and m.seat is not None for m in self._members.values())
        if self._game and self._game.series_finished:
            self.status = 'finished'
        elif missing:
            self.status = 'reconnecting'
        elif self._game:
            self.status = 'playing'
        else:
            self.status = 'waiting' if len(self.members) == 1 else 'preparing'
        self.clock.sync(self._game, running=self.status == 'playing')

    def _free_seat(self):
        taken = {m.seat for m in self._members.values()}
        return next((s for s in (0,1) if s not in taken), None)

    def _room_state(self, member):
        return dict(member_id=member.id, members=self.members, group=self.series_id, status=self.status,
                    ready=self.ready, names=self.names, avatars=self.avatars, watching=member.watching,
                    message=self.message)

    def _admit(self, peer, message):
        if message.get('type') != _PROTOCOL or message.get('op') != 'hello':
            return self._deny(peer, '房间类型或版本不匹配')
        offered_version = message.get('version')
        if offered_version != self._client_version:
            return self._deny(peer, f'客户端版本不一致。房主 {self._client_version}，来宾 {_display_version(offered_version)}')
        if message.get('rules') != RULES_VERSION or message.get('ruleset') != self.ruleset:
            return self._deny(peer, '房间规则不匹配')
        keys = {'type','op','version','rules','ruleset'}
        now = time.monotonic()
        while self._attempts and now - self._attempts[0] >= 30:
            self._attempts.popleft()
        if 'resume' in message:
            token = message['resume']
            if (message.keys() != keys | {'resume'} or not isinstance(token,str) or not _TOKEN.fullmatch(token)):
                return self._deny(peer, '重连凭证无效')
            member = next((m for m in self._members.values() if not m.host and m.peer is None
                           and secrets.compare_digest(token, m.resume)), None)
            if member is None:
                return self._deny(peer, '该身份无法恢复')
        else:
            if not message.keys() <= keys | {'name','password','avatar','spectate'}:
                return self._deny(peer, '入房请求含无效字段')
            if len(self._attempts) >= 20:
                return self._deny(peer, '房间尝试过于频繁，请稍后再试')
            try:
                name = _name(message.get('name'))
                verifier = _verifier(message.get('password'), self._salt)
            except (ValueError, UnicodeError):
                self._attempts.append(now)
                return self._deny(peer, '房间昵称或密码无效')
            if not secrets.compare_digest(verifier, self._secret):
                self._attempts.append(now)
                return self._deny(peer, '房间密码无效')
            if type(message.get('spectate', False)) is not bool or len(self._members) >= 33:
                return self._deny(peer, '成员数量或观战设置无效')
            seat = self._free_seat() if not message.get('spectate') and self._game is None else None
            member = _Member(secrets.token_hex(8), name, accepted_avatar(message.get('avatar')), seat=seat,
                             resume=secrets.token_hex(32))
            self._members[member.id] = member
        self._candidates.discard(peer)
        resumed_match = self.status == 'reconnecting' and self._game is not None
        member.peer = peer
        self.message = ''
        self._refresh_roster()
        welcome = _packet('welcome', resume=member.resume, ruleset=self.ruleset, room=self._room_state(member),
                          view=self._projection(member) if self._game else None)
        if not self._transport.send(peer, welcome):
            self._transport.disconnect(peer)
            return
        if member.report and member.report['series_id'] != self.series_id:
            self._transport.send(peer, _packet('last_result', result=member.report))
        self._announce(skip=peer)
        if resumed_match and self.status == 'playing':
            self._publish()

    def _announce(self, skip=None):
        self._refresh_roster()
        for m in tuple(self._members.values()):
            if m.peer is not None and m.peer != skip:
                if not self._transport.send(m.peer, _packet('roster', room=self._room_state(m))):
                    self._transport.disconnect(m.peer)
        self.changed.emit()

    def _new_series(self):
        self._observer_push.stop()
        self._observer_snapshot = None
        # A member who missed the last publish can recover their own final report after reconnect.
        if self._game and self._game.series_finished:
            cache = {}
            for m in self._members.values():
                if not m.report or m.report['series_id']!=self.series_id:
                    m.report = self._report(m, self._projection(m, cache))
            self.last_result = self._members[self.member_id].report
        self._previous_group = self.series_id if self._game and self._game.series_finished else ''
        self.series_id = secrets.token_hex(12)
        self._game = self.current_view = None
        self.ready = [False, False]
        self._decks = [None, None]
        self.clock.sync(None)
        for m in self._members.values():
            m.seat = None

    def _participate(self, member, play):
        if self._game is not None:
            if not self._game.series_finished:
                raise ValueError('请等待本轮系列赛结束')
            if not play:
                if member.seat is not None:
                    if not member.report or member.report['series_id'] != self.series_id:
                        member.report = self._report(member, self._projection(member))
                    self.ready[member.seat] = False
                    member.watching, member.seat = member.seat, None
                return
            self._new_series()
        self.message = ''
        if not play and member.seat is not None:
            self.ready[member.seat] = False
            self._decks[member.seat] = None
            member.seat = None
        elif play and member.seat is None:
            seat = self._free_seat()
            if seat is None:
                raise ValueError('两方参赛席均已有人')
            member.seat = seat

    def set_participation(self, play):
        if type(play) is not bool or self.role == 'idle' or self.pending or not self.member_id:
            return False
        if self._game and not self._game.series_finished or self.status in ('connecting','reconnecting','playing'):
            return self._feedback('请等待本轮系列赛结束')
        if self.role == 'guest':
            return self._request('participation', play=play, after_final=self.status=='finished')
        try:
            self._participate(self._members[self.member_id], play)
        except ValueError as exc:
            return self._feedback(str(exc))
        self._announce()
        if self._game and self.is_observer:
            self._present(self._projection(self._members[self.member_id]))
        return True

    def withdraw_series(self):
        if self.seat is None or self.status not in ('playing','reconnecting') or self.pending:
            return False
        if self.role == 'guest':
            return self._request('withdraw_series')
        self._abort_series()
        return True

    def _abort_series(self):
        self._new_series()
        self.message = '选手已退出本轮系列赛，可以重新报名。'
        self._announce()

    def watch_seat(self, side):
        if (type(side) is not int or side not in (0,1) or self.seat is not None or not self.member_id
                or self.pending or self.status not in ('playing','finished','waiting','preparing','reconnecting')):
            return False
        if self.view_seat == side:
            return True
        if self.role == 'guest':
            return self._request('watch', side=side)
        member = self._members[self.member_id]
        member.watching = self.view_seat = side
        if self._game:
            self._present(self._projection(member))
        else:
            self.changed.emit()
        return True

    def _request(self, op, **fields):
        if self._transport is None or self.pending:
            return False
        request = secrets.token_hex(12)
        self._pending = request
        self._pending_op = op
        if not self._transport.send(_packet(op, id=request, group=self.series_id, **fields)):
            self._clear_pending()
            return False
        self._deadline.start()
        self.changed.emit()
        return True

    def _validated_deck(self, submitted):
        config = match_config(self.config)
        fields = {'lineup', 'honors'}
        if self.ruleset == 'career':
            fields.update(('grades', 'command_band'))
        if not isinstance(submitted, dict) or submitted.keys() != fields:
            raise ValueError('房间编成含无效字段')
        lineup, honors = submitted['lineup'], submitted['honors']
        validate_match_roster(lineup, config, honors)
        if len(lineup) != config.ship_count:
            raise ValueError(f'此房间需选定 {config.ship_count} 种舰船')
        if len(honors) > config.honor_count:
            raise ValueError(f'此房间最多可选 {config.honor_count} 张成就牌')
        loadout, band = None, None
        if self.ruleset == 'career':
            if any(CATALOG[key].ship_id in TEST_SHIP_IDS for key in lineup):
                raise ValueError('测试舰仅供标准演习，不能编入舰历约战')
            loadout = _room_loadout(submitted['grades'], lineup)
            band = submitted['command_band']
            if type(band) is not int or band < 0 or command_power_band(band) != band:
                raise ValueError('房间账号战力档位无效')
        return tuple(lineup), tuple(honors), loadout, band

    def submit_deck(self):
        if not self.can_prepare:
            return self._feedback('当前无法提交编成')
        selected = dict(lineup=self._lineup, honors=self._honors)
        if self.ruleset == 'career':
            selected.update(grades=self._grades, command_band=self._command_band)
        try:
            deck = self._validated_deck(selected)
            if self.role == 'host':
                self._accept_deck(self._members[self.member_id], deck, identity=self._deck_identity)
                return True
        except ValueError as error:
            return self._feedback(str(error))
        fields = dict(deck=selected)
        if self._deck_identity:
            fields['identity'] = self._deck_identity
        return self._request('ready', **fields)

    def _accept_deck(self, member, deck, request=None, identity=None):
        seat = member.seat
        if seat not in (0,1):
            raise ValueError('请先报名参赛')
        if self.ready[seat]:
            raise ValueError('本席已提交编成')
        if identity is not None:
            if not isinstance(identity,dict) or identity.keys() != {'name','avatar'}:
                raise ValueError('出战账号标识无效')
            name = _name(identity['name'])
            avatar = accepted_avatar(identity['avatar'])
        decks = self._decks.copy()
        decks[seat] = deck
        game = None
        if all(item is not None for item in decks):
            lineups, honors, loadouts, bands = zip(*decks)
            game = DuelGame(seed=secrets.randbits(128), first=secrets.randbelow(2),
                            battle_mode='conquest', sector_battle=True, config=match_config(self.config),
                            lineups=lineups, achievements=honors, account_powers=bands,
                            loadouts=loadouts if self.ruleset=='career' else None)
        if identity is not None:
            member.name, member.avatar = name, avatar
        self._decks = decks
        self.ready[seat] = True
        self.message = ''
        self._refresh_roster()
        if game:
            self._game = game
            self._publish(request, member, include_room=True)
        else:
            self._announce()
            if request:
                self._reply_control(member,request)

    def _reply_control(self, member, request, reason=''):
        if member.peer and self._transport:
            self._transport.send(member.peer, _packet('control', ack=request, reason=reason,
                                                     room=self._room_state(member)))

    def _host_message(self, peer, message):
        if self.role != 'host' or not isinstance(message,dict):
            return
        op = message.get('op')
        limit = 8192 + TILE_LENGTH if peer in self._candidates or op == 'ready' and 'identity' in message else 8192
        if not _bounded_object(message,limit):
            return
        if peer in self._candidates:
            self._admit(peer, message)
            return
        member = next((m for m in self._members.values() if m.peer==peer), None)
        if member is None or message.get('type') != _PROTOCOL:
            return
        if op == 'leave':
            self._remove_member(member)
            return
        request = message.get('id')
        if not isinstance(request,str) or not _REQUEST.fullmatch(request):
            return
        if request in member.requests:
            self._reply_control(member,request)
            return
        member.requests.append(request)
        group = message.get('group')
        # Two people may sign up from the same completed score slip.
        previous_signup = (op=='participation' and self._game is None and group and group == self._previous_group
                           and message.get('play') is True and message.get('after_final') is True)
        if group != self.series_id and not previous_signup:
            self._reply_control(member, request, '本轮比赛已更新')
            return
        base = {'type','op','id','group'}
        try:
            if op == 'ready':
                if self.status != 'preparing' or not message.keys() <= base | {'deck','identity'}:
                    raise ValueError('当前不能提交编成')
                self._accept_deck(member, self._validated_deck(message.get('deck')), request, message.get('identity'))
                return
            if (op == 'participation' and message.keys()==base | {'play','after_final'}
                    and type(message['play']) is bool and type(message['after_final']) is bool):
                self._participate(member, message['play'])
                self._announce()
                if self._game and member.seat is None:
                    self._send_member_view(member, request)
                    return
            elif op == 'withdraw_series' and message.keys()==base and member.seat is not None and self._game and not self._game.series_finished:
                self._abort_series()
            elif op == 'watch' and message.keys()==base | {'side'} and type(message.get('side')) is int and message['side'] in (0,1):
                if member.seat is not None:
                    raise ValueError('参赛期间只能查看本方视角')
                member.watching = message['side']
                if self._game:
                    self._send_member_view(member, request)
                    return
            elif op=='action' and message.keys()==base | {'revision','action'}:
                if member.seat is None:
                    raise ValueError('观战席无法执行比赛行动')
                self._apply(member.seat,message['action'],message['revision'])
                self._publish(request, member)
                return
            else:
                raise ValueError('当前无法执行该操作')
        except (KeyError,ValueError) as exc:
            if self._game and op=='action':
                self._send_member_view(member,request,reason=str(exc))
            else:
                self._reply_control(member,request,str(exc))
            return
        self._reply_control(member,request)

    def _apply(self, seat, action, revision):
        if self.status != 'playing' or self._game is None:
            raise ValueError('请等待对战开始或重连')
        if not _bounded_object(action, 2048):
            raise ValueError('行动格式无效')
        # The other seat can confirm the same score slip while this confirmation is in flight.
        simultaneous = (type(revision) is int and revision + 1 == self._game.revision
                        and action.get('type') == 'series_ready'
                        and self._game.history and self._game.history[-1] == (1-seat, action))
        if type(revision) is not int or (revision != self._game.revision and not simultaneous):
            raise ValueError('场面已更新，请重新选择行动')
        self._game.apply(seat, action)

    def act(self, action, revision=None):
        if self.status != 'playing' or self.seat not in (0,1) or self.current_view is None or self.pending:
            return False
        revision = self.current_view['revision'] if revision is None else revision
        if self.role == 'host':
            try:
                self._apply(self.seat, action, revision)
            except ValueError as error:
                return self._feedback(str(error))
            self._publish()
            return True
        if type(revision) is not int or not _bounded_object(action,2048):
            return self._feedback('场面已更新，请重新选择行动')
        if self.current_view['actor'] != self.seat and action not in self.current_view['legal']:
            return self._feedback('当前无法执行该行动')
        if revision != self.current_view['revision'] and not (
                revision + 1 == self.current_view['revision'] and action.get('type') == 'series_ready'
                and action in self.current_view['legal']):
            return self._feedback('场面已更新，请重新选择行动')
        return self._request('action',revision=revision,action=action)

    def _projection(self, member, cache=None):
        if cache is None:
            cache = {}
        side = member.seat if member.seat is not None else member.watching
        if side not in cache:
            cache[side] = self.clock.annotate(self._game.view(side))
        if member.seat is not None:
            return cache[side]
        key = ('viewer',side)
        if key not in cache:
            cache[key] = dict(cache[side], legal=[], command_shortfalls={}, attack_previews={}, weapon_previews={},
                              objective_previews={}, air_torpedo_previews={})
        return cache[key]

    def _report(self, member, view):
        return dict(series_id=self.series_id, names=list(self.names), avatars=list(self.avatars),
                    seat=member.seat, view_seat=view['seat'], view=view)

    def _send_member_view(self, member, ack=None, reason='', cache=None, *, include_room=False):
        peer = member.peer
        if peer is None:
            return
        packet = _packet('state', view=self._projection(member,cache), group=self.series_id,
                         status=self.status, ack=ack, reason=reason)
        if include_room:
            packet['room'] = self._room_state(member)
        if not self._transport.send(peer,packet):
            self._transport.disconnect(peer)

    def _publish(self, ack=None, requester=None, *, include_room=False):
        if not self._game:
            return
        self._refresh_roster()
        cache = {}
        local = self._members[self.member_id]
        if self._game.series_finished:
            for member in self._members.values():
                if not member.report or member.report['series_id'] != self.series_id:
                    member.report = self._report(member, self._projection(member, cache))
        immediate = include_room or self._game.series_finished
        viewers = False
        for member in tuple(self._members.values()):
            if member is local or not member.online:
                continue
            if member.seat is not None or immediate:
                self._send_member_view(member, ack if member is requester else None, cache=cache, include_room=include_room)
            else:
                viewers = True
        self._present(self._projection(local,cache))
        if viewers:
            # Competitors get every revision first. A burst of updates needs only its
            # latest complete snapshot for the remote stands; the event log is cumulative.
            self._observer_snapshot = (self._game, cache)
            if not self._observer_push.isActive():
                self._observer_push.start()
        elif immediate:
            self._observer_push.stop()
            self._observer_snapshot = None

    def _flush_observers(self):
        snapshot, self._observer_snapshot = self._observer_snapshot, None
        if not snapshot or self._game is not snapshot[0]:
            return
        for member in tuple(self._members.values()):
            if member.peer is not None and member.seat is None:
                self._send_member_view(member, cache=snapshot[1])

    def _present(self, view):
        self.current_view = view
        self._view_received_at = time.monotonic()
        if view['series']['complete'] and (not self.last_result or self.last_result['series_id']!=self.series_id):
            self.last_result = dict(series_id=self.series_id,seat=self.seat,view_seat=view['seat'],
                                    names=list(self.names),avatars=list(self.avatars),view=deepcopy(view))
        self.view_changed.emit(deepcopy(view))
        self.changed.emit()

    def view_snapshot(self):
        view = self.current_view
        if view is None or view.get('turn_remaining_ms') is None:
            return view
        if self.role == 'host':
            return self.clock.annotate(view)
        elapsed = int(1000 * (time.monotonic() - self._view_received_at))
        return dict(view, turn_remaining_ms=max(0, view['turn_remaining_ms'] - elapsed))

    def _turn_timeout(self, game):
        if self.role == 'host' and self.status == 'playing' and game is self._game:
            action = game.timeout_action()
            if action is not None:
                game.apply(game.actor, action)
                self._publish()

    @staticmethod
    def _guest_view(view, side, observer=False):
        if (not isinstance(view, dict) or type(view.get('seat')) is not int or view['seat'] != side
                or view.get('rules_version') != RULES_VERSION or type(view.get('revision')) is not int
                or view['revision'] < 0 or view.get('phase') not in ('mulligan', 'main', 'reaction', 'finished')
                or not isinstance(view.get('legal'), list) or not isinstance(view.get('players'), list)
                or len(view['players']) != 2):
            raise ValueError
        if not all(isinstance(p,dict) and isinstance(p.get('hand'),list) for p in view['players']):
            raise ValueError
        if view['players'][1-side]['hand'] or (observer and (view['legal'] or view.get('weapon_previews'))):
            raise ValueError
        series = view.get('series')
        if (not isinstance(series,dict) or not isinstance(view.get('config'),dict)
                or series.get('best_of') != view['config'].get('best_of')
                or type(series.get('round')) is not int or series['round'] < 1
                or type(series.get('complete')) is not bool or not isinstance(series.get('wins'),list)
                or len(series['wins'])!=2 or any(type(n) is not int or n<0 for n in series['wins'])
                or type(series.get('draws')) is not int or series['draws']<0
                or not isinstance(series.get('ready'),list)
                or any(type(n) is not int or n not in (0,1) for n in series['ready'])):
            raise ValueError
        remaining = view.get('turn_remaining_ms')
        if remaining is not None and (type(remaining) is not int or not 0<=remaining<=180_000):
            raise ValueError
        return view

    def _receive_room(self, room):
        if not isinstance(room,dict):
            raise ValueError
        group, mid, members = room.get('group'), room.get('member_id'), room.get('members')
        if (not isinstance(group,str) or not _REQUEST.fullmatch(group) or not isinstance(mid,str)
                or self.member_id and self.member_id != mid or not isinstance(members,list)
                or not 1<=len(members)<=33 or room.get('status') not in ('waiting','preparing','playing','finished','reconnecting')):
            raise ValueError
        ids, occupied = set(), set()
        local = None
        for member in members:
            if not isinstance(member,dict):
                raise ValueError
            key, s = member.get('id'), member.get('seat')
            if (not isinstance(key,str) or not re.fullmatch('[a-f0-9]{16}',key) or key in ids
                    or s is not None and (type(s) is not int or s not in (0,1) or s in occupied)
                    or any(type(member.get(flag)) is not bool for flag in ('online','host','ready'))):
                raise ValueError
            _name(member.get('name'))
            ids.add(key)
            if s is not None:
                occupied.add(s)
            if key == mid:
                local = member
        names, avatars, ready = room.get('names'), room.get('avatars'), room.get('ready')
        if (local is None or sum(m['host'] for m in members)!=1 or not all(isinstance(v,list) and len(v)==2
                for v in (names,avatars,ready)) or any(type(v) is not bool for v in ready)
                or type(room.get('watching')) is not int or room['watching'] not in (0,1)):
            raise ValueError
        if self.series_id and self.series_id != group:
            self.current_view = None
            if self._pending_op != 'participation':
                self._clear_pending()
        self.members, self.member_id, self.series_id = members, mid, group
        self.names = [_name(n) if n else '' for n in names]
        self.avatars = [accepted_avatar(tile) for tile in avatars]
        self.ready, self.seat = ready, local['seat']
        self.view_seat = room['watching'] if self.seat is None else self.seat
        self.status = room['status']
        self.message = ('等待选手重连 · 最长 45 秒' if self.status=='reconnecting'
                        else str(room.get('message',''))[:128])

    def _clear_pending(self):
        self._deadline.stop()
        self._pending = self._pending_op = None

    def _guest_message(self, client, message):
        if client is not self._transport:
            return
        if not isinstance(message,dict) or message.get('type') != _PROTOCOL:
            self._end('对方客户端使用了不同的房间协议')
            return
        kind = message.get('op')
        snapshot = self._auth_sent and kind in ('state','welcome','last_result')
        if not _bounded_object(message,MAX_MESSAGE_BYTES if snapshot else 256*1024, wire_format=snapshot):
            self._end('收到的房间消息过大或无效')
            return
        if kind in ('denied','closed'):
            reason = message.get('reason')
            self._end(reason[:128] if isinstance(reason,str) else '房间已关闭')
            return
        if kind == 'challenge' and not self._auth_sent:
            offered_version = message.get('version')
            if offered_version != self._client_version:
                return self._end(f'客户端版本不一致。房主 {_display_version(offered_version)}，本机 {self._client_version}')
            if message.get('rules') != RULES_VERSION:
                return self._end('房主使用了不同版本的卡牌规则')
            offered = message.get('ruleset')
            if (not isinstance(offered,str) or offered not in ROOM_RULESETS
                    or self._requested_ruleset and offered != self._requested_ruleset or self._resume and offered != self.ruleset):
                label = ROOM_RULESETS.get(offered,'其他规则') if isinstance(offered,str) else '其他规则'
                return self._end(f'房主选择「{label}」，请确认规则后重新加入')
            try:
                config = match_config(message.get('config')).as_dict()
                if self._resume and config != self.config:
                    raise ValueError('房间设置已变更，无法恢复身份')
            except ValueError as exc:
                return self._end(str(exc))
            self.config, self.ruleset = config, offered
            hello = _packet('hello', version=self._client_version, rules=RULES_VERSION, ruleset=offered)
            if self._resume:
                hello['resume'] = self._resume
            else:
                hello.update(name=self._joining_name,password=self._password_text,spectate=self._spectate)
                if self._local_avatar:
                    hello['avatar'] = self._local_avatar
            self._auth_sent = True
            if not client.send(hello):
                self._transport_lost(client, '无法发送入房请求')
            return
        if not self._auth_sent:
            return
        try:
            if kind == 'welcome' and self.status in ('connecting','reconnecting'):
                token = message.get('resume')
                if (not isinstance(token,str) or not _TOKEN.fullmatch(token) or self._resume and token!=self._resume
                        or message.get('ruleset') != self.ruleset):
                    raise ValueError
                self._receive_room(message['room'])
                self._resume,self._password_text = token,''
                self.invite = self._target = client.invite
                _, self.room_code = parse_relay_invite(self.invite)
                self._grace.stop()
                self._clear_pending()
                if message.get('view') is None:
                    self.current_view = None
                    self.changed.emit()
                    return
            elif kind in ('roster','control') and self.member_id:
                self._receive_room(message['room'])
                if message.get('ack') == self._pending:
                    self._clear_pending()
                if message.get('reason'):
                    self._feedback(str(message['reason'])[:128])
                self.changed.emit()
                return
            elif kind=='last_result' and self.member_id:
                result = message['result']
                previous = self._guest_view(result['view'], result['view_seat'], result['seat'] is None)
                if previous['series']['complete'] and result['series_id']!=self.series_id:
                    self.last_result = result
                    self.changed.emit()
                return
            elif kind == 'state' and self.member_id and message.get('group')==self.series_id:
                if 'room' in message:
                    self._receive_room(message['room'])
                if message.get('ack') == self._pending:
                    self._clear_pending()
                if self.current_view and message['view']['revision'] < self.current_view['revision']:
                    return
                if self.is_observer:
                    self.view_seat = message['view']['seat']
                if message.get('status') not in ('playing','finished','reconnecting'):
                    raise ValueError
                self.status = message['status']
            else:
                return
            view = self._guest_view(message['view'], self.view_seat, self.is_observer)
            if view['config'] != self.config:
                raise ValueError
        except (ValueError,TypeError,KeyError,IndexError):
            return self._end('收到的房间状态无效')
        self._present(view)
        if message.get('reason'):
            self._feedback(str(message['reason'])[:128])

    def _remove_member(self, member):
        peer = member.peer
        if member.seat is not None:
            if self._game and not self._game.series_finished:
                self._new_series()
                self.message = '选手已离房，本轮结束。可以重新报名。'
            elif self._game is None:
                self.ready[member.seat] = False
                self._decks[member.seat] = None
        self._members.pop(member.id,None)
        if peer is not None:
            self._transport.disconnect(peer)
        self._announce()

    def _peer_lost(self, peer):
        self._candidates.discard(peer)
        if self.role != 'host':
            return
        member = next((m for m in self._members.values() if m.peer==peer),None)
        if member is None:
            return
        member.peer = None
        member.disconnect_count += 1
        generation = member.disconnect_count
        self._announce()
        def expire():
            if (self.role=='host' and self._members.get(member.id) is member and member.peer is None
                    and member.disconnect_count==generation):
                self._remove_member(member)
        QTimer.singleShot(_GRACE_MS,self,expire)

    def _dispose(self):
        transport, self._transport = self._transport, None
        if transport is not None:
            transport.close()
            transport.setParent(QCoreApplication.instance())
            transport.deleteLater()

    def _transport_lost(self, transport, reason):
        if transport is not self._transport:
            return
        self._dispose()
        self._clear_pending()
        if self.role == 'guest' and self._resume:
            self.status, self.message = 'reconnecting', '正在重新连接房间 · 最长 45 秒'
            if not self._grace.isActive():
                self._grace.start()
            self._retry.start()
            self.changed.emit()
        else:
            self._end(reason)

    def _request_timeout(self):
        if self._transport is not None:
            self._transport_lost(self._transport,'房主未应答，请检查房间类型与连接')

    def _end(self, reason):
        self.leave()
        self._feedback(reason)

    def leave(self):
        if self.role == 'idle':
            return
        self._deadline.stop()
        self._retry.stop()
        self._grace.stop()
        self._observer_push.stop()
        self._observer_snapshot = None
        self.clock.sync(None)
        transport = self._transport
        role, self.role = self.role, 'idle'
        if transport is not None:
            if role == 'host':
                for m in tuple(self._members.values()):
                    if m.peer is not None:
                        transport.send(m.peer,_packet('closed',reason='房主已关闭房间'))
            elif self._resume:
                transport.send(_packet('leave'))
            self._dispose()
        self.status = 'idle'
        self.ruleset = DEFAULT_ROOM_RULESET
        self._requested_ruleset = None
        self.config = DEFAULT_MATCH.as_dict()
        self.seat = self.current_view = self._game = self.last_result = None
        self.member_id = self.series_id = self._previous_group = ''
        self._joining_name = ''
        self.view_seat = 0
        self.members = []
        self._members.clear()
        self.ready = [False,False]
        self._decks = [None,None]
        self._deck_identity = None
        self.names = ['', '']
        self.avatars = ['', '']
        self.invite = self.room_code = self.message = ''
        self._resume = self._secret = self._salt = self._pending = self._pending_op = None
        self._target = self._relay_url = self._password_text = ''
        self._candidates.clear()
        self._attempts.clear()
        self.changed.emit()
