"""Embedded naval duel. The web surface presents the engine's view of a single seat."""
from __future__ import annotations

import json
from pathlib import Path
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from PySide6.QtCore import QIODevice, QObject, QSaveFile, QTimer, QUrl, Signal, Slot
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..duel_achievements import card_key
from ..duel_card_rating import TEST_SHIP_IDS
from ..duel_engine import (ACHIEVEMENT_KEYS, CATALOG, DEFAULT_ACHIEVEMENTS, DEFAULT_SHIPS, SHIP_KEYS, DuelGame,
                           catalog, validate_match_roster, validate_roster)
from ..duel_match import DEFAULT_MATCH, MAX_HONOR_COUNT, MAX_SHIP_COUNT, command_limits, match_config
from ..duel_opponents import DEFAULT_DIFFICULTY, DIFFICULTIES, EXERCISE_FLEETS
from ..duel_lesson import GuidedExercise
from ..duel_fleet_catalog import duel_smoke_variant
from ..f1_ratings.achievement_catalog import ACHIEVEMENT_COPY, highest_earned_achievement_rows
from ..query_ratings import player_ratings
from ..ship_traits import ABILITIES as NATIVE_ABILITIES
from .duel_local_audio import load_duel_audio
from .duel_avatar import avatar_url, local_avatar
from .duel_local_music import load_music_tracks
from .duel_turn_clock import DuelTurnClock
from .motion import motion_enabled, subscribe_motion


_AUDIO_LEVELS = {'master': .72, 'buttons': .70, 'sfx': .75, 'music': .36}
_AUDIO_SWITCHES = {'muted': False, 'musicMuted': False}


def _native_equipment():
    source = Path(__file__).with_name('duel_web') / 'native_equipment.json'
    source_data = json.loads(source.read_text(encoding='utf8'))
    return source_data['build'], {sid: _slot_lines(slots) for sid, slots in source_data['ships'].items()}


def _slot_lines(slots):
    names = {'crashCrew': '损害管制小组', 'torpedoReloader': '鱼雷装填助推器',
             'hydrophone': '水听器', 'subsEnergyFreeze': '蓄电池储备', 'fastRudders': '舵机增效',
             'goDeep': '快速下潜', 'healForsage': '中队引擎冷却',
             'planeTacticalFighters': '巡逻战斗机', 'planeSmokeGenerator': '机载烟幕发生器',
             'activeManeuvering': '规避机动', 'tacticalFireExtinguishing': '空中灭火支援',
             'tacticalBuffHeal': '空中维修支援'}
    smoke = {'fuel_smoke': '燃油烟幕', 'creeping_smoke': '徐进烟幕（火车烟）',
             'short_smoke': '短发烟幕', 'smoke': '发烟器'}
    lines = []
    for slot in slots:
        choices = []
        for option in slot['choices']:
            kind = option['type']
            label = names.get(kind) or NATIVE_ABILITIES.get(kind, (f'特殊配备 · {kind}',))[0]
            if kind == 'smokeGenerator':
                label = smoke[duel_smoke_variant(option.get('title') or option.get('id'), option.get('variant'))]
            charges = option['charges']
            seconds = option['seconds']
            details = []
            if isinstance(seconds, (int, float)) and seconds > 0:
                details.append(f'{seconds:g} 秒')
            if isinstance(charges, int):
                details.append('不限次' if charges == -1 else f'{charges} 次')
            choices.append(dict(icon=option['id'], label=label + ('（' + '，'.join(details) + '）' if details else '')))
        lines.append(dict(slot=slot['slot'] + 1, choices=choices))
    return lines


def _native_squadrons():
    source = Path(__file__).resolve().parents[1] / 'duel_squadron_metadata.json'
    ships = json.loads(source.read_text(encoding='utf8'))['ships']
    return {sid: [dict(name=g['name'], type=g['type_label'] + (' · 牌桌出击组' if g['selected'] else ' · 备选模块'),
                       slots=_slot_lines(g['slots'])) for g in groups] for sid, groups in ships.items()}


def snapshot_loadout(profile):
    """Use only the opened public PvP projection, pinning exact hull IDs."""
    if not profile or profile.get('account_status') != 'ok' or profile.get('mode') != 'pvp':
        return {}
    matches = {spec.ship_id: key for key, spec in CATALOG.items() if spec.kind == 'ship'}
    fleet = {}
    for row in profile.get('ships', ()):
        sid = str(row.get('ship_id'))
        if sid in TEST_SHIP_IDS:
            continue
        card = row.get('duel_card')
        if not isinstance(card, dict):
            continue
        grade = card.get('rarity')
        if grade is None:
            # A projected card can have battles but no server benchmark yet.
            grade = '白'
        if row.get('tier') == 10 and sid in matches and grade in ('白', '绿', '蓝', '紫', '金', '红'):
            key = matches[sid]
            fleet[key] = {'ship_id': sid, 'name': CATALOG[key].name, 'rarity': grade}
    return fleet


class _Bridge(QObject):
    changed = Signal(str)
    panelActive = Signal(bool)
    audioChanged = Signal(str)

    @Slot()
    def ready(self):
        self.parent().publish(include_reference=True)

    @Slot(str, float, result=bool)
    def playButtonCue(self, cue, level):
        panel = self.parent()
        sound = getattr(panel.host, 'ui_sound', None)
        return bool(panel.isVisible() and sound is not None and sound.play_duel_button(cue, level))

    @Slot(str)
    def dispatch(self, raw):
        if len(raw) > 8192:
            return
        panel = self.parent()
        packet = None
        try:
            packet = json.loads(raw)
            if not isinstance(packet, dict):
                raise ValueError('操作格式无效')
            panel.dispatch(packet)
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as exc:
            if isinstance(packet, dict) and packet.get('type') == 'audio':
                self.audioChanged.emit(json.dumps(panel.get_audio()))
            if isinstance(exc, (OSError, sqlite3.Error)):
                kind = 'storage'
            else:
                operation = packet.get('type') if isinstance(packet, dict) else None
                kind = {'fleet':'account', 'deck':'settings', 'audio':'settings',
                        'featured-ship':'settings', 'solo':'settings', 'room-deck':'room', 'lobby':'room'}.get(operation,'action')
                if panel.lesson is not None and operation in ('action','lessonRead','lessonStart'):
                    kind = 'lesson'
            panel.publish(str(exc),notice_kind=kind)


class DuelPanel(QWidget):
    query_requested = Signal()

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self.web = self.room = self.lobby = self.solo = None
        self.lesson = None
        self.bridge = _Bridge(self)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self._bot_turn)
        self.clock = DuelTurnClock(self._turn_timeout, self)
        self.match_config = DEFAULT_MATCH
        self.difficulty = DEFAULT_DIFFICULTY
        self.account_avatar = ''
        self.pref_path = Path(host.library.root) / 'duel-deck.json'
        self.history_path = self.pref_path.with_name('duel-results.sqlite3')
        self.match_id, self.recorded_id = '', ''
        self.audio = dict(muted=False, master=.72, sfx=.75)
        self.lineup, self.honors = DEFAULT_SHIPS, DEFAULT_ACHIEVEMENTS
        self.profile_label = self.selected_fleet = self.suggested_fleet = ''
        self.fleet_options = {}
        self.mapping_saved = False
        self.mapped_account = None
        self.featured_ships = {}
        self.fleet = {}
        self.solo_name = ''
        self.career_power, self.earned_titles = None, []
        self.kit = {}
        self.equipment_build = ''
        self.local_audio = {}
        self.native_audio = set()
        self.pacific_audio = set()
        self.music_tracks = []
        self.squadrons = {}
        self.art_kinds = {}
        try:
            if self.pref_path.stat().st_size <= 65_536:
                pref = json.loads(self.pref_path.read_text(encoding='utf-8'))
                if isinstance(pref, dict):
                    if pref.get('difficulty') in DIFFICULTIES:
                        self.difficulty = pref['difficulty']
                    lineup = pref.get('lineup')
                    if isinstance(lineup, list) and len(DEFAULT_SHIPS) <= len(lineup) <= MAX_SHIP_COUNT:
                        # Keep the saved ordering and deck size through catalog retirements.
                        # _mapped_lineup fills from the selected account before the player sees it.
                        kept = (key for key in lineup if isinstance(key, str) and key in SHIP_KEYS)
                        self.lineup = tuple(dict.fromkeys((*kept, *DEFAULT_SHIPS, *SHIP_KEYS)))[:len(lineup)]
                    honors = pref.get('achievements')
                    if isinstance(honors, list) and len(honors) <= MAX_HONOR_COUNT:
                        self.honors = tuple(dict.fromkeys(key for key in honors if isinstance(key, str) and key in ACHIEVEMENT_KEYS))
                    if 'audio' in pref:
                        self.audio = self._audio_settings(pref['audio'])
                    account = pref.get('mapped_account')
                    if isinstance(account, list) and len(account) == 2 and all(isinstance(part, str) for part in account):
                        self.mapping_saved = True
                        self.mapped_account = tuple(account)
                    featured = pref.get('featured_ships')
                    if isinstance(featured, dict):
                        self.featured_ships = {
                            identity: key for identity, key in featured.items()
                            if type(key) is str and key in CATALOG and CATALOG[key].kind == 'ship'
                        }
        except (OSError, ValueError, TypeError, KeyError):
            pass

    def _set_deck(self, lineup, achievements):
        if not isinstance(lineup, list) or not isinstance(achievements, list):
            raise ValueError('请选择有效的舰船和成就编成')
        validate_roster(lineup, achievements)
        self._require_mapped_lineup()
        if any(key not in self.fleet for key in lineup):
            raise ValueError('只能编入当前映射账号有战绩的战舰')
        if any(key not in self.earned_titles for key in achievements):
            raise ValueError('只能编入当前映射账号已解锁的成就牌')
        self._save_preferences(lineup, achievements, self.audio)
        self.lineup, self.honors = tuple(lineup), tuple(achievements)

    def _mapped_lineup(self):
        # Keep valid saved selections and fill open slots from this account's fleet.
        preferred = dict.fromkeys((*self.lineup, *DEFAULT_SHIPS, *CATALOG))
        return tuple(key for key in preferred if key in self.fleet)[:min(MAX_SHIP_COUNT, len(self.lineup))]

    def _require_mapped_lineup(self):
        if not self.selected_fleet:
            raise ValueError('请先选择映射账号')
        lineup = self._mapped_lineup()
        if len(lineup) < len(DEFAULT_SHIPS):
            raise ValueError('该账号需要至少六艘有随机战记录的可用 X 级战舰才能开局')
        return lineup

    def _achievement_slots(self):
        return min(MAX_HONOR_COUNT, len(self.earned_titles))

    def _match_deck(self, packet, config):
        self._require_mapped_lineup()
        if packet.get('fleet') != self.selected_fleet:
            raise ValueError('映射账号已切换，请重新选择出战牌组')
        lineup, honors = packet.get('lineup'), packet.get('achievements')
        validate_match_roster(lineup, config, honors)
        if len(lineup) != config.ship_count:
            raise ValueError(f'本场需提交恰好 {config.ship_count} 艘舰船')
        if len(honors) > config.honor_count:
            raise ValueError(f'本场最多可提交 {config.honor_count} 张成就牌')
        if any(key not in self.fleet for key in lineup):
            raise ValueError('出战舰船必须来自当前映射账号')
        if any(key not in self.earned_titles for key in honors):
            raise ValueError('只能携带当前映射账号已解锁的成就牌')
        return tuple(lineup), tuple(honors)

    def _pick_room_deck(self):
        if self.room.can_prepare and self.page:
            message = ''
            if not self.selected_fleet or len(self.fleet) < len(DEFAULT_SHIPS):
                message = self._refresh_fleet()
            self.publish(message)
            if self.selected_fleet and len(self.fleet) >= len(DEFAULT_SHIPS):
                config = json.dumps(self.room.config)
                self.page.runJavaScript(f'window.DuelUI.openRoomDeck({config})')
            else:
                self.page.runJavaScript('window.DuelUI.openRoomAccount()')

    def _mapped_honors(self):
        preferred = dict.fromkeys((*self.honors, *self.earned_titles))
        return tuple(key for key in preferred if key in self.earned_titles)[:len(self.honors)]

    def _featured_account_key(self):
        return ':'.join(self.mapped_account) if self.selected_fleet and self.mapped_account else ''

    def _featured_ship(self):
        key = self.featured_ships.get(self._featured_account_key(), '')
        return key if key in self.fleet else ''

    def _set_featured_ship(self, key):
        identity = self._featured_account_key()
        if not identity:
            raise ValueError('请先选择映射账号')
        if not isinstance(key, str) or key and key not in self.fleet:
            raise ValueError('主力舰需来自当前映射账号')
        previous = self.featured_ships.copy()
        if key:
            self.featured_ships[identity] = key
        else:
            self.featured_ships.pop(identity, None)
        try:
            self._save_preferences(self.lineup, self.honors, self.audio)
        except OSError:
            self.featured_ships = previous
            raise

    def _save_preferences(self, lineup, achievements, audio, *, difficulty=None):
        prefs = dict(lineup=lineup, achievements=achievements, audio=audio)
        level = self.difficulty if difficulty is None else difficulty
        if level != DEFAULT_DIFFICULTY:
            prefs['difficulty'] = level
        if self.mapping_saved:
            prefs['mapped_account'] = self.mapped_account
        if self.featured_ships:
            prefs['featured_ships'] = self.featured_ships
        data = json.dumps(prefs).encode()
        file = QSaveFile(str(self.pref_path))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly) or file.write(data) != len(data) or not file.commit():
            raise OSError('演习偏好保存失败')

    @staticmethod
    def _audio_settings(value):
        if (not isinstance(value, dict) or not {'muted', 'master', 'sfx'} <= value.keys()
                or not value.keys() <= (_AUDIO_LEVELS.keys() | _AUDIO_SWITCHES.keys())):
            raise ValueError('音量设置无效')
        for key, item in value.items():
            if key in _AUDIO_LEVELS and (type(item) not in (int, float) or not 0 <= item <= 1):
                raise ValueError('音量设置无效')
            if key in _AUDIO_SWITCHES and type(item) is not bool:
                raise ValueError('静音设置无效')
        return dict(value)

    def get_audio(self):
        """Return the complete mix, including defaults for older saved decks."""
        return {**_AUDIO_LEVELS, **_AUDIO_SWITCHES, **self.audio}

    def set_audio(self, settings):
        """Apply a validated patch from either settings panel, then notify the web view."""
        if not isinstance(settings, dict):
            raise ValueError('音量设置无效')
        updated = self._audio_settings({**self.audio, **settings})
        if updated != self.audio:
            self._save_preferences(self.lineup, self.honors, updated)
            self.audio = updated
        audio = self.get_audio()
        self.bridge.audioChanged.emit(json.dumps(audio))
        return audio

    def _record_finished(self, mode, ruleset, seat, view):
        series = view['series']
        record_id = f"{self.match_id}/{series['round']}" if series['best_of'] > 1 else self.match_id
        if not self.match_id or self.recorded_id == record_id:
            return
        owner, enemy = view['players'][seat], view['players'][1-seat]
        outcome = 'draw' if view['winner'] == 'draw' else 'win' if view['winner'] == seat else 'loss'
        with closing(sqlite3.connect(self.history_path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS results (match_id TEXT PRIMARY KEY, played_at TEXT NOT NULL, '
                       'mode TEXT, ruleset TEXT, winner TEXT, turns INTEGER, hp INTEGER, enemy_hp INTEGER)')
            db.execute('INSERT OR IGNORE INTO results VALUES (?,?,?,?,?,?,?,?)',
                       (record_id, datetime.now(timezone.utc).isoformat(timespec='seconds'), mode, ruleset,
                        outcome, owner['turns'], owner['hp'], enemy['hp']))
            chart = view.get('conquest')
            if chart:
                db.execute('CREATE TABLE IF NOT EXISTS conquest_results (match_id TEXT PRIMARY KEY, map_name TEXT, '
                           'mode_label TEXT, score INTEGER, enemy_score INTEGER, reason TEXT)')
                db.execute('INSERT OR IGNORE INTO conquest_results VALUES (?,?,?,?,?,?)',
                           (record_id, chart['map_name'], chart['mode'], chart['score'][seat],
                            chart['score'][1-seat], view.get('victory_reason')))
            if series['best_of'] > 1:
                db.execute('CREATE TABLE IF NOT EXISTS series_results (match_id TEXT PRIMARY KEY, series_id TEXT, '
                           'best_of INTEGER, game_no INTEGER, own_wins INTEGER, rival_wins INTEGER, series_complete INTEGER)')
                db.execute('INSERT OR IGNORE INTO series_results VALUES (?,?,?,?,?,?,?)',
                           (record_id, self.match_id, series['best_of'], series['round'],
                            series['wins'][seat], series['wins'][1-seat], series['complete']))
        self.recorded_id = record_id

    def _history(self):
        if not self.history_path.exists():
            return []
        with closing(sqlite3.connect(self.history_path)) as db:
            db.row_factory = sqlite3.Row
            fields = 'played_at, mode, ruleset, winner, turns, hp, enemy_hp'
            source = 'results'
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='conquest_results'").fetchone():
                fields += ', map_name, mode_label, score, enemy_score, reason'
                source += ' LEFT JOIN conquest_results USING (match_id)'
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='series_results'").fetchone():
                fields += ', best_of, game_no, own_wins, rival_wins, series_complete'
                source += ' LEFT JOIN series_results USING (match_id)'
            return [dict(row) for row in db.execute(f'SELECT {fields} FROM {source} '
                                                    'ORDER BY played_at DESC, results.rowid DESC LIMIT 20')]

    def _sync_fleet(self):
        query = self.host.query_center_panel
        career = getattr(query, 'career', None)
        current = getattr(query, 'profile', None)
        recent = career.list_profiles() if career else []
        latest = {(row['region'], str(row['account_id'])): row for row in recent}
        self.fleet_options = {
            str(row['snapshot_id']): row for row in recent
            if row.get('account_status', row.get('status')) == 'ok'
            and 'pvp' in row.get('modes', ()) and row.get('snapshot_id') is not None
        }
        self.suggested_fleet = ''
        if current and current.get('account_status') == 'ok' and current.get('snapshot_id') is not None:
            identity = (current.get('region'), str(current.get('account_id')))
            record = latest.get(identity)
            if record:
                token = str(record['snapshot_id'])
                if token in self.fleet_options:
                    self.suggested_fleet = token
            elif snapshot_loadout(current):
                token = str(current['snapshot_id'])
                self.fleet_options[token] = current
                self.suggested_fleet = token
        restored = next((sid for sid, row in self.fleet_options.items()
                         if (row.get('region'), str(row.get('account_id'))) == self.mapped_account), '')
        if self.mapped_account and not restored:
            self.mapping_saved = False
        self._apply_fleet(restored)

    def _apply_fleet(self, token):
        if not isinstance(token, str) or token and token not in self.fleet_options:
            raise ValueError('请选择可用的公开账号快照')
        query = self.host.query_center_panel
        row = self.fleet_options.get(token)
        profile, detail = None, {}
        if row:
            career = getattr(query, 'career', None)
            profile = career.profile(row['region'], row['account_id'], 'pvp', snapshot_id=row['snapshot_id']) if career else None
            if profile and profile.get('account_status') == 'ok':
                detail = player_ratings(career, profile)
            elif row is getattr(query, 'profile', None) and snapshot_loadout(row):
                profile = row
                current_detail = getattr(query, 'detail', None)
                if isinstance(current_detail, dict):
                    detail = current_detail
            else:
                raise ValueError('此账号的公开随机战快照已不可用')
        png = None
        if profile:
            identity = (profile['region'], str(profile['account_id']))
            lookup = getattr(query, 'service', None)
            if lookup is not None:
                try:
                    png = lookup.cached_dog_tags([identity]).get(identity)
                except (ValueError, OSError, sqlite3.Error):
                    pass
            current = getattr(query, 'profile', None) or {}
            if not png and (current.get('region'), str(current.get('account_id'))) == identity:
                png = getattr(query, '_active_dog_tag_png', None)
        self.account_avatar = local_avatar(png)
        self.selected_fleet = token
        self.fleet = snapshot_loadout(profile)
        self.profile_label = str(profile.get('nickname') or '已载入账号') if profile else ''
        power = detail.get('power')
        self.career_power = power if type(power) is int and power >= 0 else None
        earned = {card_key(row['id']) for row in highest_earned_achievement_rows(
            detail.get('achievement_gallery') or []) if row.get('id') in ACHIEVEMENT_COPY}
        self.earned_titles = [key for key in ACHIEVEMENT_KEYS if key in earned]

    def _select_fleet(self, token):
        if not token:
            raise ValueError('请先选择映射账号')
        previous = (self.selected_fleet, self.fleet, self.profile_label, self.career_power, self.earned_titles, self.account_avatar)
        self._apply_fleet(token)
        row = self.fleet_options.get(token)
        old = self.mapped_account, self.mapping_saved
        self.mapped_account = (row['region'], str(row['account_id']))
        self.mapping_saved = True
        try:
            self._save_preferences(self.lineup, self.honors, self.audio)
        except OSError:
            self.mapped_account, self.mapping_saved = old
            (self.selected_fleet, self.fleet, self.profile_label, self.career_power, self.earned_titles, self.account_avatar) = previous
            raise

    def _refresh_fleet(self):
        try:
            self._sync_fleet()
        except (OSError, ValueError, KeyError, sqlite3.Error):
            self._apply_fleet('')
            self.fleet_options = {}
            self.suggested_fleet = ''
            self.mapping_saved = False
            return '公开账号暂时无法读取，请在战绩查询中刷新'
        return ''

    def _init_surface(self):
        from PySide6.QtWebChannel import QWebChannel
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from .duel_room import DuelRoomController

        entry = Path(__file__).with_name('duel_web') / 'index.html'
        if not entry.is_file():
            raise OSError('缺少演习牌桌资源')
        self.equipment_build, self.kit = _native_equipment()
        self.squadrons = _native_squadrons()
        self.local_audio, self.native_audio, self.pacific_audio = load_duel_audio(self.pref_path.parent)
        self.music_tracks = load_music_tracks(self.pref_path.parent)
        art = json.loads((entry.parent/'hulls'/'sources.json').read_text(encoding='utf8'))['hulls']
        self.art_kinds = {key: row.get('art_status', 'render') for key, row in art.items()}
        entry_url = QUrl.fromLocalFile(str(entry.resolve()))

        class GamePage(QWebEnginePage):
            def acceptNavigationRequest(self, url, navigation_type, main_frame):
                return main_frame and url == entry_url

        self.web = QWebEngineView(self)
        self.web.setAccessibleName('舰历对决牌桌')
        self.page = GamePage(self.web)
        self.web.setPage(self.page)
        self.channel = QWebChannel(self.page)
        self.channel.registerObject('bridge', self.bridge)
        self.page.setWebChannel(self.channel)
        self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
        self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
        self.web.setAcceptDrops(False)
        self.layout_box.addWidget(self.web)
        self.room = DuelRoomController(self)
        self.room.changed.connect(self.publish)
        self.room.notice.connect(lambda text: self.publish(text,notice_kind='room'))
        subscribe_motion(self, lambda _: self.publish())
        self.web.setUrl(entry_url)

    def showEvent(self, event):
        super().showEvent(event)
        audio_changed = False
        if self.web is None:
            try:
                self._init_surface()
            except (ImportError, OSError) as exc:
                if not self.layout_box.count():
                    self.layout_box.addWidget(QLabel(f'舰历对决加载失败：{exc}', self))
                return
        else:
            clips, native, pacific = load_duel_audio(self.pref_path.parent)
            tracks = load_music_tracks(self.pref_path.parent)
            audio_changed = (clips != self.local_audio or native != self.native_audio
                             or pacific != self.pacific_audio or tracks != self.music_tracks)
            self.local_audio, self.native_audio, self.pacific_audio = clips, native, pacific
            self.music_tracks = tracks
        message = self._refresh_fleet() if not self.solo and self.room.role == 'idle' else ''
        self.publish(message, include_reference=audio_changed)
        self.bridge.panelActive.emit(True)
        self._schedule_bot()

    def hideEvent(self, event):
        self.timer.stop()
        self.clock.pause()
        self.bridge.panelActive.emit(False)
        super().hideEvent(event)

    def publish(self, message='', *, include_reference=False, notice_kind='account'):
        if not self.web:
            return
        room = self.room
        online = room is not None and room.role != 'idle'
        self.clock.sync(self.solo, running=self.isVisible())
        if online:
            view = room.view_snapshot()
        elif self.lesson is not None:
            view = self.lesson.view()
        else:
            view = self.clock.annotate(self.solo.view(0)) if self.solo else None
        seat = view['seat'] if online and view else (room.view_seat if online else 0)
        if not view:
            self.match_id = ''
        elif online:
            self.match_id = f'{room.series_id}/{room.member_id}'
        elif not self.match_id:
            self.match_id = secrets.token_hex(16)
        if online and view and (room.pending or room.status == 'reconnecting'):
            view = dict(view, legal=[], command_shortfalls={}, weapon_previews={},
                        **({'turn_remaining_ms': None} if room.status == 'reconnecting' else {}))
        career_command = None
        if self.selected_fleet and not online and self.lesson is None:
            opening, cap = command_limits(self.career_power)
            career_command = dict(opening_command=opening, command_cap=cap)
        packet = dict(screen='game' if view else 'home', mode='room' if online else 'solo', view=view,
                      max_ship_count=MAX_SHIP_COUNT,
                      seat=seat, message=message, notice_kind=notice_kind, reduced_motion=not motion_enabled(self),
                      career_power=self.career_power if career_command else None, career_command=career_command,
                      earned_titles=self.earned_titles if self.selected_fleet else [], difficulty=self.difficulty,
                      avatars=[avatar_url(tile) for tile in (room.avatars if online else
                              ('' if self.lesson else self.account_avatar, ''))],
                      names=room.names if online else [self.solo_name or '我方指挥部', '演习舰队'],
                      match_config=self.match_config.as_dict(), room_status=room.status if room else 'idle', ruleset=room.ruleset if online else
                      ('career' if self.selected_fleet and self.lesson is None else 'standard'))
        if online and room.status=='reconnecting':
            packet['reconnect_message'] = room.message
        if online:
            packet.update(room_code=room.room_code, room_config=room.config, room_seat=room.seat,
                          spectating=room.is_observer, room_member_id=room.member_id, room_members=room.members,
                          room_series_id=room.series_id, room_ready=list(room.ready), room_can_prepare=room.can_prepare,
                          room_pending=room.pending)
        if include_reference or not view:
            packet['client_equipment'] = self.kit
            packet['equipment_build'] = self.equipment_build
            packet['client_squadrons'] = self.squadrons
            packet['art_kinds'] = self.art_kinds
            packet['audio'] = self.get_audio()
        if include_reference:
            packet['local_audio'] = self.local_audio
            packet['native_audio'] = sorted(self.native_audio)
            packet['pacific_audio'] = sorted(self.pacific_audio)
            packet['music_tracks'] = self.music_tracks
            packet['panel_active'] = self.isVisible()
        if view and view['phase'] == 'finished' and self.lesson is None and (not online or not room.is_observer):
            try:
                self._record_finished(packet['mode'], packet['ruleset'], seat, view)
            except sqlite3.Error:
                packet['message'] = '本局已结束，战历写入失败'
                packet['notice_kind'] = 'storage'
        if not view:
            cards = catalog(self.fleet if self.selected_fleet else None)
            packet['solo_opponents'] = {
                level: dict(label=plan.label, grades=[grade for key, grade in plan.ships],
                            honors=[dict(name=CATALOG[key].name, rarity=CATALOG[key].rarity) for key in plan.honors],
                            tactics=plan.tactics) for level, plan in EXERCISE_FLEETS.items()
            }
            packet.update(catalog=cards, lineup=self._mapped_lineup(), achievements=self._mapped_honors(),
                          achievement_slots=self._achievement_slots(), featured_ship=self._featured_ship(),
                          fleet_ship_keys=tuple(self.fleet),
                          fleet=self.selected_fleet, suggested_fleet=self.suggested_fleet,
                          choose_fleet_on_entry=not self.mapping_saved,
                          fleets=[dict(id=sid, label=row.get('nickname') or row['account_id'],
                                       region=row['region'], date=row.get('timestamp'),
                                       ships_status=row.get('ships_status'))
                                  for sid, row in self.fleet_options.items()])
            try:
                packet['history'] = self._history()
            except sqlite3.Error:
                packet['history'] = []
                packet['message'] = '本地战历暂时无法读取'
                packet['notice_kind'] = 'storage'
        self.bridge.changed.emit(json.dumps(packet, ensure_ascii=False, separators=(',', ':')))

    def dispatch(self, packet):
        kind = packet.get('type')
        room = self.room
        live_series = room.series_id if room and room.role != 'idle' else None
        if (kind in ('action', 'watch-seat', 'participation', 'withdraw-series', 'room-deck', 'fleet')
                and packet.get('series_id') != live_series):
            raise ValueError('本轮比赛已更新，请使用当前房间或牌桌')
        if kind == 'lessonStart':
            if self.room.role != 'idle' or (self.solo is not None and self.lesson is None):
                raise ValueError('请先结束当前对局')
            if packet.get('lesson_id') != (self.lesson.id if self.lesson else None):
                raise ValueError('教学局已更新')
            self.timer.stop()
            self.clock.sync(None)
            self.lesson = GuidedExercise()
            self.solo = self.lesson.game
            self.solo_name = '教学舰队'
            self.publish()
        elif kind == 'lessonRead':
            if self.lesson is None or packet.get('lesson_id') != self.lesson.id:
                raise ValueError('教学局已更新')
            self.lesson.read(packet.get('step'))
            self.publish()
            self._schedule_bot()
        elif kind == 'audio':
            self.set_audio(packet.get('audio'))
        elif kind == 'action':
            revision = packet.get('revision')
            if type(revision) is not int or (packet.get('lesson_id') is not None and self.lesson is None):
                raise ValueError('牌桌状态已更新')
            if self.room.role != 'idle':
                if self.room.is_observer:
                    raise ValueError('观战席只能查看牌桌')
                self.room.act(packet.get('action'), revision)
                return
            if not self.solo or revision != self.solo.revision:
                raise ValueError('牌桌状态已更新')
            action = packet.get('action')
            if self.lesson is not None:
                if packet.get('lesson_id') != self.lesson.id:
                    raise ValueError('教学局已更新')
                self.lesson.apply(action)
            else:
                self.solo.apply(0, action)
                if action['type'] == 'series_ready':
                    self.solo.apply(1, action)
            self.publish()
            self._schedule_bot()
        elif kind == 'home':
            self.timer.stop()
            self.clock.sync(None)
            self.solo = None
            self.lesson = None
            if self.room.role != 'idle':
                self.room.leave()
            self.publish(self._refresh_fleet())
        elif kind == 'lobby':
            if self.solo:
                raise ValueError('请先返回演习港')
            if self.room.role == 'idle':
                if not self.room.set_identity(self.profile_label, self.account_avatar):
                    raise ValueError(self.room.message)
            from .duel_lobby import DuelLobby
            if self.lobby is None:
                self.lobby = DuelLobby(self.room, self)
                self.lobby.pick_deck.connect(self._pick_room_deck)
            self.lobby.refresh()
            self.lobby.show()
            self.lobby.raise_()
            self.lobby.activateWindow()
        elif kind == 'watch-seat':
            which = packet.get('seat')
            if (room.role == 'idle' or not room.is_observer or type(which) is not int or which not in (0, 1)
                    or not room.watch_seat(which)):
                raise ValueError(room.message or '当前无法切换观战视角')
        elif kind == 'participation':
            playing = packet.get('playing')
            if room.role == 'idle' or type(playing) is not bool or not room.set_participation(playing):
                raise ValueError(room.message or '当前无法更换比赛席位')
        elif kind == 'withdraw-series':
            if room.role == 'idle' or not room.withdraw_series():
                raise ValueError(room.message or '当前无法退出本轮')
        elif kind == 'fleet' and room.role != 'idle':
            if not room.can_prepare:
                raise ValueError('请先报名，提交编成前可选择映射账号')
            self._select_fleet(packet.get('fleet'))
            self._pick_room_deck()
        elif kind == 'room-deck':
            if not self.room.can_prepare or self.room.room_code != packet.get('room_code'):
                raise ValueError('房间状态已更新，请重新打开当前房间的选牌页')
            config = match_config(self.room.config)
            lineup, honors = self._match_deck(packet, config)
            if (not self.room.set_deck(lineup, honors, self.fleet, account_name=self.profile_label,
                                       avatar=self.account_avatar, account_power=self.career_power)
                    or not self.room.submit_deck()):
                raise ValueError(self.room.message)
            if self.lobby is not None and self.room.current_view is None:
                self.lobby.refresh()
                self.lobby.show()
                self.lobby.raise_()
        elif kind == 'query' and not self.solo and (room.role == 'idle' or room.can_prepare):
            self.query_requested.emit()
        elif self.solo or self.room.role != 'idle':
            raise ValueError('请先结束当前对局')
        elif kind == 'deck':
            self._set_deck(packet.get('lineup'), packet.get('achievements'))
            self.publish()
        elif kind == 'featured-ship':
            if packet.get('fleet', self.selected_fleet) != self.selected_fleet:
                raise ValueError('映射账号已切换，请重新选择主力舰')
            self._set_featured_ship(packet.get('key'))
            self.publish()
        elif kind == 'fleet':
            self._select_fleet(packet.get('fleet'))
            if self.lobby is not None and self.lobby.isVisible():
                self.lobby.reject()
            self.publish()
        elif kind in ('start', 'solo'):
            config = match_config(packet.get('config', self.match_config))
            difficulty = packet.get('difficulty', self.difficulty)
            if difficulty not in DIFFICULTIES:
                raise ValueError('请选择有效的单人演习强度')
            lineup, honors = self._match_deck(packet, config)
            game = DuelGame(first=secrets.randbelow(2), loadouts=(self.fleet, None), lineups=(lineup, None),
                            battle_mode='conquest', sector_battle=True, config=config, solo_difficulty=difficulty,
                            achievements=(honors, None), account_powers=(self.career_power, None))
            if difficulty != self.difficulty:
                self._save_preferences(self.lineup, self.honors, self.audio, difficulty=difficulty)
            self.solo = game
            self.solo_name = self.profile_label
            self.difficulty = difficulty
            self.match_config = config
            self.publish()
            self._schedule_bot()
        else:
            raise ValueError('未知牌桌操作')

    def _bot_can_act(self):
        if self.lesson is not None:
            return self.lesson.can_bot_act
        return self.solo is not None and self.solo.phase != 'finished' and self.solo.actor == 1

    def _schedule_bot(self):
        if self.isVisible() and self._bot_can_act() and not self.timer.isActive():
            self.timer.start(670 if motion_enabled(self) else 140)

    def _bot_turn(self):
        if not self.isVisible() or not self._bot_can_act():
            return
        if self.lesson is not None:
            self.lesson.play_bot_turn()
        else:
            self.solo.apply(1, self.solo.bot_action())
        self.publish()
        self._schedule_bot()

    def _turn_timeout(self, game):
        if game is self.solo:
            action = game.timeout_action()
            if action is not None:
                self.timer.stop()
                game.apply(game.actor, action)
                self.publish()
                self._schedule_bot()

    def shutdown(self):
        self.timer.stop()
        self.clock.sync(None)
        self.bridge.panelActive.emit(False)
        if self.lobby is not None:
            self.lobby.close()
        if self.room:
            self.room.leave()
