"""Keep fractional repair capacity while the card's durability stays integral."""
from dataclasses import dataclass, field
from fractions import Fraction

from .duel_timed import WINDOW_SECONDS
from .duel_repair_metadata import REPAIR_PROFILES


_KINDS = ('dot', 'ordinary', 'citadel')
_ZERO = Fraction(0)


def _points():
    return dict.fromkeys(_KINDS, _ZERO)


def _fraction(value):
    return _ZERO if value is None else Fraction(str(value))


@dataclass
class RecoveryLedger:
    eligible: dict = field(default_factory=_points)
    ineligible: dict = field(default_factory=_points)
    pending: Fraction = _ZERO

    def copy(self):
        return RecoveryLedger(self.eligible.copy(), self.ineligible.copy(), self.pending)

    def missing(self):
        return sum(self.eligible.values()) + sum(self.ineligible.values()) + self.pending

    def wound(self, kind, points, recoverable):
        eligible = points * recoverable
        self.eligible[kind] += eligible
        self.ineligible[kind] += points-eligible

    @staticmethod
    def _take(buckets, amount):
        for kind in _KINDS:
            taken = min(buckets[kind], amount)
            buckets[kind] -= taken
            amount -= taken
        return amount

    def remove_direct(self, amount):
        # Direct repairs can restore wounds that the fitted party cannot reach.
        left = self._take(self.ineligible, amount)
        taken = min(self.pending, left)
        self.pending -= taken
        self._take(self.eligible, left-taken)

    def work(self, points):
        self._take(self.eligible, points)
        self.pending += points
        whole = int(self.pending)
        self.pending -= whole
        return whole


def profile(card):
    return REPAIR_PROFILES.get(str(card.spec.ship_id), {}).get('selected')


def _native_duration(record):
    return _fraction(record.get('duration_s') or record.get('pool_duration_s'))


def _per_second(card, record):
    rate = _fraction(record.get('restore_per_second_fraction'))
    fixed = _fraction(record.get('restore_per_second_hp'))
    if fixed:
        native_hp = _fraction(REPAIR_PROFILES[str(card.spec.ship_id)].get('native_max_hp'))
        if not native_hp:
            return _ZERO
        rate += fixed / native_hp
    return rate * card.spec.hp


def has_native_repair(card):
    record = profile(card)
    return bool(record and record.get('ordinary_fraction') is not None and _native_duration(record)
                and _per_second(card, record) > 0)


def _wound_rate(card, kind, *, light=False):
    if kind == 'dot' or light:
        return Fraction(1)
    record = profile(card)
    return _fraction(record.get(kind + '_fraction')) if record else _ZERO


def _reconcile(card, ledger):
    delta = card.spec.hp-card.hp-ledger.missing()
    if delta > 0:
        ledger.wound('ordinary', delta, _wound_rate(card, 'ordinary'))
    elif delta < 0:
        ledger.remove_direct(-delta)
    return ledger


def _snapshot(card):
    ledger = card.injuries
    if ledger.missing() != card.spec.hp-card.hp:
        return _reconcile(card, ledger.copy())
    return ledger


def damage_kind(impact, *, armor_outcome=None, shell_effect=None):
    if impact in ('fire', 'flood', 'flooding', 'dot'):
        return 'dot'
    if impact == 'cannon' and (armor_outcome == 'citadel' or shell_effect == 'ap_citadel'):
        return 'citadel'
    return 'ordinary'


def damage_ship(card, points, kind, *, light=False):
    actual = min(card.hp, points)
    if actual > 0:
        ledger = _reconcile(card, card.injuries)
        ledger.wound(kind, actual, _wound_rate(card, kind, light=light))
        card.hp -= actual
    return actual


def _cap(card, record, *, seconds=None, cap=None):
    duration = _native_duration(record)
    if seconds is not None:
        duration = max(_ZERO, min(duration, _fraction(seconds)))
    budget = _per_second(card, record)*duration
    return budget if cap is None else max(_ZERO, min(budget, _fraction(cap)))


def _work(card, ledger, *, seconds=None, cap=None):
    if not card.hp or not has_native_repair(card):
        return _ZERO
    return min(sum(ledger.eligible.values()), _cap(card, profile(card), seconds=seconds, cap=cap))


def repair_work(card, *, seconds=None, cap=None):
    """Actual eligible work available to a native party, including fractional HP."""
    return _work(card, _snapshot(card), seconds=seconds, cap=cap)


def _direct_amount(card, cap):
    missing = card.spec.hp-card.hp
    return max(0, missing if cap is None else min(missing, int(cap))) if card.hp > 0 else 0


def repair_amount(card, *, native=False, seconds=None, cap=None):
    """Preview whole durability restored by the selected repair action."""
    if not native:
        return _direct_amount(card, cap)
    ledger = _snapshot(card)
    return int(ledger.pending + _work(card, ledger, seconds=seconds, cap=cap))


def repair_ship(card, *, native=False, seconds=None, cap=None):
    """Spend outstanding damage and return whole durability restored now."""
    ledger = _reconcile(card, card.injuries)
    if native:
        points = ledger.work(_work(card, ledger, seconds=seconds, cap=cap))
    else:
        points = _direct_amount(card, cap)
        ledger.remove_direct(points)
    card.hp += points
    return points


def view(card):
    ledger = _snapshot(card)
    record = profile(card) or {}
    native = has_native_repair(card)
    gear = getattr(card, 'equipment', None)
    remaining = getattr(gear, 'timed_remaining', {})
    seconds = None
    if 'timed_heal' in remaining:
        seconds = gear.timed_heal_seconds or (WINDOW_SECONDS if remaining['timed_heal'] > 0 else 0)
    return dict(native=native, dot_fraction=1, ordinary_fraction=record.get('ordinary_fraction'),
                citadel_fraction=record.get('citadel_fraction'), partial_hp=float(ledger.pending),
                damage={k: float(ledger.eligible[k]+ledger.ineligible[k]) for k in _KINDS},
                recoverable={k: float(ledger.eligible[k]) for k in _KINDS},
                heal_potential=float(ledger.pending+sum(ledger.eligible.values())),
                full_use_cap=float(_cap(card, record, seconds=seconds)) if native else None,
                next_full_use=int(ledger.pending+_work(card, ledger, seconds=seconds)) if native else None,
                timed_window_seconds=seconds)
