"""Validated settings shared by the match engine, solo panel, and room host."""
from dataclasses import dataclass, field, replace
from math import ceil
from types import MappingProxyType


MAX_SHIP_COUNT = 12
MAX_HONOR_COUNT = 4
CLASS_NAMES = {'DD': '驱逐舰', 'CA': '巡洋舰', 'BB': '战列舰', 'CV': '航空母舰', 'SS': '潜艇'}
DRAW_REPEAT_TURNS = 3
TURN_TIME_SECONDS = 20
LANE_DISTANCE_KM = (5, 10, 15, 20)
OPENING_COMMAND_POWER = 40_000
MAX_COMMAND_POWER = 90_000
MAX_ENERGY = 7
CONQUEST_TURN_ENERGY = (8, 10, 11, 12)
_BASE_COMMAND = {'classic': tuple(range(2, MAX_ENERGY + 1)), 'conquest': CONQUEST_TURN_ENERGY}


def command_power_band(power):
    """Only the earned threshold is needed when sharing an account with the room."""
    if power is None:
        return 0
    if type(power) is not int or power < 0:
        raise ValueError('账号综合战力必须为非负整数')
    if power >= MAX_COMMAND_POWER:
        return MAX_COMMAND_POWER
    return OPENING_COMMAND_POWER if power >= OPENING_COMMAND_POWER else 0


def command_curve(power, battle_mode='conquest'):
    """First personal turn, ordinary growth, then the enduring personal ceiling."""
    if not isinstance(battle_mode, str) or battle_mode not in _BASE_COMMAND:
        raise ValueError('未知的对局胜利规则')
    base = _BASE_COMMAND[battle_mode]
    band = command_power_band(power)
    return (base[0] + (band >= OPENING_COMMAND_POWER), *base[1:], base[-1] + (band >= MAX_COMMAND_POWER))


def command_limits(power, battle_mode='conquest'):
    curve = command_curve(power, battle_mode)
    return curve[0], curve[-1]


def reload_turns(seconds):
    return max(1, ceil(seconds / TURN_TIME_SECONDS))


def max_lane_gap(range_km):
    # Opposing ships in the same lane can close to their weapon's effective range.
    return sum(distance <= (range_km or 0) for distance in LANE_DISTANCE_KM[1:])


HP_OPTIONS = (100, 125, 150, 175, 200)
TURN_OPTIONS = (0, 30, 45, 60, 90, 120, 180)
SCORE_OPTIONS = (1000, 1200, 1400, 1600)
SERIES_OPTIONS = (1, 3, 5)


@dataclass(frozen=True)
class DuelMatchConfig:
    ship_count: int = 6
    honor_count: int = 2
    hp_percent: int = 200
    turn_seconds: int = 0
    score_target: int = 1000
    best_of: int = 1
    class_limits: dict = field(default_factory=dict, hash=False)

    def __post_init__(self):
        choices = (('舰船种数', self.ship_count, range(6, MAX_SHIP_COUNT + 1)),
                   ('成就牌位', self.honor_count, range(MAX_HONOR_COUNT + 1)),
                   ('耐久倍率', self.hp_percent, HP_OPTIONS), ('单回合限时', self.turn_seconds, TURN_OPTIONS),
                   ('胜利分数', self.score_target, SCORE_OPTIONS), ('赛制', self.best_of, SERIES_OPTIONS))
        for label, value, allowed in choices:
            if type(value) is not int or value not in allowed:
                raise ValueError(f'{label}设置无效')
        limits = self.class_limits
        if not isinstance(limits, (dict, MappingProxyType)) or limits.keys() - CLASS_NAMES.keys():
            raise ValueError('舰种上限只接受 DD、CA、BB、CV、SS')
        if any(type(n) is not int or not 0 <= n <= MAX_SHIP_COUNT for n in limits.values()):
            raise ValueError(f'舰种上限必须是 0 至 {MAX_SHIP_COUNT} 的整数')
        if sum(limits.get(cls, self.ship_count) for cls in CLASS_NAMES) < self.ship_count:
            raise ValueError(f'各舰种上限之和不足以编满 {self.ship_count} 艘')
        object.__setattr__(self, 'class_limits', MappingProxyType(dict(limits)))

    def as_dict(self):
        return {**vars(self), 'class_limits': dict(self.class_limits)}

    def __deepcopy__(self, memo):
        return self

    def scale_hp(self, base):
        return (base * self.hp_percent + 50) // 100


DEFAULT_MATCH = DuelMatchConfig()
# The original tabletop API uses the unscaled profile when called without a match preset.
BASE_MATCH = replace(DEFAULT_MATCH, hp_percent=100, score_target=1000)


def match_config(value=None):
    if isinstance(value, DuelMatchConfig):
        return value
    if value is None:
        return DEFAULT_MATCH
    if not isinstance(value, dict) or value.keys() - DEFAULT_MATCH.as_dict().keys():
        raise ValueError('对局设置包含无效字段')
    return replace(DEFAULT_MATCH, **value)
