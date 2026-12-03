"""Translate verified ship characteristics into bounded card-duel rules."""
from functools import lru_cache

from .duel_combat_metadata import COMBAT_PROFILES
from . import duel_weapon_modes as weapon_modes


_NATIVE_FIELDS = ('speed_knots', 'detect_km', 'turning_radius_m', 'rudder_s', 'reload_s',
                  'sigma', 'dispersion_10km_m', 'dispersion_15km_m')
# High-concealment thresholds use the same fully equipped distances as the cards.
_CONCEALMENT_KM = {'DD': 6.16, 'CA': 8.91, 'BB': 10.73, 'CV': 8.1, 'SS': 5.02}
_RANGES = ('near', 'mid', 'far', 'far')


def _accuracy(ship_class, sigma, at_10, at_15):
    if sigma is None:
        return 'ordinary'
    if ship_class == 'BB' and at_15 is not None:
        if at_15 <= 193 and sigma >= 1.85:
            return 'precise'
        if at_15 >= 204 and (sigma <= 2.0 or at_15 >= 212):
            return 'wide'
    if ship_class == 'CA' and at_15 is not None:
        if at_15 <= 139 and sigma >= 2.05:
            return 'precise'
        if at_15 >= 171 and sigma <= 2.05:
            return 'wide'
    if ship_class == 'DD' and at_10 is not None:
        if at_10 <= 84 and sigma >= 2.0:
            return 'precise'
        if at_10 >= 105 and sigma <= 2.0:
            return 'wide'
    return 'ordinary'


def _accuracy_style(ship_class, native):
    slope = native.get('dispersion_slope_m_per_km')
    intercept = native.get('dispersion_intercept_m')
    if ship_class == 'BB':
        if (slope, intercept) == (5.0, 105.0):
            return 'long_range'
        if slope is not None and intercept is not None and 11.7 <= slope <= 12.0 and 32 <= intercept <= 36:
            return 'close_range'
    if ship_class == 'CA' and native.get('ship_index', '').startswith('PRSC') and (slope, intercept) == (9.5, 15.0):
        return 'close_range'
    return 'balanced'


@lru_cache(maxsize=None)
def profile(ship_id, ship_class):
    native = COMBAT_PROFILES.get(str(ship_id), {})
    data = {key: native.get(key) for key in _NATIVE_FIELDS}
    speed, concealment, radius, rudder, reload_s, sigma, at_10, at_15 = data.values()
    data.update(batteries=native.get('batteries', {}), main_gun_status=native.get('main_gun_status'))
    data['base_detect_km'] = concealment
    if concealment is not None:
        concealment = round(concealment * 0.9 * 0.9, 4)
        data['detect_km'] = concealment
    maneuver = 'ordinary'
    if radius is not None and rudder is not None:
        if radius <= 660 and rudder <= (6.2 if ship_class == 'DD' else 4.5):
            maneuver = 'high'
        elif radius >= 780 or rudder >= 8.5:
            maneuver = 'low'
    reload = 'ordinary'
    if reload_s is not None:
        if reload_s <= 5:
            reload = 'rapid'
        elif reload_s >= 38:
            reload = 'slow'
    return dict(data, speed='fast' if speed is not None and speed >= 39 else 'ordinary', maneuver=maneuver,
                concealment='high' if concealment is not None and concealment <= _CONCEALMENT_KM[ship_class]
                else 'ordinary', accuracy=_accuracy(ship_class, sigma, at_10, at_15),
                accuracy_style=_accuracy_style(ship_class, native), reload=reload)


def can_prepare(card):
    return card.spec.ship_class != 'SS' and card.combat_profile['concealment'] == 'high'


def exchange_order(attacker, target):
    if target is None or target.retaliation <= 0:
        return 'simultaneous'
    ours, theirs = attacker.equipment.initiative_prepared, target.equipment.initiative_prepared
    return 'simultaneous' if ours == theirs else 'attacker' if ours else 'defender'


def aim(attacker, target, gap, *, locked):
    if target is None:
        return None, None, 0, 0
    band, accuracy = _RANGES[gap], attacker.combat_profile['accuracy']
    style = attacker.combat_profile['accuracy_style']
    mode = weapon_modes.active(attacker)
    if mode and mode['dispersion_factor'] != 1:
        stats = attacker.combat_profile
        factor = mode['dispersion_factor']
        at10, at15 = stats['dispersion_10km_m'], stats['dispersion_15km_m']
        accuracy = _accuracy(attacker.spec.ship_class, stats['sigma'], at10 * factor if at10 else None,
                             at15 * factor if at15 else None)
    if style == 'long_range':
        accuracy = 'precise' if band == 'far' else 'ordinary'
    elif style == 'close_range':
        accuracy = 'wide' if band == 'far' else 'precise'
    if locked or attacker.attack <= 0:
        return band, accuracy, 0, 0
    penalty = 1 if attacker.attack <= 3 else 2
    wide = gap != 0 and accuracy == 'wide'
    prepared_evade = target.equipment.evading and not (style == 'close_range' and band == 'near')
    passive_evade = gap != 0 and accuracy != 'precise' and target.combat_profile['maneuver'] == 'high'
    return band, accuracy, penalty if wide else 0, penalty if prepared_evade or passive_evade else 0
