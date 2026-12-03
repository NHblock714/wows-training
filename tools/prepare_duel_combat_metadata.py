"""Extract base hull and main-battery characteristics from the pinned WoWS client."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_duel_shell_metadata import ROOT, ROSTER, VERSION, artillery_component, write


OUTPUT = ROOT / 'src/wows_training/duel_combat_metadata.json'
SHELLS = ROOT / 'src/wows_training/duel_shell_metadata.json'
HULL_FIELDS = {'speed_knots': 'maxSpeed', 'detect_km': 'visibilityFactor',
               'turning_radius_m': 'turningRadius', 'rudder_s': 'rudderTime'}
DISPERSION_FIELDS = ('idealRadius', 'minRadius', 'idealDistance')


def number(value, minimum=0):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= minimum else None


def common_value(values):
    values = set(values)
    return next(iter(values)) if len(values) == 1 else None


def base_hull(ship, upgrades):
    candidates = {(name, component) for name, record in upgrades.items()
                  if record.get('ucType') == '_Hull' and not record.get('prev')
                  for component in fields(record.get('components')).get('hull', ())}
    if len(candidates) != 1:
        raise ValueError(f'Unresolved base hull for {ship.get("index")}')
    return next(iter(candidates))


def horizontal_dispersion_at(record, distance_km):
    geometry = record['dispersion_native']
    maximum = record['main_range_km']
    if geometry is None or maximum is None or not geometry['taperDist'] / 1000 <= distance_km <= maximum:
        return None
    return round(distance_km * record['dispersion_slope_m_per_km'] + record['dispersion_intercept_m'], 3)


def gun_profile(ship, upgrades, shell, params):
    record = dict(main_gun_status=shell['status'], reload_s=None, sigma=None, main_range_km=None,
                  dispersion_10km_m=None, dispersion_15km_m=None, dispersion_slope_m_per_km=None,
                  dispersion_intercept_m=None, dispersion_native=None)
    if shell['status'] != 'verified':
        return record

    candidates = artillery_component(upgrades, '_Artillery') or artillery_component(upgrades, '_Hull')
    unit = shell['artillery_unit']
    component = shell['artillery_component']
    if candidates != {(unit, component)}:
        raise ValueError(f'Base artillery evidence changed for {ship.get("index")}')
    artillery = fields(ship.get(component))
    mounts = [fields(mount) for name, mount in artillery.items() if name.startswith('HP_')
              and 'barrelDiameter' in fields(mount)]
    record.update(artillery_unit=unit, artillery_component=component,
                  reload_s=common_value(number(mount.get('shotDelay'), .01) for mount in mounts),
                  sigma=number(artillery.get('sigmaCount'), .01))
    batteries = {}
    for mount in mounts:
        barrels = mount['numBarrels']
        delay = mount['shotDelay']
        if not number(barrels, 1) or int(barrels) != barrels or not number(delay, .01):
            raise ValueError(f'Incomplete barrel or reload data for {ship["index"]}')
        barrels = int(barrels)
        offered = set()
        for ammo in mount['ammoList']:
            kind = shell['ammunition'][ammo]
            alpha = number(fields(params[ammo]).get('alphaDamage'), 1)
            if alpha is None or kind in offered:
                raise ValueError(f'Ambiguous base ammunition on {ship["index"]}: {ammo}')
            offered.add(kind)
            battery = batteries.setdefault(kind, dict(barrels=0, salvo_alpha=0, dpm=0))
            battery['barrels'] += barrels
            battery['salvo_alpha'] += barrels * alpha
            battery['dpm'] += barrels * alpha * 60 / delay
    for battery in batteries.values():
        battery['dpm'] = round(battery['dpm'], 1)
    record['batteries'] = batteries
    base_range = number(artillery.get('maxDist'), 100)
    controls = {component for entry in upgrades.values() if entry.get('ucType') == '_Suo' and not entry.get('prev')
                for component in fields(entry.get('components')).get('fireControl', ())}
    range_factor = (common_value(number(fields(ship.get(key)).get('maxDistCoef'), .01) for key in controls)
                    if controls else 1)
    if base_range is not None and range_factor is not None:
        record['main_range_km'] = round(base_range * range_factor / 1000, 4)

    curve = common_value(tuple(number(mount.get(key)) for key in DISPERSION_FIELDS) for mount in mounts)
    taper = number(artillery.get('taperDist'))
    if curve is None or None in curve or taper is None:
        return record
    ideal_radius, minimum_radius, ideal_distance = curve
    if ideal_radius < minimum_radius or ideal_distance <= 0:
        return record

    # Port-style horizontal dispersion, beyond the close-range taper. The
    # radii are in game units, the requested distance is in kilometres and
    # the output is in metres. Sigma and vertical dispersion are independent.
    record['dispersion_native'] = {**dict(zip(DISPERSION_FIELDS, curve)), 'taperDist': taper}
    record['dispersion_slope_m_per_km'] = round(1000 * (ideal_radius - minimum_radius) / ideal_distance, 6)
    record['dispersion_intercept_m'] = round(30 * minimum_radius, 6)
    record['dispersion_10km_m'] = horizontal_dispersion_at(record, 10)
    record['dispersion_15km_m'] = horizontal_dispersion_at(record, 15)
    return record


def auxiliary_weapons(ship, upgrades, hull_unit, params):
    components = fields(upgrades[hull_unit].get('components'))
    weapons = {}
    if components.get('pinger'):
        # The base hull can accept several sonars. Use the fitted stock module's reload.
        stock = {name for upgrade in upgrades.values()
                 if upgrade.get('ucType') == '_Sonar' and not upgrade.get('prev')
                 for name in fields(upgrade.get('components')).get('pinger', ())}
        if len(stock) != 1 or not stock.issubset(components['pinger']):
            raise ValueError(f'Unresolved base sonar for {ship.get("index")}')
        name = next(iter(stock))
        delay = number(fields(ship[name]).get('waveReloadTime'), .01)
        if delay is None:
            raise ValueError(f'Missing sonar reload for {ship.get("index")}')
        weapons['sonar_ping'] = dict(component=name, reload_s=delay)
    for name in components.get('atba', ()):
        battery = fields(ship[name])
        delays = [fields(raw)['shotDelay'] for hp, raw in battery.items()
                  if hp.startswith('HP_') and number(fields(raw).get('shotDelay'), .01)]
        if delays and number(battery.get('maxDist'), 1):
            weapons['secondary'] = dict(component=name, range_km=battery['maxDist']/1000, reload_s=max(delays))
    for name in components.get('depthCharges', ()):
        charge = fields(ship[name])
        if number(charge.get('reloadTime'), .01):
            weapons['asw'] = dict(component=name, delivery='ship', range_km=None, reload_s=charge['reloadTime'])
    for name in components.get('airSupport', ()):
        flight = fields(ship[name])
        bombs = (fields(params.get(fields(params.get(plane)).get('bombName'))) for plane in flight.get('ammoList', ()))
        if (any(bomb.get('ammoType') == 'depthcharge' for bomb in bombs) and number(flight.get('maxDist'), 1)
                and number(flight.get('reloadTime'), .01)):
            weapons['asw'] = dict(component=name, delivery='air', range_km=flight['maxDist']/1000,
                                  reload_s=flight['reloadTime'])
    return weapons


def generate(game):
    roster = json.loads(ROSTER.read_text(encoding='utf8'))
    shells = json.loads(SHELLS.read_text(encoding='utf8'))
    encyclopedia = json.loads((ROOT / 'career_data/encyclopedia.json').read_text(encoding='utf8'))
    resources = PinnedResources(game, VERSION.rsplit('.', 1)[1])
    raw, origin = resources.read('content/GameParams.data')
    del resources
    tree, diagnostics = load_gameparams(raw)
    if (diagnostics['source_sha256'] != shells['gameparams_sha256'] or shells['version'] != VERSION
            or origin['crc32'] != shells['crc32'] or not origin['crc_verified']):
        raise ValueError('Combat evidence must match the pinned shell build and GameParams payload')

    ships = {}
    params = tree['ASIA']
    for item in params.values():
        ship = fields(item)
        index = ship.get('index')
        native = roster.get(index)
        if (native is None or str(ship.get('id')) != native['ship_id']
                or fields(ship.get('typeinfo')).get('type') != 'Ship' or ship.get('level') != 10):
            continue
        ship_id = native['ship_id']
        if ship_id in ships:
            raise ValueError(f'Duplicate playable hull: {index} ({ship_id})')
        upgrades = {name: fields(raw) for name, raw in fields(ship.get('ShipUpgradeInfo')).items()}
        hull_unit, hull_component = base_hull(ship, upgrades)
        hull = fields(ship.get(hull_component))
        movement = {label: number(hull.get(key)) for label, key in HULL_FIELDS.items()}
        guns = gun_profile(ship, upgrades, shells['ships'][ship_id], params)
        auxiliary = auxiliary_weapons(ship, upgrades, hull_unit, tree['ASIA'])
        ships[ship_id] = dict(ship_index=index, hull_unit=hull_unit, hull_component=hull_component,
                              **movement, **guns, auxiliary_weapons=auxiliary)

    if set(ships) != {row['ship_id'] for row in roster.values()}:
        raise ValueError('Combat evidence does not match the playable Tier X roster')

    validation, battery_checks = Counter(), Counter()
    for ship_id, record in ships.items():
        profile = encyclopedia.get(ship_id, {}).get('default_profile') or {}
        public_gun = profile.get('artillery') or {}
        gun_rate = public_gun.get('gun_rate')
        slots = (public_gun.get('slots') or {}).values()
        public_barrels = sum(slot['guns'] * slot['barrels'] for slot in slots)
        for shell_type, battery in record.get('batteries', {}).items():
            ammo = (public_gun.get('shells') or {}).get(shell_type)
            if not ammo or not public_barrels or not gun_rate:
                continue
            battery_checks['comparable'] += 1
            # The public encyclopedia rounds gun_rate to one decimal and truncates shot_delay.
            battery_checks['matched'] += (public_barrels == battery['barrels']
                                          and public_barrels * ammo['damage'] == battery['salvo_alpha']
                                          and abs(gun_rate - 60 / record['reload_s']) <= .050001)
        public_range = number(public_gun.get('distance'))
        public_dispersion = number(public_gun.get('max_dispersion'))
        native_range = record['main_range_km']
        if None in (native_range, public_range, public_dispersion) or abs(public_range - native_range) > .06:
            continue
        predicted = horizontal_dispersion_at(record, native_range)
        if predicted is not None:
            validation['comparable'] += 1
            validation['within_1m'] += abs(predicted - public_dispersion) <= 1
    coverage = {'total': len(ships), **{key: sum(row[key] is not None for row in ships.values())
                for key in (*HULL_FIELDS, 'reload_s', 'sigma', 'dispersion_10km_m', 'dispersion_15km_m')}}
    return {'version': VERSION, 'region': 'ASIA', 'virtual_path': origin['virtual_path'],
            'gameparams_sha256': diagnostics['source_sha256'], 'idx_sha256': origin['idx_sha256'],
            'crc32': origin['crc32'], 'coverage': coverage, 'dispersion_port_validation': dict(validation),
            'battery_port_validation': dict(battery_checks), 'ships': ships}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', required=True, type=Path)
    parser.add_argument('--output', default=OUTPUT, type=Path)
    args = parser.parse_args()
    document = generate(args.game.resolve())
    write(document, args.output)
    print(json.dumps({'coverage': document['coverage'], 'dispersion_port_validation': document['dispersion_port_validation']}))
