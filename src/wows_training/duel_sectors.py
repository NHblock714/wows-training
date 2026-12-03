"""World-distance rules for the four-slot sectors in a conquest card duel."""
from math import ceil, sqrt
from . import duel_timed
from .duel_card_rating import duel_probability_bonus

TORPEDO_ACCURACY = dict(full_range_fraction=.4, edge_chance=.65)


def firing_neighbor(chart, source, destination):
    return (source == destination or 'home' in (source,destination)
            or chart.sectors.adjacent(source,destination))


def torpedo_stride(speed_knots):
    # One paired card turn compresses travel, as with a ship's chart stride.
    return max(1., speed_knots or 62.) * .16


def travel_turns(km, speed_knots):
    return max(1, ceil(km / torpedo_stride(speed_knots) - 1e-10))


def torpedo_hit_chance(distance_km, range_km):
    fraction = distance_km / (range_km or 5.)
    full = TORPEDO_ACCURACY['full_range_fraction']
    long_range = max(0., min(1., (fraction-full)/(1.-full)))
    return round(1. - (1.-TORPEDO_ACCURACY['edge_chance'])*long_range, 3)


def hit_chance(ship, distance, *, locked=False):
    from . import duel_weapon_modes
    stats = ship.combat_profile
    ten, fifteen = stats['dispersion_10km_m'], stats['dispersion_15km_m']
    if ten and fifteen:
        dispersion = max(15., ten + (fifteen-ten) * (distance-10.) / 5.)
    else:
        dispersion = 35. + 8. * distance
    mode = duel_weapon_modes.active(ship)
    if mode:
        dispersion *= mode['dispersion_factor']
    # A tabletop salvo represents multiple shells. The value predicts at least one effective hit.
    chance = 1.12 - dispersion / (420. * (stats['sigma'] or 2.) / 2.) - distance / 180.
    return round(min(1., max(.15, chance + (.18 if locked else 0.))), 3)


def _unit(value):
    return min(1., max(0., value))


def _maneuver_evasion(target, distance_km, *, torpedo=False):
    """Conditional probability of dodging an otherwise on-target tabletop salvo."""
    if target is None:
        return 0.
    stats = target.combat_profile
    speed, radius, rudder = (stats[key] for key in ('speed_knots', 'turning_radius_m', 'rudder_s'))
    # Missing evidence contributes no bonus. Equal weights keep each native characteristic legible.
    if speed is not None:
        speed *= 1.25 if duel_timed.boosted(target) else 1.
        cover = target.equipment.smoke_cover
        if cover:
            speed *= cover['speed_factor']
    mobility = ((0. if speed is None else _unit((speed - 18.) / 27.))
                + (0. if radius is None else _unit((1150. - radius) / 650.))
                + (0. if rudder is None else _unit((22. - rudder) / 20.))) / 3.
    opportunity = _unit(distance_km / (12. if torpedo else 18.))
    passive = mobility * ((.08 + .20 * opportunity) if torpedo else (.04 + .15 * opportunity))
    prepared = (.06 + .12 * mobility) * (.6 + .4*opportunity) if target.equipment.evading else 0.
    return passive + prepared


def target_evasion(target, distance_km, *, torpedo=False, locked=False):
    mobility = _maneuver_evasion(target,distance_km,torpedo=torpedo)
    return _forecast(1.,target,mobility,hit_bonus=0.,locked=locked)['evasion_chance']


def _forecast(base, target, mobility, *, hit_bonus, locked):
    grade = target.spec.rarity if target is not None else None
    lock_factor = .5 if locked else 1.
    rarity_evasion = duel_probability_bonus(grade)[1] * lock_factor
    accuracy_bonus = min(1. - base, hit_bonus)
    offset = min(rarity_evasion, hit_bonus - accuracy_bonus)
    rarity_evasion -= offset
    adjusted = round(base + accuracy_bonus, 3)
    evasion = round(mobility * lock_factor + rarity_evasion, 3)
    return dict(base_hit_chance=adjusted, evasion_chance=evasion, hit_chance=round(adjusted*(1.-evasion), 3),
                hit_bonus=round(accuracy_bonus+offset,4), evasion_bonus=round(rarity_evasion,4),
                accuracy_bonus=round(accuracy_bonus,4), evasion_offset=round(offset,4))


def accuracy_forecast(base, target, distance, *, hit_bonus=0., torpedo=False, locked=False):
    mobility = _maneuver_evasion(target,distance,torpedo=torpedo)
    return _forecast(base,target,mobility,hit_bonus=hit_bonus,locked=locked)


def guaranteed_forecast(target, *, hit_bonus=0., locked=False):
    """Previously reliable attacks can be dodged by a rarity advantage."""
    return _forecast(1.,target,0.,hit_bonus=hit_bonus,locked=locked)


def gun_forecast(shooter, target, distance, *, locked=False):
    base = hit_chance(shooter, distance, locked=locked)
    return accuracy_forecast(base, target, distance, locked=locked,
                             hit_bonus=duel_probability_bonus(shooter.spec.rarity)[0])


def resolve_accuracy(forecast, roll):
    missed = roll >= forecast['hit_chance']
    return dict(missed=missed, evaded=missed and roll < forecast['base_hit_chance'])


def roll_guaranteed(forecast, rng):
    if forecast['hit_chance'] == 1.:
        return {}
    odds = {key: forecast[key] for key in ('base_hit_chance','evasion_chance','hit_chance','hit_bonus','evasion_bonus',
                                           'accuracy_bonus','evasion_offset')}
    return dict(odds, **resolve_accuracy(forecast, rng.random()))


def segment_contact(layout, shot_start, shot_end, ship_start, ship_end, radius_km):
    """First simultaneous intersection of the moving ship and a travelling lane marker."""
    def relative(a,b):
        return ((a[0]-b[0])*layout['width_km'], (a[1]-b[1])*layout['height_km'])
    x,y = relative(shot_start,ship_start)
    end_x,end_y = relative(shot_end,ship_end)
    dx,dy = end_x-x, end_y-y
    constant = x*x + y*y - radius_km**2
    if constant <= 0:
        return 0.
    square = dx*dx + dy*dy
    dot = x*dx + y*dy
    discriminant = dot*dot-square*constant
    if square == 0 or discriminant < 0:
        return None
    entry = (-dot-sqrt(discriminant))/square
    return entry if 0 <= entry <= 1 else None
