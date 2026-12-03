"""Extract the base main-battery ammunition of every playable Tier X hull."""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams


ROOT = Path(__file__).resolve().parents[1]
ROSTER = ROOT / 'src/wows_training/duel_hull_metadata.json'
OUTPUT = ROOT / 'src/wows_training/duel_shell_metadata.json'
VERSION = '15.11.0.13699633'
SHELL_TYPES = {'HE': 'HE', 'AP': 'AP', 'CS': 'SAP', 'SAP': 'SAP'}
SHELL_ORDER = ('HE', 'AP', 'SAP')


def artillery_component(upgrades, group):
    """Find the artillery component at the root of this module's upgrade graph."""
    return {(unit, component) for unit, record in upgrades.items()
            if record.get('ucType') == group and not record.get('prev')
            for component in fields(record.get('components')).get('artillery', ())}


def profile(ship, params):
    upgrades = {name: fields(raw) for name, raw in fields(ship.get('ShipUpgradeInfo')).items()}
    candidates = artillery_component(upgrades, '_Artillery') or artillery_component(upgrades, '_Hull')
    record = dict(shell_types=[], gun_caliber=None, status='unavailable')
    if not candidates:
        if not any(fields(unit.get('components')).get('artillery') for unit in upgrades.values()):
            return {**record, 'status': 'not_fitted'}
        return {**record, 'reason': 'no_base_artillery_component'}
    if len(candidates) > 1:
        return {**record, 'reason': 'ambiguous_base_artillery_component'}
    unit, component = next(iter(candidates))
    record.update(artillery_unit=unit, artillery_component=component)

    artillery = fields(ship.get(component))
    mounts = [fields(mount) for name, mount in artillery.items() if name.startswith('HP_')
              and 'barrelDiameter' in fields(mount)]
    if not mounts:
        return {**record, 'reason': 'no_main_gun_mounts'}

    calibers = [mount['barrelDiameter'] for mount in mounts]
    if not all(type(value) in (int, float) and math.isfinite(value) and 0 < value < 1 for value in calibers):
        return {**record, 'reason': 'invalid_main_gun_caliber'}
    if len(set(calibers)) != 1:
        return {**record, 'reason': 'ambiguous_main_gun_caliber'}

    if not all(mount.get('ammoList') for mount in mounts):
        return {**record, 'reason': 'missing_main_gun_ammunition'}
    ammo_ids = {ammo for mount in mounts for ammo in mount['ammoList']}
    # This ammunition is carried by the main battery's selectable firing mode.
    # The separate secondary-battery component (atba) never participates.
    mode = fields(artillery.get('SwitchableModeArtilleryModule'))
    ammo_ids.update(mode.get('secondaryAmmoList') or ())
    ammunition = {ammo: SHELL_TYPES.get(fields(params.get(ammo)).get('ammoType')) for ammo in sorted(ammo_ids)}
    if None in ammunition.values():
        return {**record, 'reason': 'unrecognized_main_gun_ammunition'}
    return {**record, 'status': 'verified', 'gun_caliber': round(calibers[0] * 1000, 3),
            'shell_types': [kind for kind in SHELL_ORDER if kind in ammunition.values()],
            'ammunition': ammunition}


def generate(game):
    roster = json.loads(ROSTER.read_text(encoding='utf8'))
    build = json.loads((ROOT / 'ordinary_profiles' / f'ship_builds-{VERSION}.json').read_text(encoding='utf8'))
    resources = PinnedResources(game, VERSION.rsplit('.', 1)[1])
    raw, origin = resources.read('content/GameParams.data')
    del resources
    tree, diagnostics = load_gameparams(raw)
    if (diagnostics['source_sha256'] != build['gameparams_sha256']
            or origin['idx_sha256'] != build['resource_index_sha256']):
        raise ValueError('Main-gun evidence must match the pinned hull build and resource index')

    params = tree['ASIA']
    ships = {}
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
        ships[ship_id] = {'ship_index': index, **profile(ship, params)}

    if set(ships) != {row['ship_id'] for row in roster.values()}:
        raise ValueError('Main-gun evidence does not match the playable Tier X roster')
    counts = Counter(row['status'] for row in ships.values())
    coverage = {'total': len(ships), **{k: counts[k] for k in ('verified', 'not_fitted', 'unavailable')},
                'unavailable_ship_ids': sorted(key for key, row in ships.items() if row['status'] == 'unavailable')}
    return {'version': VERSION, 'region': 'ASIA', 'virtual_path': origin['virtual_path'],
            'gameparams_sha256': diagnostics['source_sha256'], 'idx_sha256': origin['idx_sha256'],
            'crc32': origin['crc32'], 'coverage': coverage, 'ships': ships}


def write(document, path):
    header = {key: value for key, value in document.items() if key != 'ships'}
    rows = ',\n'.join(f'  {json.dumps(key)}: {json.dumps(row, ensure_ascii=False, separators=(",", ":"))}'
                      for key, row in sorted(document['ships'].items()))
    path.write_text(json.dumps(header, ensure_ascii=False)[:-1] + ',\n"ships": {\n' + rows + '\n}}\n',
                    encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', required=True, type=Path)
    parser.add_argument('--output', default=OUTPUT, type=Path)
    args = parser.parse_args()
    document = generate(args.game.resolve())
    write(document, args.output)
    print(json.dumps(document['coverage']))
    for key in document['coverage']['unavailable_ship_ids']:
        row = document['ships'][key]
        print(f'Unverified {row["ship_index"]} ({key}): {row["reason"]}')
