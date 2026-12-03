"""Audit initial consumable preparation independently of its reuse and deployment delays."""
import argparse
import json
from collections import Counter
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_duel_shell_metadata import ROOT, ROSTER, VERSION, write


PACKAGE = ROOT / 'src/wows_training'
DELAYED_ACTIONS = {
    'rls': 'radar', 'submarineLocator': 'sub_surveillance',
    'tacticalBuffGunBoost': 'support_main', 'tacticalBuffAuxBoost': 'support_auxiliary',
    'tacticalBuffHealConsumableReload': 'support_repair',
}


def generate(game):
    roster = json.loads(ROSTER.read_text(encoding='utf8'))
    air = json.loads((PACKAGE / 'duel_squadron_metadata.json').read_text(encoding='utf8'))
    pinned = json.loads((PACKAGE / 'duel_sensor_metadata.json').read_text(encoding='utf8'))
    resources = PinnedResources(game, VERSION.rsplit('.', 1)[1])
    raw, origin = resources.read('content/GameParams.data')
    del resources
    tables, diagnostics = load_gameparams(raw)
    if (diagnostics['source_sha256'] != air['gameparams_sha256'] or
            diagnostics['source_sha256'] != pinned['gameparams_sha256'] or
            origin['idx_sha256'] != pinned['idx_sha256'] or not origin['crc_verified']):
        raise ValueError('Initial preparation must use the same pinned build as the playable roster')
    params, ships, coverage = tables['ASIA'], {}, Counter()
    seen = set()

    def read(name, variant, scope):
        definition = fields(fields(params[name]).get(variant))
        if not definition.get('consumableType') or definition.get('isFake'):
            return None
        delay = definition['preparationTime']
        if type(delay) not in (int, float) or not 0 <= delay <= 1200:
            raise ValueError(f'Invalid preparationTime for {name}/{variant}')
        coverage[f'{scope}_choices'] += 1
        if delay > 0:
            coverage[f'{scope}_delayed'] += 1
            return dict(id=name, variant=variant, type=definition['consumableType'], seconds=delay)
        return None

    for item in params.values():
        ship = fields(item)
        hull = roster.get(ship.get('index'))
        sid = str(ship.get('id'))
        if not hull or sid != hull['ship_id']:
            continue
        seen.add(sid)
        for raw_slot in fields(ship.get('ShipAbilities')).values():
            for name, variant in fields(raw_slot).get('abils', ()):
                record = read(name, variant, 'hull')
                if record and hull['native_abilities'].get(record['type']) == variant:
                    key = DELAYED_ACTIONS[record['type']]
                    ships.setdefault(sid, {})[key] = record
    if len(seen) != len(roster):
        raise ValueError('Incomplete playable ship coverage')
    for aircraft in air['ships'].values():
        for plane in aircraft:
            for slot in plane['slots']:
                for item in slot['choices']:
                    if read(item['id'], item['variant'], 'squadron'):
                        raise ValueError('New aircraft preparation found: map the fitted squadron action')
    return dict(build=VERSION, region='ASIA', virtual_path=origin['virtual_path'],
                gameparams_sha256=diagnostics['source_sha256'], idx_sha256=origin['idx_sha256'],
                crc32=origin['crc32'], native_field='preparationTime',
                coverage=dict(ships=len(seen), delayed_ships=len(ships), squadron_delayed=0, **coverage), ships=ships)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=PACKAGE/'duel_consumable_startup.json')
    args = parser.parse_args()
    result = generate(args.game)
    write(result, args.output)
    print(result['coverage'])
