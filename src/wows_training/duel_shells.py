"""Resolve the active shot's ammunition with public, replayable board state."""

from dataclasses import dataclass, replace
from math import cos, radians

from .duel_armor_metadata import ARMOR_PROFILES
from .duel_shell_metadata import SHELL_PROFILES
from . import duel_weapon_modes as weapon_modes


_PRIORITY = ('AP', 'HE', 'SAP')
_LIGHT_HULLS = ('DD', 'SS')
_HEAVY_CALIBER = 280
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

    def evidence(self):
        return dict(armor_zone=self.armor_zone, armor_mm=self.armor_mm, armor_effective_mm=self.armor_effective_mm,
                    penetration_mm=self.penetration_mm, angle_deg=self.angle_deg, armor_verified=self.armor_verified,
                    armor_outcome=self.armor_outcome, penetration_estimated=self.penetration_estimated,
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
    return {key: data.get(key) for key in ('bow_mm', 'midsection_mm', 'side_mm', 'citadel_mm')}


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
    if heavy and lightly_armored:
        return base - 1, 'ap_overpen' if shell == 'AP' else 'sap_overpen'
    if shell == 'SAP' and heavy and ship_class in ('CA', 'BB'):
        return base + 1, 'sap_deep_penetration'
    if shell == 'SAP' and (lightly_armored or ship_class == 'CA' and not armored):
        return base + 1, 'sap_penetration'
    return base, None


def _ricochets(ammo, angle):
    start, always = ammo.get('ricochet_start_deg'), ammo.get('ricochet_always_deg')
    # Use the midpoint of the native probability interval, independent of RNG or seat.
    return start is not None and always is not None and angle >= (start + always) / 2


def _overmatches(caliber, plate):
    # 14.3 = 143/10. The exact equality is not an overmatch.
    return caliber is not None and caliber * 10 > plate * 143


def _ap(base, target, ammo, caliber, gap, core, impact, penetration_factor):
    band = _RANGE_BANDS[gap]
    pen = ammo.get('penetration_by_band_mm', {}).get(band)
    if pen is None or ammo.get('ricochet_start_deg') is None or ammo.get('ricochet_always_deg') is None:
        return impact
    pen = round(pen * penetration_factor, 1)
    angle, plate = impact.angle_deg, impact.armor_mm
    normalized = max(0, angle - (ammo.get('normalization_deg') or 0))
    incidence = cos(radians(normalized))
    effective = plate / incidence
    overmatch = _overmatches(caliber, plate)
    impact = replace(impact, penetration_mm=pen, armor_effective_mm=round(effective, 1), armor_verified=True,
                     penetration_estimated=ammo.get('penetration_source') != 'gameparams', overmatch=overmatch)
    if not overmatch and _ricochets(ammo, angle):
        return replace(impact, points=0, effect='ap_ricochet', armor_outcome='ricochet')
    if not overmatch and pen < effective:
        return replace(impact, points=0, effect='ap_shatter', armor_outcome='shatter')
    if (gap >= 2 and not target.guard and core is not None and target.spec.ship_class not in _LIGHT_HULLS
            and pen >= max(plate, core) / incidence):
        return replace(impact, points=base+2, effect='ap_citadel', armor_zone='citadel', armor_mm=core,
                       armor_effective_mm=round(max(plate, core) / incidence, 1), armor_outcome='citadel')
    threshold = ammo.get('fuse_threshold_mm')
    if (target.spec.ship_class in _LIGHT_HULLS and caliber is not None and caliber >= _HEAVY_CALIBER
            and (threshold is None or effective < threshold)):
        return replace(impact, points=max(1, base-1), effect='ap_overpen', armor_outcome='overpen')
    return replace(impact, points=base, effect='ap_overmatch' if overmatch else 'ap_penetration',
                   armor_outcome='penetration')


def salvo(attacker, target, shell, *, gap=0, sustained_bonus=0, penetration_factor=1):
    """Plan shell/plate interaction before aim, reactions and the card's passive defenses."""
    base = attacker.salvo_power + sustained_bonus
    if shell is None or base <= 0:
        return Salvo(base)
    _, caliber = profile(attacker.spec.ship_id)
    ammo = ARMOR_PROFILES.get(str(attacker.spec.ship_id), {}).get('ammo', {}).get(shell, {})
    ammo = weapon_modes.shell_for(attacker, shell, ammo)
    damage_bonus = weapon_modes.damage_bonus(ammo)
    base = max(1, base + damage_bonus)
    mode_details = dict(projectile_id=ammo.get('id'), alternate_mode=weapon_modes.active(attacker) is not None,
                        weapon_damage_bonus=damage_bonus,
                        weapon_fire_limited=weapon_modes.fire_requires_followup(ammo) and not sustained_bonus)
    if target is None:
        return Salvo(base, **mode_details)
    caliber = ammo.get('caliber_mm') or caliber
    points, effect = _fallback(base, target, shell, caliber, bool(gap))
    zone, angle = _ARMOR_ZONES[gap], _ANGLES_FROM_NORMAL[gap]
    armor = armor_profile(target.spec.ship_id)
    plate = armor[zone + '_mm']
    impact = Salvo(points, effect, armor_zone=zone, armor_mm=plate, angle_deg=angle,
                   armor_outcome='fallback', **mode_details)
    if plate is None or not ammo:
        return impact
    if shell == 'AP':
        return _ap(base, target, ammo, caliber, gap, armor['citadel_mm'], impact, penetration_factor)
    pen = ammo.get('penetration_mm')
    if pen is None:
        return impact
    overmatch = shell == 'SAP' and _overmatches(caliber, plate)
    impact = replace(impact, armor_verified=True, armor_effective_mm=plate, penetration_mm=pen,
                     fire_chance=ammo.get('fire_chance'), overmatch=overmatch)
    if shell == 'SAP' and not overmatch and _ricochets(ammo, angle):
        return replace(impact, points=0, effect='sap_ricochet', armor_outcome='ricochet')
    if pen < plate:
        return replace(impact, points=0, effect='he_shatter' if shell == 'HE' else 'sap_shatter', armor_outcome='shatter')
    if overmatch and effect != 'sap_overpen':
        effect = 'sap_overmatch'
    return replace(impact, effect=effect or 'sap_penetration', armor_outcome='penetration')


def can_ignite(target, shell, damage, impact):
    if shell != 'HE' or target is None or target.burn_turns or damage >= target.hp or impact.weapon_fire_limited:
        return False
    if impact.armor_outcome == 'shatter':
        return bool(impact.fire_chance and impact.fire_chance > 0)
    return damage > 0 and (impact.fire_chance is None or impact.fire_chance > 0)
