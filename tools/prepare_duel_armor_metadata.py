"""Extract fitted WoWS armor plate and projectile evidence for the Tier X roster."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from struct import error as StructError

from duel_armor_ballistics import BAND_RANGES_KM, ap_trajectory_estimate
from duel_armor_geometry import MATERIAL_TABLE_RVA, ZONE_MATERIALS, armor_materials, hull_geometry, representative_plates
from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_duel_combat_metadata import base_hull, number
from prepare_duel_shell_metadata import ROOT, ROSTER, VERSION, write


PACKAGE = ROOT / 'src/wows_training'
OUTPUT = PACKAGE / 'duel_armor_metadata.json'
AMMO_FIELDS = {
    'caliber_mm': 'bulletDiametr', 'muzzle_velocity_ms': 'bulletSpeed', 'mass_kg': 'bulletMass',
    'air_drag': 'bulletAirDrag', 'krupp': 'bulletKrupp', 'fuse_threshold_mm': 'bulletDetonatorThreshold',
    'fuse_s': 'bulletDetonator', 'normalization_deg': 'bulletCapNormalizeMaxAngle',
    'ricochet_start_deg': 'bulletRicochetAt', 'ricochet_always_deg': 'bulletAlwaysRicochetAt',
    'alpha_damage': 'alphaDamage',
}


def spotter_range_factor(ship, params):
    factor = 1.
    for slot in fields(ship.get('ShipAbilities')).values():
        for key, variant in fields(slot).get('abils', ()):
            ability = fields(fields(params.get(key)).get(variant))
            if ability.get('consumableType') == 'scout' and not ability.get('isFake'):
                factor = max(factor, number(fields(ability.get('logic')).get('artilleryDistCoeff')) or 1.)
    return factor


def projectile(ammo_id, params, kind, maximum_range, *, ap_krupp_multiplier=1, scout_range_factor=1):
    ammo = fields(params.get(ammo_id))
    expected = {'AP': ('AP',), 'HE': ('HE',), 'SAP': ('CS', 'SAP')}
    if ammo.get('ammoType') not in expected[kind]:
        raise ValueError(f'Ammunition identity mismatch: {ammo_id} should be {kind}')
    result = {'id': ammo_id, **{key: number(ammo.get(native)) for key, native in AMMO_FIELDS.items()}}
    if result['caliber_mm'] is not None:
        result['caliber_mm'] = round(result['caliber_mm'] * 1000, 3)
    if kind == 'HE':
        result['fire_chance'] = number(ammo.get('burnProb'))
    if kind != 'AP':
        penetration = number(ammo.get('alphaPiercingHE' if kind == 'HE' else 'alphaPiercingCS'), .01)
        result.update(penetration_mm=penetration, penetration_source='gameparams' if penetration is not None else 'unavailable')
        return result

    motion = [result[key] for key in ('muzzle_velocity_ms', 'air_drag', 'caliber_mm', 'mass_kg', 'krupp')]
    if motion[-1] is not None and ap_krupp_multiplier != 1:
        result['krupp_multiplier'] = ap_krupp_multiplier
        motion[-1] *= ap_krupp_multiplier
    distances = {}
    estimates = {}
    curve = []
    if maximum_range and all(value is not None and value > 0 for value in motion):
        # Include the last partial interval so two shots beyond 15 km can
        # still use different penetration values up to this mount's range.
        extended_range = round(maximum_range * scout_range_factor, 5)
        curve_ranges = {i * 2.5 for i in range(int(extended_range / 2.5) + 1)}
        curve_ranges.update((round(maximum_range, 5), extended_range))
        for distance in sorted(curve_ranges):
            sample = ap_trajectory_estimate(*motion, distance)
            if sample is not None:
                curve.append([round(distance, 5), sample[0]])
        for band, reference in BAND_RANGES_KM.items():
            distance = min(reference, maximum_range)
            sample = ap_trajectory_estimate(*motion, distance)
            if sample is not None:
                distances[band] = distance
                estimates[band] = sample[0]
    return {**result, 'penetration_source': 'trajectory_estimate' if estimates else 'unavailable',
            'penetration_by_band_mm': estimates, 'penetration_range_km': distances,
            'penetration_curve_mm': curve}


def ammo_profile(ship, shells, params, combat):
    ammunition = shells.get('ammunition', {})
    art = fields(ship.get(shells.get('artillery_component', '')))
    mounts = [fields(art[k]) for k in sorted(art) if k.startswith('HP_') and 'barrelDiameter' in fields(art[k])]
    order = tuple(dict.fromkeys(ammo for mount in mounts for ammo in mount.get('ammoList', ())))
    # Normally one projectile per type. If a special mode has another shell
    # of the same type, the card's baseline follows its normal fitted mount.
    preferred = (*order, *(key for key in ammunition if key not in order))
    ammo = {}
    scout_factor = spotter_range_factor(ship, params)
    for kind in shells['shell_types']:
        choices = [ammo_id for ammo_id in preferred if ammunition.get(ammo_id) == kind]
        record = projectile(choices[0], params, kind, combat['main_range_km'], scout_range_factor=scout_factor)
        if len(choices) > 1:
            record['variant_ids'] = choices[1:]
        ammo[kind] = record
    return ammo


def generate(game):
    roster = json.loads(ROSTER.read_text(encoding='utf8'))
    shells = json.loads((PACKAGE / 'duel_shell_metadata.json').read_text(encoding='utf8'))
    combat = json.loads((PACKAGE / 'duel_combat_metadata.json').read_text(encoding='utf8'))
    resources = PinnedResources(game, VERSION.rsplit('.', 1)[1])
    raw, origin = resources.read('content/GameParams.data')
    tree, diagnostics = load_gameparams(raw)
    if (not origin['crc_verified'] or not all(source['version'] == VERSION
             and source['gameparams_sha256'] == diagnostics['source_sha256']
             and source['idx_sha256'] == origin['idx_sha256'] for source in (shells, combat))):
        raise ValueError('Armor evidence must match the pinned shell and combat build')
    materials, executable_hash = armor_materials(resources.build_root / 'bin64/WorldOfWarships64.exe')

    params = tree['ASIA']
    geometries, geometry_sources, geometry_errors, ships = {}, {}, {}, {}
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
        unit, component = base_hull(ship, upgrades)
        hull = fields(ship.get(component))
        model = hull.get('model')
        if model not in geometries:
            try:
                areas, sources = hull_geometry(resources, model)
            except (OSError, ValueError, StructError) as error:
                areas, sources = {}, {}
                geometry_errors[model] = str(error)
            geometries[model] = areas
            geometry_sources[model] = sources
        thicknesses = {key: value for key, value in fields(hull.get('armor')).items()
                       if type(key) is int and number(value, .01) is not None}
        if any((key & 255) >= len(materials) for key in thicknesses):
            raise ValueError(f'Unknown armor material in {index}')
        plates = representative_plates(materials, thicknesses, geometries[model])
        if native['ship_class'] in ('DD', 'SS'):
            # A plate name in these meshes does not create a citadel hit location.
            plates.pop('citadel', None)
        armor = {f'{zone}_mm': plates.get(zone, {}).get('mm') for zone in ZONE_MATERIALS}
        direct_count = sum(item['basis'] == 'gameparams_named_section' for item in plates.values())
        source = 'native_geometry' if plates else 'unavailable'
        if direct_count:
            source = 'native_gameparams' if direct_count == len(plates) else 'native_geometry_and_gameparams'
        row = dict(ship_index=index, hull_unit=unit, hull_component=component, model=model,
                   armor_source=source, plates=plates, **armor,
                   ammo=ammo_profile(ship, shells['ships'][ship_id], params, combat['ships'][ship_id]))
        zone_status = {}
        for zone in ZONE_MATERIALS:
            if zone in plates:
                zone_status[zone] = plates[zone]['basis']
            elif zone == 'citadel' and native['ship_class'] in ('DD', 'SS'):
                zone_status[zone] = 'not_applicable'
            elif zone == 'citadel' and not (fields(hull.get('Cit')) or fields(hull.get('OCit'))):
                zone_status[zone] = 'no_native_compartment'
            elif zone == 'superstructure' and not fields(hull.get('SS')):
                zone_status[zone] = 'no_native_compartment'
            else:
                zone_status[zone] = 'unverified'
        row['zone_status'] = zone_status
        if not plates:
            row['armor_reason'] = ('unreadable_geometry' if model in geometry_errors else
                                   'no_matching_native_plates' if geometries[model] else 'no_hull_armor_geometry')
        ships[ship_id] = row

    if set(ships) != {row['ship_id'] for row in roster.values()}:
        raise ValueError('Armor evidence does not match the playable Tier X roster')
    counts = Counter(key for row in ships.values() for key in row['ammo'])
    coverage = {'total': len(ships), **{zone: sum(row[f'{zone}_mm'] is not None for row in ships.values())
                for zone in ZONE_MATERIALS}, 'ammo': dict(counts),
                'AP_all_bands': sum(len(row['ammo'].get('AP', {}).get('penetration_by_band_mm', ())) == 3 for row in ships.values())}
    coverage['zone_status'] = {zone: dict(sorted(Counter(row['zone_status'][zone] for row in ships.values()).items()))
                               for zone in ZONE_MATERIALS}
    sources = dict(sorted((path, digest) for entries in geometry_sources.values() for path, digest in entries.items()))
    methods = {'plates': 'Bow uses named forward side plates. Midsection prefers a separate above-water casemate or structural '
                         'side plate, then a native plate that extends above the waterline. '
                         'Side uses waterline lateral belts, preferring the upper plate when layers share the waterline. '
                         'Without a named lateral core plate, a waterline belt is eligible if both ends coincide with the core bulkheads. '
                         'Combined citadel side, incline and bulge materials can identify its lateral boundary behind the outer shell. '
                         'Missing mesh candidates use the corresponding named material in this hull GameParams, with its '
                         'source and positive layer candidates retained separately. DD and SS have no citadel hit location.',
               'superstructure': 'Largest verified above-water side projection of named SS_Side, SideSS or Dual_SS_SS_Side plating.',
               'ap': 'Game-model estimates from native ammunition at 2.5 km intervals, including zero, fitted maximum range '
                     'and the range of fitted spotter aircraft where present. '
                     'Stored as [distance_km, penetration_mm] for interpolation. Legacy bands sample the same model.',
               'he_sap': 'Native GameParams penetration for the first mounted projectile of each type.'}
    return {'version': VERSION, 'region': 'ASIA', 'virtual_path': origin['virtual_path'],
            'gameparams_sha256': diagnostics['source_sha256'], 'idx_sha256': origin['idx_sha256'],
            'crc32': origin['crc32'], 'material_table_rva': hex(MATERIAL_TABLE_RVA), 'executable_sha256': executable_hash,
            'geometry_sha256': sources, 'ap_reference_bands_km': BAND_RANGES_KM, 'coverage': coverage, 'methods': methods,
            'ships': ships}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', required=True, type=Path)
    parser.add_argument('--output', default=OUTPUT, type=Path)
    args = parser.parse_args()
    result = generate(args.game.resolve())
    write(result, args.output)
    print(json.dumps(result['coverage']))
