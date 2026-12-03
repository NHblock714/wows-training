"""Resolve the active shot's ammunition with public, replayable board state."""

from dataclasses import dataclass, replace
from math import cos, radians

from .duel_armor_metadata import ARMOR_PROFILES
from .duel_shell_metadata import SHELL_PROFILES
from . import duel_weapon_modes as weapon_modes


_PRIORITY = ('AP', 'HE', 'SAP')
_LIGHT_HULLS = ('DD', 'SS')
_HEAVY_CALIBER = 280
_DD_OVERPEN_CALIBER = 380
_GUARDED_ANGLES = (85, 75, 52, 25)
_ANGLES_FROM_NORMAL = (60, 40, 20, 0)
_ARMOR_ZONES = ('bow', 'midsection', 'side', 'side')
_RANGE_BANDS = ('near', 'mid', 'far', 'far')


@dataclass(frozen=True)
class Salvo:
    points: int
    effect: str | None = None
    armor_zone: str | None = None
    armor_mm: float | None = None
    armor_effective_mm: float | None = None
    penetration_mm: float | None = None
    angle_deg: int | None = None
    armor_verified: bool = False
    armor_outcome: str | None = None
    penetration_estimated: bool = False
    fire_chance: float | None = None
    overmatch: bool = False
    projectile_id: str | None = None
    alternate_mode: bool = False
    weapon_damage_bonus: int = 0
    weapon_fire_limited: bool = False
    ricochet_chance: float = 0.
    ricochet_start_deg: float | None = None
    ricochet_always_deg: float | None = None
    primary_zone: str | None = None

    def resolve(self, shell, rng):
        if 0 < self.ricochet_chance < 1 and rng.random() < self.ricochet_chance:
            return _bounced(self, shell)
        return self

    def evidence(self):
        return dict(armor_zone=self.armor_zone, armor_mm=self.armor_mm, armor_effective_mm=self.armor_effective_mm,
                    penetration_mm=self.penetration_mm, angle_deg=self.angle_deg, armor_verified=self.armor_verified,
                    armor_outcome=self.armor_outcome, penetration_estimated=self.penetration_estimated,
                    ricochet_chance=self.ricochet_chance, ricochet_start_deg=self.ricochet_start_deg,
                    ricochet_always_deg=self.ricochet_always_deg, primary_zone=self.primary_zone,
                    overmatch=self.overmatch, projectile_id=self.projectile_id, alternate_mode=self.alternate_mode,
                    weapon_damage_bonus=self.weapon_damage_bonus, weapon_fire_limited=self.weapon_fire_limited)


def profile(ship_id, *, alternate=False):
    data = SHELL_PROFILES.get(str(ship_id), {})
    mode = weapon_modes.profile(ship_id)
    available = (mode['alternate_shell_types' if alternate else 'normal_shell_types']
                 if mode else data.get('shell_types', ()))
    return tuple(shell for shell in _PRIORITY if shell in available), data.get('gun_caliber')


def reveals_firing_ship_in_smoke(ship):
    if not getattr(ship.equipment, 'physical_smoke', ''):
        return False
    caliber = SHELL_PROFILES.get(str(ship.spec.ship_id), {}).get('gun_caliber')
    return caliber is not None and caliber >= 380


def armor_profile(ship_id):
    data = ARMOR_PROFILES.get(str(ship_id), {})
    plates = {key: data.get(key) for key in ('bow_mm', 'midsection_mm', 'side_mm', 'citadel_mm', 'superstructure_mm')}
    plates['absent_zones'] = [zone for zone, status in data.get('zone_status', {}).items()
                             if status == 'no_native_compartment']
    return plates


def _fallback(base, target, shell, caliber, cross_lane):
    """Preserve the earlier card rules where the native armor/ammo evidence is incomplete."""
    if shell == 'HE':
        return max(1, base - 1), 'he_blast'
    heavy = caliber is not None and caliber >= _HEAVY_CALIBER
    ship_class = target.spec.ship_class
    lightly_armored = ship_class in _LIGHT_HULLS
    armored = 'armor' in target.equipment.traits
    if shell == 'AP' and heavy and cross_lane and not target.guard and (
            ship_class in ('BB', 'CV') or ship_class == 'CA' and armored):
        return base + 2, 'ap_citadel'
    if ship_class == 'DD' and caliber and caliber >= _DD_OVERPEN_CALIBER:
        return _overpen_damage(base), 'ap_overpen' if shell == 'AP' else 'sap_overpen'
    if shell == 'AP' and heavy and ship_class == 'SS':
        return max(1, base - 1), 'ap_overpen'
    if shell == 'SAP' and heavy and ship_class in ('CA', 'BB'):
        return base + 1, 'sap_deep_penetration'
    if shell == 'SAP' and (lightly_armored or ship_class == 'CA' and not armored):
        return base + 1, 'sap_penetration'
    return base, None


def _overpen_damage(points):
    # Card points represent a penetrating salvo. Overpenetrations earn one third, rounded up.
    return max(1, (points + 2) // 3)


def _bounce_chance(angle, start, always):
    if start is None or always is None or always < start:
        return 0.
    if angle >= always:
        return 1.
    if angle <= start:
        return 0.
    return (angle - start) / (always - start)


def _bounced(impact, shell):
    return replace(impact, points=0, effect=shell.lower()+'_ricochet', armor_outcome='ricochet')


def _overmatches(caliber, plate):
    return caliber is not None and caliber * 10 > plate * 143


def _penetration(ammo, shell, gap, distance_km):
    if shell != 'AP':
        return ammo.get('penetration_mm')
    curve = ammo.get('penetration_curve_mm')
    if curve and distance_km is not None:
        if distance_km <= curve[0][0]:
            return curve[0][1]
        for (left, p_left), (right, p_right) in zip(curve, curve[1:]):
            if distance_km <= right:
                return p_left + (p_right - p_left) * (distance_km - left) / (right - left)
        return curve[-1][1]
    return ammo.get('penetration_by_band_mm', {}).get(_RANGE_BANDS[gap])


def _plate_hit(base, target, shell, caliber, ammo, impact, pen, core, *, weak=False):
    plate, angle = impact.armor_mm, impact.angle_deg
    overmatch = shell != 'HE' and _overmatches(caliber, plate)
    incidence = cos(radians(max(0, angle - (ammo.get('normalization_deg') or 0)))) if shell == 'AP' else 1.
    effective = plate / incidence
    start, always = ammo.get('ricochet_start_deg'), ammo.get('ricochet_always_deg')
    chance = 0. if shell == 'HE' or overmatch else _bounce_chance(angle, start, always)
    hit = replace(impact, penetration_mm=round(pen,1), armor_effective_mm=round(effective,1),
                  armor_verified=True, overmatch=overmatch, ricochet_chance=chance,
                  ricochet_start_deg=start if shell != 'HE' else None,
                  ricochet_always_deg=always if shell != 'HE' else None,
                  penetration_estimated=shell=='AP' and ammo.get('penetration_source')!='gameparams')
    if chance == 1:
        return _bounced(hit, shell)
    if pen < effective and not (shell == 'AP' and overmatch):
        return replace(hit, points=0, effect=shell.lower()+'_shatter', armor_outcome='shatter')
    if shell in ('AP','SAP') and target.spec.ship_class == 'DD' and caliber and caliber >= _DD_OVERPEN_CALIBER:
        return replace(hit, points=_overpen_damage(base), effect=shell.lower()+'_overpen', armor_outcome='overpen')
    if (core is not None and not weak and impact.armor_zone == 'side' and not target.guard
            and target.spec.ship_class not in _LIGHT_HULLS and pen >= max(plate, core) / incidence):
        core_points = max(1, base-1) if shell == 'HE' else base
        return replace(hit, points=core_points+2, effect=shell.lower()+'_citadel', armor_outcome='citadel',
                       armor_zone='citadel', armor_mm=core, armor_effective_mm=round(max(plate, core)/incidence,1))
    if shell == 'HE':
        return replace(hit, points=max(1, (base+1)//2) if weak else hit.points, armor_outcome='penetration')
    if shell == 'AP':
        light_target = target.spec.ship_class in _LIGHT_HULLS and caliber and caliber >= _HEAVY_CALIBER
        if (weak or light_target) and effective < (ammo.get('fuse_threshold_mm') or 0):
            return replace(hit, points=_overpen_damage(base), effect='ap_overpen', armor_outcome='overpen')
        points, effect = base, 'ap_overmatch' if overmatch else 'ap_penetration'
    else:
        points, effect = _fallback(base, target, shell, caliber, False)
        effect = 'sap_overmatch' if overmatch else effect or 'sap_penetration'
    if weak:
        points = max(1, (base + 1) // 2)
    return replace(hit, points=points, effect=effect, armor_outcome='penetration')


def salvo(attacker, target, shell, *, gap=0, distance_km=None, sustained_bonus=0, penetration_factor=1, power=None):
    """Plan one on-target salvo; probability is sampled only during authoritative resolution."""
    base = (attacker.salvo_power if power is None else power) + sustained_bonus
    if shell is None or base <= 0:
        return Salvo(base)
    _, caliber = profile(attacker.spec.ship_id)
    ammo = ARMOR_PROFILES.get(str(attacker.spec.ship_id), {}).get('ammo', {}).get(shell, {})
    ammo = weapon_modes.shell_for(attacker, shell, ammo)
    damage_bonus = weapon_modes.damage_bonus(ammo)
    base = max(1, base + damage_bonus)
    impact = Salvo(base, projectile_id=ammo.get('id'), alternate_mode=weapon_modes.active(attacker) is not None,
                   weapon_damage_bonus=damage_bonus, fire_chance=ammo.get('fire_chance'),
                   weapon_fire_limited=weapon_modes.fire_requires_followup(ammo) and not sustained_bonus)
    if target is None:
        return impact
    caliber = ammo.get('caliber_mm') or caliber
    points, effect = _fallback(base, target, shell, caliber, bool(gap))
    zone = _ARMOR_ZONES[gap]
    armor = armor_profile(target.spec.ship_id)
    plate = armor[zone+'_mm']
    impact = replace(impact, points=points, effect=effect, armor_zone=zone, armor_mm=plate,
                     angle_deg=(_GUARDED_ANGLES if target.guard else _ANGLES_FROM_NORMAL)[gap],
                     armor_outcome='overpen' if effect in ('ap_overpen','sap_overpen') else 'fallback')
    pen = _penetration(ammo, shell, gap, distance_km)
    if plate is None or pen is None:
        return impact
    if shell == 'AP':
        pen *= penetration_factor
    primary = _plate_hit(base, target, shell, caliber, ammo, impact, pen, armor['citadel_mm'])
    # A card facing a resistant belt shifts its aim toward an exposed upper plate.
    # Never turn a bow-on shot into a broadside, or award a citadel on a redirected shot.
    if zone == 'bow' or (primary.points > 0 and 1-primary.ricochet_chance >= .35):
        return primary
    alternatives = ('midsection','superstructure') if zone == 'side' else ('superstructure',)
    best = primary
    for secondary in alternatives:
        thickness = armor[secondary+'_mm']
        if thickness is None or thickness >= plate:
            continue
        aim = replace(impact, armor_zone=secondary, armor_mm=thickness, primary_zone=zone)
        candidate = _plate_hit(base, target, shell, caliber, ammo, aim, pen, None, weak=True)
        if candidate.points*(1-candidate.ricochet_chance) > best.points*(1-best.ricochet_chance):
            best = candidate
    return best


def incendiary(shell, impact):
    if shell != 'HE' or impact.weapon_fire_limited:
        return False
    if impact.armor_outcome == 'shatter':
        return bool(impact.fire_chance and impact.fire_chance > 0)
    return impact.fire_chance is None or impact.fire_chance > 0


def can_ignite(target, shell, damage, impact):
    return bool(target and not target.burn_turns and damage < target.hp and incendiary(shell, impact)
                and (damage > 0 or impact.armor_outcome == 'shatter'))
