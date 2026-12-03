"""Deterministic, seat-authoritative rules for the Tier X fleet card duel."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
from itertools import combinations
import random
import unicodedata

from .duel_card_rating import TEST_SHIP_IDS, duel_probability_bonus, duel_rarity_bonus
from .duel_fleet_catalog import HULLS
from .duel_match import BASE_MATCH, CLASS_NAMES, DRAW_REPEAT_TURNS, MAX_HONOR_COUNT, MAX_SHIP_COUNT, command_curve, match_config
from .duel_match import CONQUEST_TURN_ENERGY, MAX_ENERGY
from .duel_match import LANE_DISTANCE_KM, TURN_TIME_SECONDS, max_lane_gap, reload_turns
from . import duel_achievements as merit_cards
from . import duel_equipment as equipment
from . import duel_recovery as recovery
from . import duel_shells as shells
from . import duel_sectors
from . import duel_sensors
from . import duel_smoke
from . import duel_squadrons
from . import duel_tactics as tactics
from . import duel_timed
from . import duel_torpedoes as torpedoes
from . import duel_weapon_modes as weapon_modes
from . import duel_opponents
from .f1_ratings.achievement_catalog import ACHIEVEMENT_COPY

RULES_VERSION = 'fleet-duel/32'
FLAGSHIP = 'flagship'
MAX_HP = 18
DISRUPTION_TURNS = 2
DISRUPTION_COMMAND = 2
BOARD_LIMIT = torpedoes.LANES


@dataclass(frozen=True)
class CardSpec:
    key: str
    name: str
    kind: str
    cost: int
    text: str
    art: str
    ship_class: str = ''
    attack: int = 0
    hp: int = 0
    rarity: str = '白'
    ship_id: str = ''
    base_key: str = ''
    achievement_id: str = ''
    achievement_group: str = ''
    achievement_requirement: str = ''
    achievement_flavor: str = ''

    @property
    def rules_key(self):
        return self.base_key or self.key


# These original ship templates also have an on-entry or basic-combat rule shown in hand.
_SHIP_TEXT = {
    'tide': '可在待命区施放烟幕，出航后能向预判舰位发射鱼雷。',
    'dusk': '重雷装填完成即可再次发射。集中一路时，延迟命中造成 3 点鱼雷伤害。',
    'reef': '部署时，为己方旗舰恢复最多 1 点耐久。',
    'wake': '部署后可用引擎增压立即攻击。发动增压后，本回合无法掩护旗舰。',
    'cape': '首次从待命区抵达前线时，对本区一艘可见水面敌舰造成 2 点伤害。优先驻守舰，其次按舰位从小到大。每局限一次。',
    'dawn': '本舰主动攻击时，忽略目标的重装防护。',
    'squall': '部署时，查看敌方伏牌，持续至本回合结束。',
    'foam': '鱼雷装填期间可发动助推，立即装填完毕。下次齐射可多覆盖 1 个舰位，最多 3 路。',
    'shoal': '部署时，抽 1 张牌。',
    'meridian': '部署时，可为一艘受损友舰恢复最多 2 点耐久。',
    'citadel': '部署时，为己方旗舰恢复最多 2 点耐久。',
    'solstice': '重装防护使本舰每次舰炮交战受到的伤害减少 1 点。',
    'estuary': '燃油烟幕生效期间，本舰主动攻击后仍保持隐蔽。',
    'vampire': '徐进烟幕随本舰持续 102 秒，期间可半速转点，无法主动炮击，隐蔽时暂停驻点与旗舰掩护。',
    'daring': '短发烟幕使本舰下次受到的主动攻击伤害减少 2 点。烟幕期间仍可掩护旗舰。',
    'flight': '战术航空中队可暂时解除目标的烟幕遮蔽，并对水面敌舰或已探测潜望镜目标造成 2 点航空伤害。',
    'battery': '副炮对可见敌舰造成 1 点伤害。若目标正掩护旗舰，则造成 2 点。',
    'burst': '连射使本舰下次主动攻击的火力增加 2 点。攻击后，下个己方回合须装填。',
}
_COMMANDS = (
    CardSpec('pursuit', '追击信号', 'order', 1, '敌方无掩护舰时，对敌方旗舰造成 2 点伤害。', 'signal'),
    CardSpec('repair', '港区抢修', 'order', 1, '为一艘受损友舰恢复最多 3 点耐久。', 'signal'),
    CardSpec('salvo', '信标齐射', 'order', 2, '对一艘可见敌舰造成 3 点伤害。', 'signal'),
    CardSpec('watch_bill', '补给签收单', 'order', 1, '从牌库顶往下检索，将首张勤务或反应牌加入手牌。', 'signal'),
    CardSpec('relay_crew', '装填接班', 'order', 1, f'选择一艘主炮正在装填的在场友舰，使其主炮装填推进 1 格（{TURN_TIME_SECONDS} 秒）。已消耗的本回合攻击机会维持原状。', 'signal'),
    CardSpec('smoke', '雾幕转向', 'reaction', 1, '友舰遭到主动攻击时，可消耗 1 点储备翻开。该舰本次受到的伤害减少 2 点。', 'fog'),
    CardSpec('flare', '警戒曳光', 'reaction', 1, '己方旗舰遭到主动攻击时，可消耗 1 点储备翻开。旗舰本次受到的伤害减少 3 点。', 'signal'),
    CardSpec('crossfire', '交叉校射', 'reaction', 1, '友舰受到炮击且能够还击时，可消耗 1 点储备翻开。本次还击火力增加 2 点。', 'signal'),
    CardSpec('lifeboat', '海上救援', 'reaction', 1, '友舰受到炮击时，可消耗 1 点储备翻开。交火结束后从牌库抽 1 张牌，若该友舰沉没则改抽 2 张，均以可抽数量为限。', 'fog'),
    CardSpec('watch', '天空之眼', 'achievement', 1, '查看敌方已盖放的伏牌，持续至本回合结束。', 'signal', rarity='绿'),
    CardSpec('bulwark', '铁壁防线', 'achievement', 1, '友舰遭到主动攻击时，可消耗 1 点储备翻开。由另一艘可掩护的友舰分担减伤后最多 2 点伤害。', 'fog', rarity='紫'),
    CardSpec('mines', '水雷魂', 'achievement', 1, '解除一艘可见敌舰的旗舰掩护并标记该舰。该舰下回合首次主动攻击后受到 2 点鱼雷伤害。回合结束时移除标记，也可用水听或损管清除。', 'signal', rarity='蓝'),
    CardSpec('hero', '人类英雄单位', 'achievement', 2, '选择一艘就绪且尚未主动攻击的友方驱逐舰。本回合火力增加 2 点，下一次换位免费。若鱼雷正在装填，立即装填完毕。回合结束时该舰受到 1 点伤害。', 'signal', rarity='红'),
)

def _build_catalog():
    result = {}
    hull_art = {'DD': 'cyan', 'CA': 'violet', 'BB': 'gold', 'CV': 'violet', 'SS': 'cyan'}
    for key, hull in HULLS.items():
        base_key = hull['base_key']
        text = _SHIP_TEXT.get(base_key) or hull['text']
        result[key] = CardSpec(key, hull['name'], 'ship', hull['cost'], text, hull_art[hull['ship_class']],
                               hull['ship_class'], hull['attack'], hull['hp'], ship_id=hull['ship_id'], base_key=base_key)
    result.update((spec.key, spec) for spec in _COMMANDS)
    for identifier, (group, name, rarity, requirement, flavor) in ACHIEVEMENT_COPY.items():
        key = merit_cards.card_key(identifier)
        spec = result.get(key)
        if spec is None:
            rule = merit_cards.EFFECTS[key]
            spec = CardSpec(key, name, 'achievement', rule.cost, rule.text, 'honor')
        result[key] = replace(spec, name=name, rarity=merit_cards.RARITY_COLORS[rarity],
                              achievement_id=identifier, achievement_group=group,
                              achievement_requirement=requirement, achievement_flavor=flavor)
    return result


CATALOG = _build_catalog()
SHIP_KEYS = tuple(HULLS)
DEFAULT_SHIPS = ('tide', 'dusk', 'reef', 'wake', 'cape', 'dawn')
TRAINING_SHIPS = DEFAULT_SHIPS + ('foam', 'daring', 'solstice', 'meridian', 'battery', 'shoal')
ACHIEVEMENT_KEYS = tuple(k for k, spec in CATALOG.items() if spec.kind == 'achievement')
DEFAULT_ACHIEVEMENTS = ('watch', 'bulwark')
REACTIONS = {'smoke', 'flare', 'crossfire', 'lifeboat', 'bulwark'}


@dataclass
class _Card:
    uid: str
    spec: CardSpec
    hp: int
    ready: bool = False
    attacked: bool = False
    guard: bool = False
    mined: bool = False
    boosted: bool = False
    merit_bonus: int = 0
    deployment_discount: int = 0
    suppressed: bool = False
    contest_bonus: bool = False
    burn_turns: int = 0
    flood_turns: int = 0
    gun_bloom_km: float = 0.
    lane: int | None = None
    sector: str = 'home'
    off_board: bool = False
    last_active_shot: tuple | None = None
    injuries: recovery.RecoveryLedger = field(default_factory=recovery.RecoveryLedger)
    equipment: equipment.Equipment = field(init=False)

    def __post_init__(self):
        self.equipment = equipment.Equipment(self.spec.key)

    @property
    def command_cost(self):
        return max(0, self.spec.cost - self.deployment_discount)

    @property
    def attack(self):
        if not self.spec.attack:
            return 0
        return max(0, self.spec.attack + (2 if self.boosted else 0) + self.equipment.burst_bonus
                   + self.equipment.signature_attack + self.merit_bonus - (2 if self.suppressed else 0))

    @property
    def salvo_power(self):
        if not self.attack:
            return 0
        # The printed rating already includes the real loading rate. Cover the
        # normal cycle once, then apply grade, mode and temporary bonuses once.
        ticks = reload_turns(self.combat_profile['reload_s'])
        return self.attack + (ticks - 1) * HULLS[self.spec.key]['attack']

    @property
    def ordnance_bonus(self):
        if self.spec.kind == 'ship' and not self.spec.attack:
            return duel_rarity_bonus(self.spec.rarity)[0]
        return 0

    @property
    def retaliation(self):
        return 0 if self.equipment.submerged else max(0, self.salvo_power - self.equipment.burst_bonus)

    @property
    def combat_profile(self):
        return tactics.profile(self.spec.ship_id, self.spec.ship_class)

    def view(self, *, preparation=False):
        s = self.spec
        hull = HULLS.get(s.key, {})
        data = dict(uid=self.uid, key=s.key, base_key=s.rules_key, variant=bool(s.base_key and s.base_key != s.key),
                    name=s.name, kind=s.kind, ship_class=s.ship_class,
                    tier=10 if s.kind == 'ship' else None, ship_id=s.ship_id or None, rarity=s.rarity, cost=self.command_cost,
                    attack=self.attack, base_attack=s.attack, hp=self.hp, max_hp=s.hp, ready=equipment.can_attack(self), guard=self.guard,
                    mined=self.mined, boosted=self.boosted, off_board=self.off_board,
                    text=s.text, art=s.art, **self.equipment.view(self))
        if hull:
            accuracy, evasion = duel_probability_bonus(s.rarity)
            data.update(rarity_accuracy_bonus=accuracy, rarity_evasion_bonus=evasion)
            data.update((k, hull[k]) for k in ('base_ship_id','ship_index','nation','edition','source_status',
                                               'aa','aa_native_index','aa_range_km'))
            data['signature'] = dict(hull['signature'])
            if s.ship_id in TEST_SHIP_IDS:
                data['test_ship'] = True
            ammo, caliber = shells.profile(s.ship_id, alternate=weapon_modes.active(self) is not None)
            distance = weapon_modes.gun_range(self, preparation=preparation)
            seconds = weapon_modes.gun_reload(self)
            combat = dict(self.combat_profile, main_range_km=distance, max_lane_gap=max_lane_gap(distance),
                          torpedo_protection_pct=torpedoes.torpedo_protection(s.ship_id),
                          air_detect_km=duel_squadrons.air_detection_km(s.ship_id),
                          salvo_power=self.salvo_power, ordnance_bonus=self.ordnance_bonus,
                          gun_reload_s=seconds, gun_reload_turns=reload_turns(seconds) if seconds else None,
                          gun_cooldown_turns=self.equipment.reloading)
            data.update(shell_types=list(ammo), gun_caliber=caliber, combat_profile=combat,
                        armor_profile=shells.armor_profile(s.ship_id), recovery=recovery.view(self))
        if s.achievement_id:
            data.update(achievement_id=s.achievement_id, achievement_group=s.achievement_group,
                        achievement_requirement=s.achievement_requirement, achievement_flavor=s.achievement_flavor,
                        achievement_effect=merit_cards.EFFECTS[s.key].effect if s.key in merit_cards.EFFECTS else s.key)
        return data


@dataclass
class _Player:
    deck: list
    hp: int = MAX_HP
    max_hp: int = MAX_HP
    hand: list = field(default_factory=list)
    board: list = field(default_factory=list)
    trap: _Card | None = None
    reserve: int = 0
    energy: int = 0
    max_energy: int = 0
    turns: int = 0
    discard_count: int = 0
    fatigue: int = 0
    flagship_lost: bool = False
    command_disruption_turns: int = 0
    command_penalty: int = 0
    supply_delayed: bool = False
    last_sink_turn: int = -3
    repositioned: bool = False
    deployed_ship_ids: set = field(default_factory=set)
    recent_hull_draws: dict = field(default_factory=dict)
    withdraw_open: bool = False
    withdrew: bool = False

    def drawable(self, card):
        return card.spec.kind != 'ship' or self.turns - self.recent_hull_draws.get(
            card.spec.ship_id, -DRAW_REPEAT_TURNS) >= DRAW_REPEAT_TURNS

    def receive_draw(self, card):
        self.deck.remove(card)
        self.hand.append(card)
        if card.spec.kind == 'ship':
            self.recent_hull_draws[card.spec.ship_id] = self.turns


def _ship_override(key, entry):
    if not isinstance(entry, dict) or entry.keys() not in ({'name', 'rarity'}, {'name', 'rarity', 'ship_id'}):
        raise ValueError('舰历卡需要有效的舰名和稀有度')
    name, grade = entry['name'], entry['rarity']
    if not isinstance(name, str) or not name.strip() or len(name) > 60 or any(
            unicodedata.category(ch).startswith('C') for ch in name):
        raise ValueError('舰历卡舰名无效')
    if not isinstance(grade, str):
        raise ValueError('舰历卡稀有度无效')
    attack, health = duel_rarity_bonus(grade)
    if attack is None:
        raise ValueError('舰历卡稀有度无效')
    spec = CATALOG[key]
    if ('ship_id' in entry and str(entry['ship_id']) != spec.ship_id
            or 'ship_id' not in entry and name.strip() != spec.name):
        raise ValueError('舰历所属舰与模板不匹配')
    return replace(spec, name=name.strip(), rarity=grade, attack=spec.attack+attack if spec.attack else 0, hp=spec.hp+health)


def catalog(loadout=None):
    """Use the same adjusted ship templates in the archive and the match."""
    specs = (_ship_override(s.key, loadout[s.key]) if loadout and s.key in loadout else s
             for s in CATALOG.values())
    return [_Card(spec.key, spec, spec.hp).view() for spec in specs]


def validate_roster(lineup, achievements):
    if (not isinstance(lineup, (list, tuple)) or not 6 <= len(lineup) <= MAX_SHIP_COUNT
            or any(type(k) is not str or k not in SHIP_KEYS for k in lineup)
            or len({CATALOG[k].ship_id for k in lineup}) != len(lineup)):
        raise ValueError(f'编成需要 6–{MAX_SHIP_COUNT} 种不同的 X 级舰船')
    if (not isinstance(achievements, (list, tuple)) or len(achievements) > MAX_HONOR_COUNT
            or any(type(k) is not str or k not in ACHIEVEMENT_KEYS for k in achievements)
            or len(set(achievements)) != len(achievements)):
        raise ValueError('最多可编入四张不同的成就牌')


def validate_match_roster(lineup, config, achievements=()):
    """Check the ships that will enter this match, in the commander's chosen order."""
    config = match_config(config)
    validate_roster(lineup, achievements)
    if len(lineup) < config.ship_count:
        raise ValueError(f'此对局需要编成至少 {config.ship_count} 种舰船')
    classes = [CATALOG[k].ship_class for k in lineup[:config.ship_count]]
    for cls, limit in config.class_limits.items():
        count = classes.count(cls)
        if count > limit:
            raise ValueError(f'出战编成中有 {count} 艘{CLASS_NAMES[cls]}，本局上限为 {limit} 艘')


def starter_deck(loadout=None, achievements=None, lineup=None, *, config=BASE_MATCH, exercise_difficulty=None):
    """Build unique hull cards and support slots from an ordered roster."""
    config = match_config(config)
    support = duel_opponents.DEFAULT_SUPPORT
    if exercise_difficulty is not None:
        if exercise_difficulty not in duel_opponents.DIFFICULTIES:
            raise ValueError('未知的演习对手强度')
        exercise = duel_opponents.EXERCISE_FLEETS[exercise_difficulty]
        ships = duel_opponents.exercise_ships(exercise_difficulty, config, CATALOG)
        lineup = tuple(key for key, grade in ships)
        loadout = {key: dict(name=CATALOG[key].name, rarity=grade) for key, grade in ships}
        achievements, support = exercise.honors, exercise.support
    if loadout is None:
        loadout = {}
    if not isinstance(loadout, dict) or any(k not in SHIP_KEYS for k in loadout):
        raise ValueError('无效的演习舰船模板')
    honors = DEFAULT_ACHIEVEMENTS if achievements is None else achievements
    hulls = TRAINING_SHIPS if lineup is None else lineup
    validate_match_roster(hulls, config, honors)
    fleet = [_ship_override(k, loadout[k]) if k in loadout else CATALOG[k] for k in hulls[:config.ship_count]]
    fleet = [replace(spec, hp=config.scale_hp(spec.hp)) for spec in fleet]
    honors = tuple(honors[:config.honor_count])
    supplements = ('repair', 'salvo') * 2
    return fleet + [CATALOG[k] for k in (*support, *honors, *supplements[:config.honor_count-len(honors)])]


def _pick(zone, uid):
    return next(c for c in zone if c.uid == uid)


class DuelGame:
    def __init__(self, seed=None, loadouts=None, first=0, achievements=None, lineups=None, battle_mode='classic',
                 config=BASE_MATCH, *, account_powers=None, sector_battle=False, solo_difficulty=None):
        if type(first) is not int or first not in (0, 1):
            raise ValueError('先手席位无效')
        if loadouts is None:
            loadouts = (None, None)
        if achievements is None:
            achievements = (None, None)
        if lineups is None:
            lineups = (None, None)
        if any(not isinstance(v, (list, tuple)) or len(v) != 2 for v in (loadouts, achievements, lineups)):
            raise ValueError('需要两名玩家的编成')
        if account_powers is None:
            account_powers = (None, None)
        if not isinstance(account_powers, (list, tuple)) or len(account_powers) != 2:
            raise ValueError('需要两名玩家各自的账号战力')
        self._rng = random.Random(seed)
        self.battle_mode = battle_mode
        self.sector_battle = bool(sector_battle and battle_mode == 'conquest')
        self._command_curves = tuple(command_curve(power, battle_mode) for power in account_powers)
        self.config = match_config(config)
        self.solo_difficulty = solo_difficulty
        self._round_decks = tuple(
            tuple(starter_deck(loadouts[seat], achievements[seat], lineups[seat], config=self.config,
                               exercise_difficulty=solo_difficulty if seat == 1 else None))
            for seat in (0, 1))
        self.series_round = 1
        self.series_wins = [0, 0]
        self.series_draws = 0
        self._round_ready = set()
        self.revision = 0
        self.history = []
        self._begin_round(first)

    def _begin_round(self, first):
        self._round_ready.clear()
        self.conquest = None
        if self.battle_mode == 'conquest':
            from .duel_conquest import ConquestGame
            self.conquest = ConquestGame(self._rng, score_target=self.config.score_target,
                                         hull_limit=self.config.ship_count, sector_battle=self.sector_battle)
        ids = set()
        self._players = []
        for specs in self._round_decks:
            cards = []
            for spec in specs:
                uid = f'{self._rng.getrandbits(80):020x}'
                while uid in ids:
                    uid = f'{self._rng.getrandbits(80):020x}'
                ids.add(uid)
                cards.append(_Card(uid, spec, spec.hp))
            self._rng.shuffle(cards)
            flagship_hp = self.config.scale_hp(MAX_HP)
            player = _Player(cards, hp=flagship_hp, max_hp=flagship_hp)
            for _ in range(2):
                player.receive_draw(next(card for card in reversed(player.deck) if card.spec.kind == 'ship'))
            for _ in range(2):
                player.receive_draw(next(card for card in reversed(player.deck) if player.drawable(card)))
            self._players.append(player)
        self._first = first
        self.actor = self.active = first
        self.phase = 'mulligan'
        self.winner = None
        self.victory_reason = ''
        self._pending = None
        self._peek = False
        self._torpedo_waves = []
        self._spent_arrival_salvos = set()
        self.smoke = duel_smoke.SmokeScreens()
        self._wave_serial = 0
        self._events = []
        self._event_masks = []
        self._hull_identities = {c.uid:(side,c) for side,p in enumerate(self._players)
                                 for c in p.hand+p.deck if c.spec.kind=='ship'}
        self._bearings = {uid:f'bearing-{self._rng.getrandbits(80):020x}' for uid in self._hull_identities} if self.sector_battle else {}

    @property
    def series_finished(self):
        return self.phase == 'finished' and (
            self.config.best_of == 1 or max(self.series_wins) >= self.config.best_of // 2 + 1)

    def _event(self, kind, seat, text, **data):
        event = dict(id=len(self._events)+1, revision=self.revision, type=kind, seat=seat, text=text, **data)
        self._events.append(event)
        projections = {}
        if kind == 'dispatch_cost':
            # A paid return order must not identify a spotted ship's destination.
            projections.update({1-seat: None, None: None})
        hidden_target = set()
        for key in ('card','target','swap_card'):
            uid = data.get(key)
            identity = self._hull_identities.get(uid)
            if not identity:
                continue
            side, card = identity
            if (self.conquest and card not in self._players[side].board) or not self._card_spotted(side, card):
                for viewer in (1-side, None):
                    projections[viewer] = None
                    if key == 'target':
                        hidden_target.add(viewer)
        if self.conquest and kind == 'sink' and None not in projections:
            self.conquest.confirm_sinking(seat, data['card'])
        # The victim still sees the damage from an unidentified attacker, without its model,
        # weapon, real UID, ammo, gunnery characteristics, or speculative course.
        if kind == 'hit':
            if seat in hidden_target and data.get('impact') == 'torpedo' and 'wave_id' in data:
                actual = data['actual_damage']
                projections[seat] = dict(id=event['id'], revision=event['revision'], type='torpedo_contact',
                                         seat=seat, amount=actual, text=f'鱼雷命中未发现的敌舰 · 实际伤害 {actual}')
            for viewer in projections.keys() - hidden_target:
                projections[viewer] = {k:event[k] for k in
                    ('id','revision','type','seat','text','target','target_seat','amount')}
                if event.get('missed'):
                    projections[viewer].update(missed=True,evaded=event.get('evaded',False))
        self._event_masks.append(projections)

    def _draw(self, seat, *, prefer_ship=False):
        p = self._players[seat]
        card = None
        if prefer_ship:
            card = next((card for card in reversed(p.deck) if card.spec.kind == 'ship' and p.drawable(card)), None)
        if card is None:
            card = next((card for card in reversed(p.deck) if p.drawable(card)), None)
        if card is not None:
            p.receive_draw(card)
        elif not p.deck and self.conquest is None:
            p.fatigue += 1
            self._hit(seat, seat, None, p.fatigue, source='fatigue')
        return card is not None

    def _draw_reinforcement(self, seat):
        p = self._players[seat]
        flotilla = len(p.board) + sum(card.spec.kind == 'ship' for card in p.hand)
        self._draw(seat, prefer_ship=self.conquest is not None and flotilla < 2)

    def _flagship_exposed(self, seat):
        if self._players[seat].flagship_lost:
            return False
        if self.conquest is None:
            return True
        return bool(self.conquest.losses[seat] or self.conquest.captured[1-seat])

    def _start_turn(self, seat):
        self.phase = 'main'
        self.actor = self.active = seat
        self._peek = False
        p = self._players[seat]
        p.turns += 1
        p.withdraw_open, p.withdrew = True, False
        p.repositioned = False
        p.deployed_ship_ids.clear()
        curve = self._command_curves[seat]
        command = curve[min(p.turns, len(curve)) - 1]
        p.command_penalty = DISRUPTION_COMMAND if p.command_disruption_turns else 0
        if p.command_penalty:
            p.command_disruption_turns -= 1
            self._event('status', seat, f'备用指挥部接替，本回合补给减少 {p.command_penalty} 指挥',
                        key='command_disruption')
        p.energy = p.max_energy = command - p.command_penalty
        p.reserve = 0
        for c in (*p.board, *(card for card in p.hand if card.off_board)):
            c.equipment.refresh()
            c.guard = c.attacked = False
            c.ready = not (c.off_board or c.equipment.reloading or c.equipment.slow_reload)
        self._event('turn', seat, f'第 {p.turns} 回合 · 补给 {p.energy} 指挥')
        for card in p.board:
            equipment.auto_instruction(self, seat, card)
        if seat != self._first or p.turns > 1:
            if p.supply_delayed:
                self._event('status', seat, '补给受阻，本轮例行抽牌推迟至回合结束', key='supply_delayed')
            else:
                self._draw_reinforcement(seat)

    def _finish_check(self):
        if self.phase == 'finished':
            return
        if self.conquest is not None:
            outcome = self.conquest.outcome()
        else:
            lost = [i for i, p in enumerate(self._players) if p.hp <= 0]
            if not lost:
                return
            outcome = ('draw', '双方旗舰同时沉没') if len(lost) == 2 else (1 - lost[0], '旗舰耐久归零')
        if outcome is not None:
            self.winner, self.victory_reason = outcome
            if self.winner == 'draw':
                self.series_draws += 1
            else:
                self.series_wins[self.winner] += 1
            self.phase, self.actor, self._pending = 'finished', None, None
            self._event('finish', self.winner if self.winner != 'draw' else None, self.victory_reason)

    def _hit(self, source_seat, target_seat, card, amount, *, source, impact=None, **details):
        if (card is not None and self.sector_battle and self.conquest.in_reserve(target_seat, card)
                and source_seat != target_seat and impact not in ('fire', 'flooding')):
            return
        if card is None:
            player = self._players[target_seat]
            if player.flagship_lost:
                return
            player.hp = max(0, player.hp - amount)
        else:
            kind = recovery.damage_kind(impact, armor_outcome=details.get('armor_outcome'),
                                        shell_effect=details.get('shell_effect'))
            light = impact == 'cannon' and (details.get('armor_outcome') == 'overpen'
                                             or details.get('shell_effect') in ('ap_overpen', 'sap_overpen'))
            actual = recovery.damage_ship(card, amount, kind, light=light)
            details.update(damage_bucket=kind, actual_damage=actual)
        self._event('hit', source_seat, f'{card.spec.name if card else "旗舰"} 承受 {amount} 点伤害',
                    card=source, target=card.uid if card else FLAGSHIP, target_seat=target_seat, amount=amount,
                    impact=impact, **details)
        if card is None and self.conquest is not None and player.hp == 0:
            player.flagship_lost = True
            player.command_disruption_turns = DISRUPTION_TURNS
            self._event('status', target_seat, '旗舰失联。后两个己方回合各少补 2 指挥。', key='flagship_lost')
        if card is None or source_seat == target_seat:
            return
        if card.hp and not details.get('missed') and impact in ('torpedo', 'air', 'secondary', 'asw'):
            equipment.gain_instruction(self, target_seat, card, 'other_exposure')
        if impact == 'torpedo' and 'wave_id' in details:
            if card.hp > 0 and actual >= 2 and not card.flood_turns:
                card.flood_turns = 1
                self._event('status', source_seat, f'{card.spec.name} 水线破损进水', target=card.uid, key='flooding')
            owner = self._players[source_seat]
            shooter = next((c for c in (*owner.board, *(ship for ship in owner.hand if ship.off_board))
                            if c.uid == source and c.hp), None)
            if shooter is not None:
                equipment.gain_instruction(self, source_seat, shooter, 'torpedo')

    def _sweep(self):
        for i, p in enumerate(self._players):
            lost = [(p.board, card) for card in p.board if card.hp <= 0]
            lost += [(p.hand, card) for card in p.hand if card.off_board and card.hp <= 0]
            for zone, card in lost:
                self._event('sink', i, f'{card.spec.name} 被击沉', card=card.uid)
                zone.remove(card)
                self.smoke.leave_board(card)
                p.last_sink_turn = p.turns
                p.discard_count += 1
                if self.conquest is not None:
                    self.conquest.ship_sunk(i, card)

    def _targets(self, c, p, enemy):
        key = c.spec.rules_key
        if key in merit_cards.EFFECTS:
            rule = merit_cards.EFFECTS[key]
            if self.sector_battle and rule.effect in ('ram','ram_survive'):
                p = replace(p, board=[ship for ship in p.board if not self.conquest.in_reserve(self.active, ship)])
            return merit_cards.targets(rule, c, p, enemy)
        if key == 'cape':
            if self.sector_battle:
                return [None]
            return [None, *(u.uid for u in enemy.board if not u.equipment.hidden)]
        if key == 'pursuit':
            return [] if any(u.guard for u in enemy.board) else [FLAGSHIP]
        if key == 'repair':
            return [u.uid for u in p.board if u.hp < u.spec.hp]
        if key == 'relay_crew':
            return [u.uid for u in p.board if u.equipment.reloading > 0]
        if key == 'watch_bill':
            return [None] if any(c.spec.kind in ('order', 'reaction') for c in p.deck) else []
        if key == 'meridian':
            return [None, *(u.uid for u in p.board if u.hp < u.spec.hp)]
        if key == 'salvo':
            return [u.uid for u in enemy.board if not u.equipment.hidden]
        if key == 'mines':
            return [u.uid for u in enemy.board if not u.mined and not u.equipment.hidden]
        if key == 'hero':
            return [u.uid for u in p.board if u.spec.ship_class == 'DD' and equipment.can_attack(u)
                    and not u.attacked and not u.boosted]
        if key == 'watch' and not enemy.trap:
            return []
        return [None]

    def _responses(self, seat):
        p = self._players[seat]
        if not p.trap or not p.reserve or self._pending is None:
            return []
        target, key = self._pending['target'], p.trap.spec.key
        if key == 'bulwark' and target != FLAGSHIP:
            return [dict(type='react', target=c.uid) for c in p.board if c.uid != target and equipment.can_guard(c)
                    and not (self.sector_battle and self.conquest.in_reserve(seat, c))]
        if key == 'crossfire' and target != FLAGSHIP:
            attacker = _pick(self._players[self.active].board, self._pending['attacker'])
            defender = _pick(p.board, target)
            plan = self._cannon_plan(self.active, attacker, defender, self._pending['shell'], key)
            return [dict(type='react')] if plan['can_counter'] and plan['canceled_shot'] != 'defender' else []
        if (key == 'flare' and target == FLAGSHIP) or (key in ('smoke', 'lifeboat') and target != FLAGSHIP):
            return [dict(type='react')]
        return []

    def legal_actions(self, seat):
        if type(seat) is not int or seat not in (0, 1):
            return []
        if self.phase == 'finished' and not self.series_finished and seat not in self._round_ready:
            return [dict(type='series_ready', round=self.series_round)]
        if seat != self.actor or self.phase == 'finished':
            return []
        return self._actions_for(seat, self._players[seat])

    def _actions_for(self, seat, p):
        enemy = self._players[1-seat]
        if self.sector_battle:
            # Eligibility and ability-specific target lists must not identify a hull docked in reserve.
            enemy = replace(enemy, board=[ship for ship in enemy.board if not self.conquest.in_reserve(1-seat, ship)])
        if self.phase == 'mulligan':
            ids = sorted(c.uid for c in p.hand)
            return [dict(type='mulligan', cards=list(group)) for n in range(len(ids)+1)
                    for group in combinations(ids, n)]
        if self.phase == 'reaction':
            return [dict(type='pass'), *self._responses(seat)]
        result = [dict(type='end')]
        stations = [c for c in p.board if not (p.withdraw_open and duel_timed.armed(c.equipment, 'timed_boost'))]
        if self.sector_battle:
            for zone in self.conquest.sectors.zones:
                slots = torpedoes.occupied_lanes(p.board, zone)
                moving = {i for i,ship in enumerate(slots) if ship and (route := self.conquest.passages[seat].get(ship.uid))
                          and not route.arrived}
                result.extend(a for a in torpedoes.moves(p,zone) if a['lane'] not in moving
                              and not any(slots[i].uid == a['card'] for i in moving))
        else:
            result.extend(torpedoes.moves(p))
        if self.sector_battle:
            home = [c for c in stations if not self.conquest.in_reserve(seat, c) and
                    not ((route := self.conquest.passages[seat].get(c.uid)) and not route.arrived)]
        else:
            home = [c for c in stations if not self.conquest or c.uid not in self.conquest.passages[seat]]
        if not p.flagship_lost:
            result.extend(dict(type='end', guard=c.uid) for c in home if equipment.can_guard(c))
        result.extend(dict(type='end', prepare=c.uid) for c in home
                      if equipment.can_guard(c) and tactics.can_prepare(c))
        if self.conquest is not None and not p.withdrew:
            result.extend(dict(type='end', contest=c.uid, point=name) for c in p.board
                          for name in self.conquest.destinations(seat, c)
                          if self.conquest.dispatch_cost(c, name) <= p.energy)
        if p.withdraw_open and not self.sector_battle:
            result.extend(dict(type='withdraw', card=c.uid) for c in p.board
                          if duel_timed.withdraw_cost(c) <= p.energy)
        for card in p.hand:
            if card.spec.key in REACTIONS:
                result.append(dict(type='set', card=card.uid))
            elif self._play_cost(card) <= p.energy and (card.spec.kind != 'ship' or (
                    len(p.board) < (self.config.ship_count if self.sector_battle else BOARD_LIMIT)
                    and (not self.sector_battle or None in torpedoes.occupied_lanes(p.board,'home'))
                    and card.spec.ship_id not in p.deployed_ship_ids)):
                for target in self._targets(card, p, enemy):
                    action = dict(type='play', card=card.uid)
                    if target is not None:
                        action['target'] = target
                    result.append(action)
        targets = [u.uid for u in enemy.board if not u.equipment.hidden]
        if not any(c.guard for c in enemy.board):
            targets.append(FLAGSHIP)
        hidden_targets = self.conquest.unseen(seat, self._players) if self.conquest else {
            ship.uid for ship in enemy.board if ship.equipment.physical_smoke and ship.equipment.hidden}
        for card in p.board:
            result.extend(equipment.ability_actions(card, p, enemy, hidden_targets,chart=self.conquest,seat=seat))
            if self.sector_battle and 'torpedo' in card.equipment.charges and not card.equipment.cooldowns['torpedo'] and (
                    'torpedo' not in card.equipment.opening_wait and card.equipment.definition('torpedo').cost <= p.energy):
                result.extend(torpedoes.sector_shots(self,seat,card))
            if equipment.can_attack(card):
                mode = weapon_modes.active(card)
                reach = max_lane_gap(weapon_modes.gun_range(card, preparation=p.withdraw_open))
                source_lane = torpedoes.lane_of(card, p.board)
                nearby = ({s.uid for s in enemy.board} if self.sector_battle else
                          {s.uid for i,s in enumerate(torpedoes.occupied_lanes(enemy.board)) if s and abs(source_lane-i) <= reach})
                aimed = [target for target in targets if (target == FLAGSHIP or target in nearby) and (
                    not self.conquest or self.conquest.gun_reaches(seat, card, target, preparation=p.withdraw_open))]
                ammo, _ = shells.profile(card.spec.ship_id, alternate=mode is not None)
                if ammo:
                    result.extend(dict(type='attack', card=card.uid, target=t, shell=round_type)
                                  for t in aimed for round_type in ammo)
                else:
                    result.extend(dict(type='attack', card=card.uid, target=t) for t in aimed)
        # Cover all targeting routes, including aircraft and signature/achievement flanks.
        if not self._flagship_exposed(1-seat):
            hidden_targets.add(FLAGSHIP)
        # A hydrophone bearing permits a sonar ping without revealing exact chart coordinates.
        bearings = {ship.uid for ship in enemy.board if ship.equipment.contact
                    and not (self.sector_battle and self.conquest.in_reserve(1-seat, ship))}
        contacts = {c.uid:self._bearing(1-seat,c) for c in enemy.board if c.uid in bearings and c.uid in hidden_targets}
        visible = []
        for action in result:
            target = action.get('target')
            if target not in hidden_targets:
                visible.append(action)
            elif action.get('ability') == 'sonar_ping' and target in contacts:
                visible.append(dict(action,target=contacts[target]))
        return duel_squadrons.sector_orders(self, seat, p, visible)

    def _bearing(self, side, card):
        if self.sector_battle:
            return self._bearings[card.uid]
        return f'bearing-{side}-{torpedoes.lane_of(card,self._players[side].board)}'

    def _command_shortfalls(self, seat, legal):
        """Only disclose an otherwise legal, unaffordable action to the player taking the turn."""
        if self.phase != 'main' or seat != self.actor or seat is None:
            return {}
        player = self._players[seat]
        costs = {(c.uid, 'play'): self._play_cost(c) for c in player.hand if c.spec.key not in REACTIONS}
        for c in player.board:
            if not self.sector_battle:
                costs[c.uid, 'withdraw'] = duel_timed.withdraw_cost(c)
            costs[c.uid, 'reposition'] = torpedoes.MOVE_COST
            for key in c.equipment.charges:
                costs[c.uid, key] = c.equipment.definition(key).cost
        pending = {key: cost for key, cost in costs.items() if cost > player.energy}
        if not pending:
            return {}
        def choice(action):
            return action.get('card'), action.get('ability', action['type'])
        for action in legal:
            pending.pop(choice(action), None)
        if not pending:
            return {}
        funded = replace(player, energy=max(pending.values()))
        result = {}
        for action in self._actions_for(seat, funded):
            uid, operation = choice(action)
            cost = pending.pop((uid, operation), None)
            if cost is not None:
                result.setdefault(uid, {})[operation] = cost
        return result

    def apply(self, seat, action):
        if type(seat) is not int or seat not in (0, 1) or not isinstance(action, dict):
            raise ValueError('无效的席位或命令')
        if action.get('type') == 'mulligan':
            cards = action.get('cards')
            if not isinstance(cards, list) or len(cards) > 4 or not all(isinstance(uid, str) for uid in cards):
                raise ValueError('换牌选择无效')
            action = dict(action, cards=sorted(cards))
        if action.get('type') == 'ability' and action.get('ability') == 'torpedo':
            lanes = action.get('lanes')
            if not isinstance(lanes, list) or not lanes or any(type(lane) is not int for lane in lanes):
                raise ValueError('鱼雷预判舰位无效')
        if action.get('type') == 'reposition' and type(action.get('lane')) is not int:
            raise ValueError('换位舰位无效')
        if action.get('type') == 'series_ready' and type(action.get('round')) is not int:
            raise ValueError('系列赛局号无效')
        if action.get('type') == 'attack' and 'shell' not in action:
            attacker = next((c for c in self._players[seat].board if c.uid == action.get('card')), None)
            if attacker is not None:
                ammo, _ = shells.profile(attacker.spec.ship_id, alternate=weapon_modes.active(attacker) is not None)
                if ammo:
                    action = dict(action, shell=ammo[0])
        if action not in self.legal_actions(seat):
            raise ValueError('当前时机、卡牌或目标无效')
        if self.conquest:
            self.conquest.observe(self._players)
        self.revision += 1
        self.history.append((seat, deepcopy(action)))
        if action.get('ability') == 'sonar_ping' and action.get('target','').startswith('bearing-'):
            contact = next(c for c in self._players[1-seat].board if self._bearing(1-seat,c)==action['target'])
            action = dict(action,target=contact.uid)
        if action['type'] == 'series_ready':
            self._round_ready.add(seat)
            if len(self._round_ready) == 2:
                self.series_round += 1
                self._begin_round(1-self._first)
            return
        p = self._players[seat]
        kind = action['type']
        stays_in_preparation = kind == 'ability' and (action['ability'] in duel_timed.GEAR or action['ability'] == 'engine_boost')
        if p.withdraw_open and self.phase == 'main' and not stays_in_preparation:
            duel_timed.commit_window(self, seat, p)
            p.withdraw_open = False
        if kind == 'mulligan':
            held = [_pick(p.hand, uid) for uid in action['cards']]
            kept_hulls = sum(c.spec.kind == 'ship' for c in p.hand if c not in held)
            returned = []
            for c in held:
                if any(p.drawable(card) for card in p.deck):
                    p.hand.remove(c)
                    self._draw(seat, prefer_ship=self.conquest is not None and kept_hulls < 2)
                    kept_hulls += int(p.hand[-1].spec.kind == 'ship')
                    returned.append(c)
            p.deck.extend(returned)
            if returned:
                self._rng.shuffle(p.deck)
            self._event('mulligan', seat, f'起手已确定 · 更换 {len(returned)} 张')
            if seat == self._first:
                self.actor = 1-seat
            else:
                self._start_turn(self._first)
        elif kind == 'end':
            self._end(seat, action.get('guard'), action.get('contest'), action.get('prepare'), action.get('point'))
        elif kind == 'withdraw':
            card = _pick(p.board, action['card'])
            cost = duel_timed.withdraw_cost(card)
            p.energy -= cost
            p.withdrew = True
            p.board.remove(card)
            p.hand.append(card)
            p.deployed_ship_ids.add(card.spec.ship_id)
            card.lane, card.guard, card.ready, card.last_active_shot = None, False, False, None
            card.sector = 'home'
            if self.conquest:
                self.conquest.release(seat, card.uid)
            card.equipment.sensor_ticks.clear()
            self.smoke.leave_board(card)
            card.equipment.hydro_sources.clear()
            card.equipment.radar_area = card.equipment.sonar_area = False
            card.off_board = True
            card.equipment.initiative_prepared = False
            fee = f'消耗 {cost} 指挥' if cost else '免费撤舰'
            self._event('withdraw', seat, f'{card.spec.name} 撤回手牌，{fee}，本回合放弃争点',
                        card=card.uid, cost=cost)
        elif kind in ('play', 'set'):
            self._play(seat, _pick(p.hand, action['card']), action.get('target'), kind == 'set')
        elif kind == 'ability':
            card = _pick(p.board, action['card'])
            if action['ability'] == 'torpedo':
                torpedoes.launch(self, seat, card, action['lanes'], action.get('sector'))
                equipment.auto_instruction(self, seat, card)
            elif self.conquest and getattr(self.conquest, 'sectors', None) and action['ability'] in duel_squadrons.launch_keys(card):
                equipment.activate(self, seat, card, action['ability'], action.get('target'), sector=action.get('sector'),
                                   airborne='sector' not in action)
            else:
                equipment.activate(self, seat, card, action['ability'], action.get('target'))
        elif kind == 'reposition':
            torpedoes.reposition(self, seat, action['card'], action['lane'])
        elif kind == 'attack':
            attacker = _pick(p.board, action['card'])
            attacker.attacked, attacker.ready = True, False
            ambush = bool(self.conquest and not self.conquest.spotted(seat, attacker, self._players))
            round_type = action.get('shell')
            defender = next((c for c in self._players[1-seat].board if c.uid == action['target']), None)
            self._pending = dict(attacker=attacker.uid, target=action['target'], shell=round_type,
                                 opened_from_concealment=ambush,
                                 initiative=self._cannon_plan(seat, attacker, defender, round_type)['initiative'])
            label = f' · {round_type}' if round_type else ''
            self._event('attack', seat, f'{attacker.spec.name} 发起攻击{label}', card=attacker.uid,
                        target=action['target'], shell=round_type, initiative=self._pending['initiative'])
            if self._responses(1-seat):
                self.phase, self.actor = 'reaction', 1-seat
            else:
                self._resolve_combat(None, None)
        else:
            reaction = None
            if kind == 'react':
                reaction = p.trap.spec.key
                self._event('react', seat, f'发动 {p.trap.spec.name}', card=p.trap.uid, key=reaction)
                p.trap = None
                p.discard_count += 1
                p.reserve = 0
            else:
                self._event('pass', seat, '放行本次攻击')
            self._resolve_combat(reaction, action.get('target'))
        self._sync_screens_and_sensors()
        self._finish_check()
        if self.conquest:
            self.conquest.observe(self._players)

    def _play_cost(self, card):
        return 0 if self.sector_battle and card.spec.kind == 'ship' else card.command_cost

    def _play(self, seat, card, target, facedown):
        p, enemy = self._players[seat], self._players[1-seat]
        p.hand.remove(card)
        key, name = card.spec.rules_key, card.spec.name
        if facedown:
            if p.trap:
                p.discard_count += 1
            p.trap = card
            self._event('set', seat, '盖放一张反应牌')
            return
        p.energy -= self._play_cost(card)
        merit = merit_cards.EFFECTS.get(key)
        if card.spec.kind == 'ship':
            card.off_board = False
            if not self.sector_battle:
                card.deployment_discount = 0
            p.deployed_ship_ids.add(card.spec.ship_id)
            torpedoes.deploy(p, card)
            if self.sector_battle:
                self.conquest._sector_cards[seat][card.uid] = card
            self._sync_screens_and_sensors()
            self._event('deploy', seat, f'{name} 入列', card=card.uid, key=card.spec.key)
        else:
            p.discard_count += 1
            extra = {'achievement_effect': merit.effect} if merit else {}
            self._event('order', seat, f'打出 {name}', card=card.uid, key=key, target=target, **extra)
        if merit:
            merit_cards.resolve(merit, self, seat, card, target)
        elif key in ('reef', 'citadel') and not p.flagship_lost:
            before = p.hp
            p.hp = min(p.max_hp, p.hp + (1 if key == 'reef' else 2))
            self._event('heal', seat, f'{name} 为旗舰整备', card=card.uid, target=FLAGSHIP,
                        target_seat=seat, amount=p.hp-before)
        elif key in ('repair', 'meridian') and target is not None:
            ship = _pick(p.board, target)
            amount = recovery.repair_ship(ship, cap=3 if key == 'repair' else 2)
            self._event('heal', seat, f'{ship.spec.name} 回复 {amount} 耐久', card=card.uid,
                        target=target, target_seat=seat, amount=amount)
        elif key in ('cape', 'salvo') and target is not None:
            self._hit(seat, 1-seat, _pick(enemy.board, target), 2 if key == 'cape' else 3,
                      source=card.uid, impact='cannon')
        elif key == 'pursuit':
            self._hit(seat, 1-seat, None, 2, source=card.uid, impact='cannon')
        elif key == 'watch_bill':
            supply = next(c for c in reversed(p.deck) if c.spec.kind in ('order', 'reaction'))
            p.receive_draw(supply)
        elif key == 'relay_crew':
            ship = _pick(p.board, target)
            ship.equipment.reloading -= 1
            if not ship.equipment.reloading and not ship.attacked and ship.spec.ship_id not in p.deployed_ship_ids:
                ship.ready = True
        elif key == 'mines':
            marked = _pick(enemy.board, target)
            marked.guard = False
            marked.mined = True
        elif key == 'hero':
            ship = _pick(p.board, target)
            ship.boosted = True
            ship.equipment.free_reposition = not p.repositioned
            if 'torpedo' in ship.equipment.cooldowns:
                ship.equipment.cooldowns['torpedo'] = 0
        elif key in ('watch', 'squall'):
            self._peek = True
        elif key == 'shoal':
            self._draw(seat)
        self._sweep()

    @staticmethod
    def _record_salvo(ship):
        ship.gun_bloom_km = weapon_modes.gun_range(ship) or 5.
        if shells.reveals_firing_ship_in_smoke(ship):
            ship.equipment.gun_smoke_bloom = True

    def _resolve_combat(self, reaction, redirect):
        seat = self.active
        attacker = _pick(self._players[seat].board, self._pending['attacker'])
        defender = self._players[1-seat]
        uid = self._pending['target']
        target = None if uid == FLAGSHIP else _pick(defender.board, uid)
        round_type = self._pending['shell']
        plan = self._cannon_plan(seat, attacker, target, round_type, reaction, resolve=True)
        order, canceled = plan['initiative'], plan['canceled_shot']
        if target is not None:
            attacker.equipment.initiative_prepared = target.equipment.initiative_prepared = False
            if order != 'simultaneous':
                first, second = (attacker, target) if order == 'attacker' else (target, attacker)
                self._event('initiative', seat if order == 'attacker' else 1-seat, f'{first.spec.name} 先制开火',
                            card=first.uid, target=second.uid, order=order, canceled_shot=canceled)

        def counter():
            self._record_salvo(target)
            equipment.apply_cannon_defenses(self, seat, attacker, plan['counter_defenses'])
            data = dict(plan['counter_forecast'], **plan['counter_roll'], retaliation=True)
            self._automatic_hit(1-seat, target, attacker, plan['retaliation'], data)

        if order == 'defender':
            counter()
        if canceled != 'attacker':
            self._record_salvo(attacker)
            if target is not None and not self.sector_battle:
                target.equipment.evading = False
            if plan['piercing']:
                self._event('trait', seat, f'{attacker.spec.name} 击穿目标装甲', card=attacker.uid,
                            target=target.uid, key='piercing')
            equipment.apply_cannon_defenses(self, 1-seat, target, plan['direct_defenses'])
            if plan['transfer']:
                cover = _pick(defender.board, redirect)
                self._hit(seat, 1-seat, cover, plan['transfer'], source=attacker.uid, impact='cannon')
            self._hit(seat, 1-seat, target, plan['damage'], source=attacker.uid, impact='cannon',
                      shell=round_type, shell_effect=plan['effect'], shell_modifier=plan['modifier'],
                      aim_penalty=plan['aim_penalty'], sustained_bonus=plan['sustained_bonus'],
                      **dict(plan['forecast'], **plan['roll']),
                      spotter_bonus=plan['spotter_bonus'], artillery_support=plan['artillery_support'],
                      instruction_bonus=plan['instruction_bonus'],
                      range_band=plan['range_band'], accuracy=plan['accuracy'], **plan['armor'])
            attacker.equipment.precision_spotter = False
            instruction = attacker.equipment.active_instruction
            used_instruction = (instruction == 'gunnery' or
                                instruction in ('ap_accuracy', 'ap_damage') and round_type == 'AP' and target is not None)
            if plan['can_ignite']:
                target.burn_turns = 1
                self._event('status', seat, f'{target.spec.name} 因 HE 命中起火', card=attacker.uid,
                            target=target.uid, key='achievement_fire')
            if attacker.last_active_shot is None or attacker.last_active_shot[0] != plan['shot'][0]:
                attacker.last_active_shot = plan['shot']
            weapon_modes.begin_reload(attacker)
            weapon_modes.after_fire(attacker, round_type, self._players[seat].turns)
            if attacker.equipment.burst:
                attacker.equipment.burst = False
            duel_timed.after_attack(attacker)
            if target is not None:
                equipment.gain_instruction(self, seat, attacker, 'main')
                if plan['damage']:
                    ribbon = 'citadel' if plan['effect'] in ('ap_citadel', 'he_citadel', 'sap_citadel') else 'penetration'
                    equipment.gain_instruction(self, seat, attacker, ribbon)
                if target.hp:
                    equipment.gain_instruction(self, 1-seat, target, 'exposure')
            equipment.auto_instruction(self, seat, attacker)
            if used_instruction:
                attacker.equipment.instruction_active = False
        if plan['can_counter'] and order != 'defender' and canceled != 'defender':
            counter()
        if attacker.mined and canceled != 'attacker':
            attacker.mined = False
            self._hit(1-seat, seat, attacker, 2, source='mines', impact='torpedo')
        if reaction == 'lifeboat':
            for _ in range(2 if target.hp == 0 else 1):
                if not defender.deck or not self._draw(1-seat):
                    break
        self._sweep()
        self._pending, self.phase, self.actor = None, 'main', seat

    def _automatic_salvo(self, shooter, target, aspect, distance, power, resolve):
        rounds, caliber = shells.profile(shooter.spec.ship_id, alternate=weapon_modes.active(shooter) is not None)
        if not rounds:
            return power, {}
        shell = 'HE' if target.spec.ship_class == 'DD' and caliber and caliber >= 380 and 'HE' in rounds else rounds[0]
        factor = 2 if shell == 'AP' and shooter.equipment.active_instruction == 'ap_secondary' else 1
        impact = shells.salvo(shooter, target, shell, gap=aspect, distance_km=distance, power=power, penetration_factor=factor)
        if resolve:
            impact = impact.resolve(shell, self._rng)
        return impact.points, dict(impact.evidence(), shell=shell, shell_effect=impact.effect,
                                   incendiary=shells.incendiary(shell, impact))

    def _automatic_hit(self, side, shooter, target, damage, details):
        self._hit(side, 1-side, target, damage, source=shooter.uid, impact='cannon', **details)
        if (details.get('incendiary') and not details.get('missed') and target.hp and not target.burn_turns
                and (damage or details.get('armor_outcome') == 'shatter')):
            target.burn_turns = 1
            self._event('status', side, f'{target.spec.name} 因 HE 命中起火', card=shooter.uid,
                        target=target.uid, key='achievement_fire')
        weapon_modes.after_fire(shooter, details.get('shell'), self._players[side].turns)
        weapon_modes.begin_reload(shooter)

    def _objective_shot(self, side, shooter, target, *, target_firing=False, resolve=False):
        if shooter.attacked or shooter.equipment.reloading or shooter.equipment.slow_reload or not shooter.attack:
            return None
        forecast = {}
        if self.sector_battle:
            if not self.conquest.gun_reaches(side,shooter,target.uid) or not self.conquest.spotted(
                    1-side, target, self._players, firing=target_firing):
                return None
            distance = self.conquest.separation_km(side,shooter.uid,1-side,target.uid)
            forecast = duel_sectors.gun_forecast(shooter,target,distance,locked=target.equipment.radar_locked)
            forecast['chart_distance_km'] = round(distance,1)
        power = min(3,(shooter.salvo_power + 2) // 3)
        if self.sector_battle:
            power, armor = self._automatic_salvo(shooter, target, abs(shooter.lane-target.lane), distance, power, resolve)
            forecast.update(armor)
        defenses = equipment.cannon_result(target,power,defending=True)
        return defenses, forecast

    def _objective_exchange(self, front, *, resolve=False):
        shots = [self._objective_shot(side, ship, front[1-side], resolve=resolve) for side, ship in enumerate(front)]
        for side, shot in enumerate(shots):
            if not shot and shots[1-side]:
                shots[side] = self._objective_shot(side, front[side], front[1-side], target_firing=True, resolve=resolve)
        return shots

    def _objective_previews(self, seat):
        if not self.sector_battle or seat is None:
            return {}
        result = {}
        for site in self.conquest.points:
            forces = self.conquest._forces(site, self._players, include_concealed=True)
            forces[1-seat] = [c for c in forces[1-seat] if self.conquest.spotted(1-seat,c,self._players)]
            if not all(forces):
                continue
            front = [max(fleet, key=lambda c:(self.conquest._weight(site,side,c),c.hp))
                     for side,fleet in enumerate(forces)]
            shots = []
            for side, shot in enumerate(self._objective_exchange(front)):
                shooter = front[side]
                target = front[1-side]
                if shot:
                    defenses, forecast = shot
                    shots.append(dict(forecast, seat=side, card=shooter.uid, target=target.uid, damage=defenses[0],
                                      expected_damage=round(min(target.hp,defenses[0])*forecast['hit_chance']*(1.-forecast.get('ricochet_chance',0.)),2)))
            if shots:
                result[site['name']] = shots
        return result

    def _objective_contact(self, point, blue, red):
        self._event('conquest', self.active, f"{point} 点接敌 · {blue.spec.name} 与 {red.spec.name}",
                    card=blue.uid, target=red.uid)
        # Snapshot both salvos before applying damage, so a simultaneous sinking still returns fire.
        shots = []
        front = (blue, red)
        for side, shot in enumerate(self._objective_exchange(front, resolve=True)):
            if not shot:
                continue
            shooter, target = front[side], front[1-side]
            defenses,forecast = shot
            if self.sector_battle:
                forecast.update(duel_sectors.resolve_accuracy(forecast,self._rng.random()))
                if forecast['missed']:
                    defenses = (0,False,False)
            shots.append((side,shooter,target,defenses,forecast))
        for side, shooter, target, defenses, forecast in shots:
            self._record_salvo(shooter)
            equipment.apply_cannon_defenses(self, side, target, defenses)
            self._automatic_hit(side, shooter, target, defenses[0], dict(forecast, point=point))
        self._sweep()

    def _end(self, seat, guard, contest, prepare, point=None):
        if self.conquest:
            self.conquest.air_patrols[:] = [patrol for patrol in self.conquest.air_patrols if patrol.side != seat]
        p = self._players[seat]
        if contest and self.sector_battle:
            ship = _pick(p.board, contest)
            cost = self.conquest.dispatch_cost(ship, point)
            p.energy -= cost
            if ship.sector == 'home':
                ship.deployment_discount = 0
            if cost:
                self._event('dispatch_cost', seat, f'{ship.spec.name} 调遣消耗 {cost} 指挥',
                            card=contest, cost=cost)
        p.reserve, p.energy = min(1, p.energy), 0
        for card in self._players[1-seat].board:
            card.equipment.radar_locked = False
        if guard is not None:
            ship = _pick(p.board, guard)
            ship.guard = True
            self._event('guard', seat, f'{ship.spec.name} 掩护旗舰', card=guard)
        for card in (*p.board, *(card for card in p.hand if card.off_board)):
            duel_timed.finish_window(self, seat, card)
            equipment.end_instruction(self, seat, card)
            card.equipment.initiative_prepared = card.uid == prepare
            card.equipment.free_reposition = False
            if card.uid == prepare:
                self._event('status', seat, f'{card.spec.name} 进入静默戒备', card=card.uid,
                            target=card.uid, key='initiative_prepared')
            card.mined = False
            card.equipment.signature_attack = 0
            card.merit_bonus = 0
            card.suppressed = False
            if card.burn_turns:
                card.burn_turns -= 1
                self._hit(1-seat, seat, card, 1, source='achievement_fire', impact='fire')
            if card.flood_turns:
                card.flood_turns -= 1
                if card.hp > 0:
                    self._hit(1-seat, seat, card, 1, source='flooding', impact='flooding')
            if card.boosted:
                card.boosted = False
                self._hit(seat, seat, card, 1, source='hero')
        self._sweep()
        if p.supply_delayed:
            p.supply_delayed = False
            self._event('status', seat, '补给抵达，结算本轮延迟的抽牌', key='supply_restored')
            self._draw_reinforcement(seat)
        if not self.sector_battle:
            torpedoes.arrive(self, seat)
        for side in self._players:
            for ship in (*side.deck, *side.hand, *side.board):
                if ship.equipment.opening_wait:
                    ship.equipment.advance_opening()
            for ship in (*side.board, *(c for c in side.hand if c.off_board)):
                ship.gun_bloom_km = 0.
                gear = ship.equipment
                for key in gear.sensor_ticks:
                    gear.sensor_ticks[key] = max(0, gear.sensor_ticks[key] - 1)
                gear.reloading = max(0, gear.reloading - 1)
                if gear.torpedo_battery:
                    gear.torpedo_battery.advance_loading(TURN_TIME_SECONDS)
                    gear.torpedo_battery.switch_remaining_turns = max(0, gear.torpedo_battery.switch_remaining_turns - 1)
                for weapon in equipment.WEAPON_COOLDOWNS:
                    if gear.cooldowns.get(weapon, 0):
                        gear.cooldowns[weapon] -= 1
        if self.conquest is not None:
            self._finish_check()
            if self.phase == 'finished':
                self.conquest.advance_time()
                self._advance_smoke()
                return
            surviving = contest if contest and any(c.uid == contest for c in p.board) else None
            def after_movement(arrivals):
                self._advance_smoke()
                if self.sector_battle:
                    self._arrival_salvos(arrivals)
                    torpedoes.advance_sector_waves(self,seat)
            for text in self.conquest.end_turn(seat, surviving, point, self._players, self._first, self._objective_contact,
                                              after_movement):
                self._event('conquest', seat, text)
            for ship in (*p.board, *(c for c in p.hand if c.off_board)):
                ship.contest_bonus = False
            self._finish_check()
            if self.phase == 'finished':
                return
        else:
            self._advance_smoke()
        self._start_turn(1-seat)

    def _arrival_salvos(self, arrivals):
        chart = self.conquest
        shots = []
        for seat, ship in arrivals:
            if ship.spec.rules_key != 'cape' or ship.uid in self._spent_arrival_salvos:
                continue
            route = chart.passages[seat].get(ship.uid)
            if not route or route.origin_sector != 'home' or ship.sector == 'home':
                continue
            self._spent_arrival_salvos.add(ship.uid)
            candidates = []
            for target in self._players[1-seat].board:
                if (target.hp <= 0 or target.equipment.submerged or chart.actual_sector(1-seat,target) != ship.sector
                        or not chart.spotted(1-seat,target,self._players)):
                    continue
                passage = chart.passages[1-seat].get(target.uid)
                _, lane = duel_sensors.radar_berth(chart,1-seat,target)
                candidates.append((bool(passage and not passage.arrived),lane,target.uid,target))
            if candidates:
                shots.append((seat, ship, min(candidates)[-1]))
        for seat, ship, target in shots:
            self._event('status',seat,f'{ship.spec.name} 抵达 {ship.sector} 点，向 {target.spec.name} 齐射',
                        card=ship.uid,target=target.uid,key='arrival_salvo')
            self._hit(seat,1-seat,target,2,source=ship.uid,impact='cannon')
        if shots:
            self._sweep()

    def _advance_smoke(self):
        self.smoke.advance(self)
        self._sync_screens_and_sensors()

    def _sync_screens_and_sensors(self):
        self.smoke.synchronize(self)
        equipment.sensors.synchronize(self)
        self.smoke.observe(self)
        for side, player in enumerate(self._players):
            for ship in player.board:
                if ship.guard and (ship.equipment.hidden or self.sector_battle and self.conquest.in_reserve(side, ship)):
                    ship.guard = False

    @staticmethod
    def _pierces(attacker, target, round_type):
        return (round_type in (None, 'AP') and target is not None and 'piercing' in attacker.equipment.traits
                and 'armor' in target.equipment.traits)

    def _cannon_plan(self, seat, attacker, target, round_type, reaction=None, *,resolve=False):
        p, enemy = self._players[seat], self._players[1-seat]
        if self.sector_battle:
            source_lane = duel_sensors.radar_berth(self.conquest, seat, attacker)[1]
            target_lane = duel_sensors.radar_berth(self.conquest, 1-seat, target)[1] if target is not None else None
        else:
            source_lane = torpedoes.lane_of(attacker, p.board)
            target_lane = torpedoes.lane_of(target, enemy.board) if target is not None else None
        gap = abs(source_lane-target_lane) if target is not None else None
        chart_distance = (self.conquest.separation_km(seat, attacker.uid, 1-seat, target.uid if target else FLAGSHIP)
                          if self.conquest else None)
        formation_distance = None if gap is None or self.sector_battle else (
            self.conquest.formation_distance(gap) if self.conquest and chart_distance is None else LANE_DISTANCE_KM[gap])
        firing_distance = chart_distance if chart_distance is not None else formation_distance
        aspect = gap
        if self.sector_battle and target is not None:
            gap = sum(chart_distance >= boundary for boundary in (7.5,12.5,17.5))
        shot = (p.turns, target.uid if target is not None else FLAGSHIP, source_lane, target_lane)
        if self.sector_battle:
            shot += (self.conquest.actual_sector(seat,attacker),self.conquest.actual_sector(1-seat,target) if target else 'home')
        sustained = int(target is not None and weapon_modes.makes_followup(attacker, p.turns)
                        and attacker.last_active_shot == (p.turns-1, *shot[1:]))
        eq = attacker.equipment
        penetration_factor = 2 if round_type == 'AP' and eq.active_instruction == 'ap_secondary' else 1
        impact = shells.salvo(attacker, target, round_type, gap=aspect, distance_km=firing_distance, sustained_bonus=sustained,
                              penetration_factor=penetration_factor)
        if resolve:
            impact = impact.resolve(round_type, self._rng)
        instruction = eq.active_instruction
        ap_instruction = (round_type == 'AP' and target is not None
                          and instruction in ('ap_damage', 'ap_accuracy', 'ap_secondary'))
        support = None
        if eq.precision_spotter:
            support = 'precision_spotter'
        elif instruction == 'gunnery' or instruction == 'ap_accuracy' and ap_instruction:
            support = 'combat_instruction'
        spotter_bonus = int(support == 'precision_spotter' and gap is not None and gap >= 2 and impact.points > 0)
        instruction_bonus = int(ap_instruction and impact.points > 0)
        if impact.armor_outcome == 'overpen':
            spotter_bonus = instruction_bonus = 0
        incoming = impact.points + spotter_bonus + instruction_bonus
        modifier = impact.points - attacker.salvo_power - sustained
        locked = bool(support or target and target.equipment.radar_locked)
        band, accuracy, dispersion, evasion = tactics.aim(attacker, target, gap, locked=locked)
        if self.sector_battle:
            evasion = 0  # In world-distance battles, the target's maneuver changes the hit roll itself.
        aim_penalty = min(max(dispersion, evasion), max(0, incoming-1))
        incoming -= aim_penalty
        if reaction in ('flare', 'smoke'):
            incoming = max(0, incoming - (3 if reaction == 'flare' else 2))
        if self.sector_battle:
            forecast = duel_sectors.gun_forecast(attacker,target,chart_distance,locked=locked)
        else:
            forecast = duel_sectors.guaranteed_forecast(target,hit_bonus=duel_probability_bonus(attacker.spec.rarity)[0],
                                                       locked=locked)
            if forecast['hit_chance'] == 1.:
                forecast = {}
        chance = forecast.get('hit_chance',1.)
        roll = duel_sectors.resolve_accuracy(forecast,self._rng.random()) if forecast and resolve else {}
        missed = roll.get('missed',False)
        piercing = bool(not missed and incoming and self._pierces(attacker, target, round_type))
        direct = (0,False,False) if missed else equipment.cannon_result(target, incoming, defending=True, piercing=piercing)
        ambush = bool(self.conquest and not self.conquest.spotted(seat, attacker, self._players))
        if self._pending and self._pending['attacker'] == attacker.uid:
            ambush = self._pending.get('opened_from_concealment', ambush)
        after_shot = (self.conquest.spotted(seat, attacker, self._players, firing=True) if self.conquest else
                      not attacker.equipment.hidden or shells.reveals_firing_ship_in_smoke(attacker))
        shared = bool(self.conquest and target and not self.conquest.spotted(1-seat, target, self._players, observer=attacker))
        can_counter = bool(target and target.retaliation and not target.equipment.reloading
                           and (self.sector_battle or gap <= max_lane_gap(weapon_modes.gun_range(target)))
                           and after_shot and (not self.conquest or self.conquest.gun_reaches(1-seat, target, attacker.uid)))
        crossfire_bonus = 2 if reaction == 'crossfire' else 0
        counter_power = target.retaliation + crossfire_bonus if can_counter else 0
        counter_armor = {}
        if can_counter:
            counter_power, counter_armor = self._automatic_salvo(target, attacker, aspect, firing_distance, counter_power, resolve)
        counter = equipment.cannon_result(attacker, counter_power)
        counter_forecast = {}
        if can_counter:
            if self.sector_battle:
                counter_forecast = duel_sectors.gun_forecast(target,attacker,chart_distance,locked=attacker.equipment.radar_locked)
            else:
                counter_forecast = duel_sectors.guaranteed_forecast(
                    attacker,hit_bonus=duel_probability_bonus(target.spec.rarity)[0],locked=attacker.equipment.radar_locked)
                if counter_forecast['hit_chance'] == 1.:
                    counter_forecast = {}
        counter_roll = duel_sectors.resolve_accuracy(counter_forecast,self._rng.random()) if counter_forecast and resolve else {}
        if counter_roll.get('missed'):
            counter = (0,False,False)
        counter_forecast.update(counter_armor)
        transfer = min(2, direct[0]) if reaction == 'bulwark' else 0
        damage, retaliation = direct[0] - transfer, counter[0]
        order = tactics.exchange_order(attacker, target) if can_counter else 'simultaneous'
        if target and ambush:
            order = 'attacker'
        canceled = None
        interrupt_on_hit = None
        attack_opportunity = counter_opportunity = 1.
        if can_counter and order == 'attacker' and damage >= target.hp:
            interrupt_on_hit, counter_opportunity = 'defender', 1. - chance * (1. - impact.ricochet_chance)
            if resolve or counter_opportunity == 0.:
                canceled, retaliation = 'defender', 0
        elif order == 'defender' and retaliation >= attacker.hp:
            interrupt_on_hit, attack_opportunity = 'attacker', 1. - counter_forecast.get('hit_chance',1.) * (1. - counter_forecast.get('ricochet_chance',0.))
            if resolve or attack_opportunity == 0.:
                canceled, damage, transfer = 'attacker', 0, 0
        can_ignite = not missed and canceled != 'attacker' and shells.can_ignite(target, round_type, damage, impact)
        return dict(damage=damage, retaliation=retaliation, modifier=modifier, can_ignite=can_ignite, effect=impact.effect,
                    forecast=forecast, counter_forecast=counter_forecast, roll=roll, counter_roll=counter_roll,
                    hit_chance=chance, missed=missed, interrupt_on_hit=interrupt_on_hit,
                    attack_opportunity=attack_opportunity, counter_opportunity=counter_opportunity,
                    sustained_bonus=sustained, dispersion_penalty=dispersion, evasion_penalty=evasion,
                    artillery_support=support, spotter_bonus=spotter_bonus, instruction_bonus=instruction_bonus,
                    aim_penalty=aim_penalty, initiative=order, canceled_shot=canceled, range_band=band, accuracy=accuracy,
                    shot=shot, can_counter=can_counter, opened_from_concealment=ambush, bloom_detected=after_shot,
                    shared_spot=shared, distance_km=formation_distance,
                    chart_distance_km=round(chart_distance, 1) if chart_distance is not None else None,
                    direct_defenses=direct, counter_defenses=counter, transfer=transfer,
                    piercing=piercing, armor=impact.evidence())

    def _attack_previews(self, seat, actions):
        """Forecast a passed attack using public ship, reserve, and occupied-slot state only."""
        result = {}
        if seat is None:
            return result
        own, enemy = self._players[seat], self._players[1-seat]
        attackers = {c.uid: c for c in own.board}
        targets = {c.uid: c for c in enemy.board}
        for action in actions:
            if action['type'] != 'attack':
                continue
            uid, target_id = action['card'], action['target']
            attacker, target = attackers[uid], targets.get(target_id)
            round_type = action.get('shell')
            plan = self._cannon_plan(seat, attacker, target, round_type)
            damage, retaliation = plan['damage'], plan['retaliation']
            mine = 2 if attacker.mined and plan['canceled_shot'] != 'attacker' else 0
            preview = dict(
                attacker_hp=max(0, attacker.hp - retaliation - mine),
                target_hp=max(0, (target.hp if target else enemy.hp) - damage),
                possible_response=enemy.trap is not None and enemy.reserve > 0)
            preview.update((key, plan[key]) for key in ('damage', 'retaliation', 'modifier', 'can_ignite', 'effect',
                           'sustained_bonus', 'dispersion_penalty', 'evasion_penalty', 'aim_penalty', 'initiative',
                           'canceled_shot', 'range_band', 'accuracy', 'artillery_support', 'spotter_bonus', 'instruction_bonus',
                           'distance_km', 'chart_distance_km', 'can_counter', 'opened_from_concealment',
                           'bloom_detected', 'shared_spot'))
            preview.update(plan['armor'])
            if plan['forecast'] or plan['counter_forecast'] or plan['armor']['ricochet_chance']:
                preview.update(plan['forecast'], interrupt_on_hit=plan['interrupt_on_hit'],
                               expected_damage=round(min(damage,target.hp if target else enemy.hp) *
                                                     plan['hit_chance']*(1.-plan['armor']['ricochet_chance'])*plan['attack_opportunity'],2))
                cf = plan['counter_forecast']
                counter_chance = cf.get('hit_chance',1. if plan['can_counter'] else None)
                preview.update(counter_shell=cf.get('shell'), counter_ricochet_chance=cf.get('ricochet_chance'), counter_hit_chance=counter_chance,
                               counter_base_hit_chance=cf.get('base_hit_chance',counter_chance),
                               counter_evasion_chance=cf.get('evasion_chance',0. if plan['can_counter'] else None),
                               counter_hit_bonus=cf.get('hit_bonus'),counter_evasion_bonus=cf.get('evasion_bonus'),
                               expected_retaliation=round(min(retaliation,attacker.hp)*(counter_chance or 0.)*(1.-cf.get('ricochet_chance',0.))*
                                                          plan['counter_opportunity'],2))
            target_previews = result.setdefault(uid, {})
            entry = target_previews.setdefault(target_id, dict(preview, shells={}))
            if round_type is not None:
                entry['shells'][round_type] = preview
        return result

    def _card_spotted(self, side, card):
        if self.conquest:
            return self.conquest.spotted(side, card, self._players)
        return not (card.equipment.physical_smoke and card.equipment.hidden)

    def view(self, seat):
        if seat is not None and (type(seat) is not int or seat not in (0, 1)):
            raise ValueError('席位无效')
        players = []
        masked = set()
        for idx, p in enumerate(self._players):
            trap = None
            if p.trap:
                reveal = idx == seat or (self._peek and seat == self.active and idx != seat)
                trap = p.trap.view() if reveal else {'hidden': True}
            board = []
            rows = ((card.lane,card) for card in p.board) if self.sector_battle else enumerate(torpedoes.occupied_lanes(p.board))
            for lane, card in rows:
                if card is None:
                    continue
                detected = self._card_spotted(idx, card)
                if idx != seat and not detected:
                    masked.add(card.uid)
                    contact = dict(hidden=True) if self.sector_battle else dict(hidden=True, lane=lane)
                    if seat is not None and card.equipment.contact and not (
                            self.sector_battle and self.conquest.in_reserve(idx, card)):
                        contact.update(bearing=True, contact_id=self._bearing(idx,card))
                    board.append(contact)
                    continue
                extra = dict(card.view(preparation=idx == self.active and p.withdraw_open),
                             lane=lane, withdraw_cost=duel_timed.withdraw_cost(card))
                if self.sector_battle:
                    for status in extra['statuses']:
                        if status['key'] == 'evading':
                            status['text'] = '付费换位后至下个己方回合开始，提高对炮击和鱼雷的规避率。加成随舰船机动与距离变化。'
                    route = self.conquest.passages[idx].get(card.uid)
                    moving = bool(route and not route.arrived)
                    extra.update(sector=card.sector, in_transit=moving, in_reserve=self.conquest.in_reserve(idx, card))
                    if moving and seat != idx:
                        scan_sector, scan_lane = duel_sensors.radar_berth(self.conquest, idx, card)
                        extra.update(sector=scan_sector, lane=scan_lane)
                        if card.equipment.radar_area:
                            extra['radar_contact_cell'] = dict(sector=scan_sector, lane=scan_lane)
                if self.conquest:
                    extra['visibility'] = dict(detected=detected, base_km=card.combat_profile['detect_km'],
                        range_km=round(self.conquest.detection_range(card),4), bloom_turns=int(card.gun_bloom_km>0),
                        fire_bonus_km=2 if card.burn_turns else 0)
                if idx == seat and 'radar' in card.equipment.cooldowns:
                    radar = next(a for a in extra['abilities'] if a['key'] == 'radar')
                    radar['radar_coverage'] = duel_sensors.radar_footprint(
                        self.conquest, seat, card, radar['native']['ship_range_km'], p.board)
                    radar['radar_flanks'] = duel_sensors.radar_flanks(
                        self.conquest, seat, card, radar['native']['ship_range_km'], p.board)
                if idx == seat and 'hydro' in card.equipment.cooldowns:
                    hydro = next(a for a in extra['abilities'] if a['key'] == 'hydro')
                    hydro['hydro_coverage'] = duel_sensors.hydro_footprint(
                        self.conquest, seat, card, hydro['native']['ship_range_km'], p.board)
                if idx == seat and 'torpedo' in card.equipment.cooldowns:
                    torpedo = next(ability for ability in extra['abilities'] if ability['key'] == 'torpedo')
                    unseen = self.conquest.unseen(idx, self._players) if self.conquest and card.equipment.depth == 'deep' else ()
                    if self.sector_battle:
                        reach = torpedoes.sector_aim(self, idx, card, torpedo)
                        torpedo['sector_aim'] = {
                            zone: {str(lane): solution for lane, solution in choices.items()}
                            for zone, choices in reach.items()
                        }
                    else:
                        torpedo['aim_lanes'] = torpedoes.aim_lanes(card, p.board, self._players[1-idx].board, torpedo, unseen)
                if idx != seat:
                    extra['abilities'] = [dict(key=a['key'], scope=a['scope'], effect=a['effect'],
                                               name=a['name'], text=a['text'], cost=a['cost'], hidden_state=True)
                                          if a['key'] in ('torpedo', 'torpedo_reload','torpedo_switch') else a
                                          for a in extra['abilities']]
                board.append(extra)
            players.append(dict(hp=p.hp, max_hp=p.max_hp, energy=p.energy, max_energy=p.max_energy, reserve=p.reserve,
                                opening_command=self._command_curves[idx][0], command_cap=self._command_curves[idx][-1],
                                flagship_lost=p.flagship_lost, flagship_exposed=self._flagship_exposed(idx),
                                command_disruption_turns=p.command_disruption_turns,
                                command_penalty=p.command_penalty,
                                turns=p.turns, deck_count=len(p.deck), hand_count=len(p.hand),
                                discard_count=p.discard_count,
                                deployed_ship_ids=sorted(p.deployed_ship_ids) if idx==seat or not self.conquest else [],
                                hand=[dict(c.view(), play_cost=self._play_cost(c), deployment_locked=self.active == idx and c.spec.ship_id in p.deployed_ship_ids)
                                      for c in p.hand] if idx == seat else [],
                                board=board, trap=trap, fatigue=p.fatigue, withdrew=p.withdrew,
                                supply_delayed=p.supply_delayed))
        legal = self.legal_actions(seat)
        events = []
        for event, audience in zip(self._events, self._event_masks):
            public = torpedoes.visible_event(event, seat)
            if public is not None and (entry := audience.get(seat, public)) is not None:
                events.append(entry)
        pending = deepcopy(self._pending)
        if pending and pending['attacker'] in masked:
            pending = dict(attacker=None, target=pending['target'], shell=None)
        if pending and pending.get('target') in masked:
            pending['target'] = None
        weapon_previews, air_torpedo_previews = equipment.weapon_previews(self,seat,legal)
        series = dict(best_of=self.config.best_of, round=self.series_round, wins=list(self.series_wins),
                      draws=self.series_draws, ready=sorted(self._round_ready), complete=self.series_finished)
        return dict(seat=seat, rules_version=RULES_VERSION, revision=self.revision, phase=self.phase, series=series,
                    active=self.active, actor=self.actor, turn=self._players[self.active].turns,
                    config=self.config.as_dict(), board_limit=self.config.ship_count if self.sector_battle else BOARD_LIMIT,
                    sector_battle=self.sector_battle,
                    command_cap=players[seat if seat is not None else self.active]['command_cap'],
                    preparation_open=seat == self.actor and self.phase == 'main' and self._players[seat].withdraw_open,
                    withdraw_open=not self.sector_battle and seat == self.actor and self.phase == 'main' and self._players[seat].withdraw_open,
                    winner=self.winner, victory_reason=self.victory_reason, pending=pending, players=players,
                    conquest=self.conquest.view(seat, self._players) if self.conquest is not None else None,
                    battle_mode=self.battle_mode, torpedo_waves=torpedoes.public_waves(self, seat),
                    smoke_zones=self.smoke.view(self, seat),
                    legal=legal, command_shortfalls=self._command_shortfalls(seat, legal),
                    attack_previews=self._attack_previews(seat, legal), objective_previews=self._objective_previews(seat),
                    weapon_previews=weapon_previews, air_torpedo_previews=air_torpedo_previews,
                    events=deepcopy(events[-60:]))

    def bot_action(self, difficulty=None):
        if difficulty is None:
            difficulty = self.solo_difficulty if self.solo_difficulty and self.actor == 1 else 'standard'
        return choose_bot_action(self.view(self.actor), difficulty)

    @property
    def turn_number(self):
        return self._players[self.active].turns

    def timeout_action(self):
        if self.phase == 'main':
            return {'type': 'end'}
        if self.phase == 'reaction':
            return {'type': 'pass'}
        return None


def choose_bot_action(view,difficulty='standard'):
    """Choose using only the bot seat's view, including the public enemy board."""
    actions = view['legal']
    if not actions:
        raise ValueError('当前席位没有行动机会')
    if difficulty not in duel_opponents.DIFFICULTIES:
        raise ValueError('未知的演习对手强度')
    enemy_side = 1-view['seat']
    enemy = view['players'][enemy_side]
    contacts = [c for c in enemy['board'] if c.get('hidden')]
    if contacts:
        seats = list(view['players'])
        seats[enemy_side] = dict(enemy,board=[c for c in enemy['board'] if not c.get('hidden')])
        view = dict(view,players=seats)
    fallback = duel_opponents.return_to_port(view)
    if fallback:
        return fallback
    if difficulty == 'cadet':
        return duel_opponents.cadet_action(view)
    if difficulty == 'veteran' and view['phase']=='mulligan':
        return duel_opponents.veteran_mulligan(view)
    seat = view['seat']
    p, enemy = view['players'][seat], view['players'][1-seat]
    cards = {c['uid']: c for c in (*p['hand'], *p['board'], *enemy['board'])}
    incoming = [wave for wave in view.get('torpedo_waves', ()) if wave['target_seat'] == seat and wave['eta'] == 1]
    danger = {lane for wave in incoming for lane in wave.get('lanes', ())}
    own_lanes = {ship['lane']: ship for ship in p['board']}
    if view['phase'] == 'mulligan':
        discard = sorted(c['uid'] for c in p['hand'] if c['kind'] != 'ship' or c['cost'] > 2)
        return next(a for a in actions if a['cards'] == discard)
    if view['phase'] == 'reaction':
        reactions = [a for a in actions if a['type'] == 'react']
        return max(reactions, key=lambda a: cards[a['target']]['hp'] if 'target' in a else 0)

    can_prepare = {a['prepare'] for a in actions if 'prepare' in a}
    station = None
    objective = view.get('conquest')
    dispatch = None
    if objective:
        # Choose from this seat's projected chart; never consult an unrevealed enemy course.
        own_routes = {r['uid']: r for r in objective['routes'][seat]}
        sites = {s['name']: s for s in objective['points']}
        def sortie_value(a):
            ship, name = cards[a['contest']], a['point']
            site = sites[name]
            eta = objective['dispatch_eta'][ship['uid']][name]
            holding = own_routes.get(ship['uid'])
            assigned = sum(r.get('point') == name for r in own_routes.values())
            known_enemy = sum(r.get('point') == name for r in objective['routes'][1-seat])
            strategic = (duel_opponents.veteran_sortie(view, ship, site, eta, holding, own_routes)
                         if difficulty == 'veteran' else 0)
            return strategic + (8 if site['owner'] != seat else 0) + 3 * known_enemy - 5 * assigned - 2 * eta + (
                site['weight_by_class'][ship['ship_class']] + min(2, site['yield_points']/12)) - (
                5 if holding and sites[holding['point']]['owner'] != seat else 0)
        commands = [a for a in actions if 'contest' in a and a['point'] in sites and (
            a['contest'] not in own_routes or own_routes[a['contest']]['arrived'] and
            sites[own_routes[a['contest']]['point']]['owner'] == seat)]
        if commands:
            best = max(commands, key=sortie_value)
            if sortie_value(best) > 0:
                dispatch, station = best, best['contest']
                actions = duel_opponents.save_for_sortie(view, dispatch)

    def priority(action):
        kind, target = action['type'], action.get('target')
        card, ship = cards.get(action.get('card'), {}), cards.get(target, {})
        if kind == 'withdraw':
            threatened = card['lane'] in danger or any(other['ready'] and other['attack'] >= card['hp']
                                                      for other in enemy['board'])
            preserves_space = len(p['board']) > 1 and card['uid'] != station
            return 67 if threatened and preserves_space and card['hp'] <= 2 and p['hp'] > 8 else -2
        if kind == 'reposition':
            if action['lane'] in danger:
                return -1
            swap = own_lanes.get(action['lane'])
            if card['lane'] in danger:
                if swap and (swap['hp'] <= card['hp'] or swap['guard']):
                    return -1
                return (84 if card['hp'] <= 2 else 66) - int(bool(swap)) * 6
            if not swap and p['energy'] > 1 and card['combat_profile']['maneuver'] == 'high':
                threat = any(other['depth'] == 'surface' and card['hp'] <= other['attack']
                             < card['hp'] + (1 if other['attack'] <= 3 else 2) for other in enemy['board'])
                if threat:
                    return 18
            return -1
        if kind == 'attack':
            if target == FLAGSHIP:
                if card['combat_profile']['salvo_power'] >= enemy['hp']:
                    return 60 if objective else 100
                return -1 if card['uid'] == station else 42 + card['attack']
            # Prefer trades that remove an enemy and preserve our ship.
            options = view['attack_previews'][card['uid']][target]
            forecast = options['shells'][action['shell']] if 'shell' in action else options
            strike = forecast.get('expected_damage',ship['hp']-forecast['target_hp'])
            if not strike and not forecast['can_ignite']:
                return -2
            if (card['uid'] in can_prepare and forecast['attacker_hp'] == 0 and forecast['target_hp'] > 0
                    and not (forecast['can_ignite'] and forecast['target_hp'] == 1)):
                return -1
            if card['uid'] == station and not (strike >= ship['hp'] and (
                    objective['score'][1-seat] <= 60 or
                    any(r['uid'] == target and r['arrived'] for r in objective['routes'][1-seat]))):
                return -1
            fire = (4 if forecast['target_hp'] == 1 else .6) if forecast['can_ignite'] else 0
            return (50 + 12*(strike >= ship['hp']) + 7*(forecast['attacker_hp'] > 0)
                    + ship['attack'] - ship['hp'] + strike + fire)
        if kind == 'play':
            key = card['base_key']
            if key == 'pursuit':
                return 100 if enemy['hp'] <= 2 else 26
            if key in ('salvo', 'cape') and ship:
                return 70 + ship['attack'] + 8*(ship['hp'] <= (3 if key == 'salvo' else 2))
            if card['kind'] == 'ship':
                return 57 + card['cost']
            if key == 'hero':
                return 67 if ship['ready'] else -10
            if key == 'repair':
                return 64 if ship['max_hp'] - ship['hp'] >= 2 else 18
            if key == 'watch_bill':
                return 32 if p['energy'] >= 2 or p['hand_count'] < 3 else 12
            if key == 'relay_crew':
                return 50 + ship['attack'] if ship['combat_profile']['gun_cooldown_turns'] == 1 else 23
            if (merit := merit_cards.EFFECTS.get(key)) is not None:
                effect = merit.effect
                if effect == 'flank':
                    return 100 if enemy['hp'] <= merit.amount else 30
                if effect == 'suppress':
                    return 62 + min(6, ship['attack'])
                if effect in ('strike', 'strip', 'reveal', 'revenge', 'last_stand', 'airstrike', 'designate'):
                    return 70 if ship['hp'] <= merit.amount else 51
                if effect == 'mend':
                    return 64 if ship['max_hp'] - ship['hp'] >= 2 else 18
                if effect == 'supply':
                    return 54 if p['hp'] <= 10 else 18
                if effect in ('rally', 'blockade'):
                    return 66 if ship['uid'] != station else 20
                if effect in ('screen', 'fleet_screen'):
                    return 53 if any(c['ship_class'] == 'CV' for c in enemy['board']) else 16
                if effect == 'veil':
                    return 38 if ship['hp'] <= 2 and not ship['ready'] else 4
                return 47 if effect in ('salvage', 'tutor') else 25
            return 25 if key == 'mines' else 12
        if kind == 'set':
            if not p['trap'] and card['key'] == 'crossfire':
                return 22 if any(s['combat_profile']['gun_cooldown_turns'] == 0 for s in p['board']) else 5
            if not p['trap'] and card['key'] == 'lifeboat':
                return 24 if p['board'] and p['deck_count'] >= 2 else 5
            return 20 if not p['trap'] else -10
        if kind == 'ability':
            ability = action['ability']
            detail = next(a for a in card['abilities'] if a['key'] == ability)
            if detail['scope'] == 'squadron':
                ability = detail['effect']
            if action.get('sector') and ability != 'torpedo':
                zone = action['sector']
                spotted = sum(foe.get('sector')==zone for foe in enemy['board'])
                site = next((s for s in objective['points'] if s['name']==zone),None)
                contested = site and (site['disputed'] or site['owner']==1-seat)
                return 34 + 6*spotted + (5 if contested else 0)
            if ability in ('combat_instruction', 'precision_spotter'):
                options = view['attack_previews'].get(card['uid'], {})
                forecasts = [shot for pair in options.values() for shot in (pair['shells'].values() or (pair,))]
                if ability == 'precision_spotter':
                    return 64 if any(shot['aim_penalty'] or shot['range_band'] == 'far' and shot['damage']
                                     for shot in forecasts) else -1
                effect = detail['instruction_effect']
                if effect == 'gunnery':
                    return 74 if any(shot['aim_penalty'] for shot in forecasts) else -1
                if effect == 'secondary_boost':
                    return 78 if p['energy'] else -1
                return 78 if effect in ('systems_reload', 'gun_reload') and not card['ready'] else 56
            if ability == 'torpedo':
                lanes = action['lanes']
                spread = detail['damage_by_width'][len(lanes)-1]
                excluded = detail.get('excluded_target_classes', ())
                opponents = [other for other in enemy['board'] if other['lane'] in lanes
                             and other.get('sector')==action.get('sector') and not other.get('in_transit')
                             and other['ship_class'] not in excluded and
                             (other.get('depth') != 'deep' or
                              card.get('depth') != 'surface' and other.get('detected'))]
                if not opponents:
                    return -1
                aims = detail.get('sector_aim',{}).get(action.get('sector'),{})
                def forecast(lane):
                    return aims.get(lane,aims.get(str(lane),{}))
                projected = likely_kills = 0.
                for other in opponents:
                    aim = forecast(other['lane'])
                    damage = aim['damage_by_width'][len(lanes)-1] if 'damage_by_width' in aim else spread
                    chance = aim.get('hit_chance',1.)
                    projected += min(other['hp'],damage)*chance
                    if damage >= other['hp']:
                        likely_kills += chance
                eta = max(forecast(lane).get('eta',detail['arrival_turns']) for lane in lanes)
                return 27 + 3 * projected + 5 * likely_kills - 5 * eta
            if ability == 'torpedo_switch':
                torp = next(a for a in card['abilities'] if a['key']=='torpedo')
                current = torp['ammo_index']
                def value(option):
                    return max((option['damage_by_width'][0] for foe in enemy['board']
                                if foe['ship_class'] not in option['excluded_target_classes']
                                and (view.get('sector_battle') or abs(foe['lane']-card['lane'])<=option['max_lane_gap'])),default=0)
                stock = torp['ammo_options']
                return 30 if value(stock[1-current]) > value(stock[current]) else -1
            if ability == 'hydro':
                origin = card['lane']
                data = detail.get('native') or {}
                watch_lanes = equipment.sensors.friendly_lanes(origin, data.get('torpedo_range_km', 0))
                if danger.intersection(watch_lanes):
                    return 72
                reach = detail.get('hydro_coverage', {})
                if any(foe['lane'] in reach.get(foe.get('sector', 'home'), ()) and
                       any(s['key'] in ('dive','periscope','smoke','fuel_smoke','creeping_smoke')
                           for s in foe['statuses']) for foe in enemy['board']):
                    return 62
                return 32 if any(any(a['key']=='torpedo' for a in foe['abilities']) for foe in enemy['board']) else -1
            if station and ability in ('dive','periscope','engine_boost','fuel_smoke','creeping_smoke','smoke') and (
                    action['card'] == station and ability != 'smoke' or target == station):
                return -1
            if ability in ('secondary','flight','squadron','asw'):
                if target == FLAGSHIP:
                    return 100 if enemy['hp'] == 1 else 29
                damage = 1 if ability == 'secondary' and not ship['guard'] else 2
                value = 67 if ship['hp'] <= damage else 34 if damage else 4
                if ability in ('flight','squadron') and ship and detail.get('aa_limit'):
                    exposure = detail['aa_exposure'] + (ship.get('aa') or 0)
                    value -= 3 if exposure >= detail['aa_limit'] else exposure / detail['aa_limit']
                return value
            if ability == 'radar':
                reach = detail['radar_coverage']
                def in_sweep(contact):
                    cell = contact.get('radar_contact_cell', contact)
                    zone, lane = cell.get('sector', 'home'), cell.get('lane')
                    return lane in reach.get(zone, ()) or lane in detail['radar_flanks'].get(zone, ())
                if any(in_sweep(contact) for contact in contacts):
                    return 64
                scope = {'smoke', 'fuel_smoke', 'creeping_smoke', 'short_smoke', 'initiative_prepared'}
                targets = [unit for unit in enemy['board'] if unit['depth']=='surface' and in_sweep(unit)]
                if any(any(s['key'] in scope for s in unit['statuses']) for unit in targets):
                    return 63
                if any(previews.get(unit['uid'],{}).get('aim_penalty',0)
                       for previews in view['attack_previews'].values() for unit in targets):
                    return 62
                # A blind search can be worthwhile, without knowing which sector holds a contact.
                return 18 if contacts and reach else -1
            if ability == 'sub_surveillance':
                return 62
            if ability == 'hydrophone':
                return 36 if p['energy'] >= 2 else 5
            if detail.get('timed'):
                if ability == 'timed_heal':
                    want = any((card.get('recovery') or {}).get('recoverable', {}).values())
                elif ability == 'timed_boost':
                    want = card['lane'] in danger and len(own_lanes) < BOARD_LIMIT
                elif ability == 'timed_smoke':
                    want = card['hp'] <= 4 and any(unit['attack'] >= 2 for unit in enemy['board'])
                elif ability == 'timed_spotter':
                    want = card['ready'] and any(abs(unit['lane'] - card['lane']) >= 2 for unit in enemy['board'])
                else:
                    want = card['ready'] and bool(view['attack_previews'].get(card['uid']))
                return 78 if bool(detail.get('timed_active')) != want else -10
            if ability in ('gun_reload','engine_boost'):
                if ability == 'engine_boost' and view['preparation_open'] and card['ready']:
                    return 68 if card['lane'] in danger and len(own_lanes) < BOARD_LIMIT else -10
                return 72 if not any(s['guard'] for s in enemy['board']) and card['attack'] >= enemy['hp'] else 45
            if ability == 'weapon_mode':
                if not card['ready']:
                    return -10
                possible = view['attack_previews'].get(card['uid'], {})
                if detail['mode_active']:
                    return 73 if not possible else -10
                mode = weapon_modes.profile(card['ship_id'])
                for target_id, forecast in possible.items():
                    if target_id == FLAGSHIP:
                        continue
                    gap = abs(cards[target_id]['lane'] - card['lane'])
                    if gap > max_lane_gap(mode['range_km']):
                        continue
                    for shell, shot in forecast['shells'].items():
                        shots = mode['alternate_ammo'].get(shell, ())
                        if any((shot['armor_outcome'] == 'shatter' and shot['armor_mm'] is not None
                                and a.get('penetration_mm', 0) >= shot['armor_mm']
                                and a['penetration_mm'] > shot['penetration_mm'])
                               or (shot['damage'] and weapon_modes.damage_bonus(a) > 0
                                   and cards[target_id]['hp'] == shot['damage'] + 1) for a in shots):
                            return 74
                return -10
            if ability == 'burst':
                active = any(s['key']=='burst' for s in card['statuses'])
                short = (detail.get('native') or {}).get('range_factor', 1) < .6
                targets = [a['target'] for a in actions if a['type'] == 'attack' and a['card'] == card['uid']]
                if short and active and card['ready'] and not targets:
                    return 72
                nearby = any(t == FLAGSHIP or abs(cards[t]['lane']-card['lane']) <= 1 for t in targets)
                return 71 if card['ready'] and not active and (not short or nearby) else -10
            if ability in ('repair_party', 'specialized_repair', 'pooled_repair'):
                return 51 if card['max_hp'] - card['hp'] >= 2 else 18
            if ability in ('pooled_smoke_short', 'pooled_smoke_long'):
                return 39 if card['hp'] <= 2 and any(c['attack'] >= card['hp'] for c in enemy['board']) else -1
            if ability == 'auxiliary_support':
                return 33 if p['energy'] >= 2 and enemy['board'] else -1
            if ability == 'hull_dcp' and any(status['key'] in ('achievement_fire','flooding') for status in card['statuses']):
                return 88 if card['hp'] == 1 else 38
            if ability == 'torpedo_reload':
                return 35 if enemy['board'] and p['energy'] >= 2 else 11
            if ability in ('fuel_smoke','short_smoke'):
                return 38 if card['hp'] <= 3 else 12
            if ability in ('creeping_smoke','smoke'):
                return 30 if ship and not ship['ready'] and ship['hp'] <= 3 else 3
            if ability == 'signature':
                sig = card['signature']
                if sig['effect'] == 'flank' and enemy['hp'] <= sig['amount']:
                    return 100
                if sig['effect'] == 'salvage' and p['deck_count'] == 0:
                    return -10
                if sig['effect'] in ('strike','strip','reveal') and ship and ship['hp'] <= sig['amount']:
                    return 71
                return 47 if sig['effect'] == 'boost' and card['ready'] else 24
            if ability == 'sonar_ping':
                return 35 if p['energy'] >= 2 and ship.get('hp',0) >= 3 else 13
            if ability in ('dive','periscope'):
                return 33 if card['hp'] <= 2 and not card['ready'] else 6
            if ability == 'air_smoke':
                return 32 if ship['hp'] <= 3 and not ship['ready'] else 8
            if ability in ('air_repair', 'air_dcp', 'air_cooling'):
                return 32 if p['energy'] >= 3 else 15
            if ability in ('hull_fighter', 'patrol', 'air_evade'):
                return 25 if any(c['ship_class'] == 'CV' for c in enemy['board']) else 5
            return 14 if ship.get('mined') else 5
        if 'contest' in action:
            return 4 if action == dispatch else -3
        if 'prepare' in action:
            threats = max((c['attack'] for c in enemy['board'] if c['depth'] == 'surface'), default=0)
            return 2.7 if threats and p['hp'] > max(5, threats) else 1.5
        return (2 + cards[action['guard']]['hp']/100) if 'guard' in action else 0

    if difficulty == 'veteran':
        return duel_opponents.veteran_action(dict(view, legal=actions), priority, station)
    return max(actions, key=priority)
