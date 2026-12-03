"""Read working time, cloud lifetime and radius for fitted surface smoke generators."""
import argparse
import json
from pathlib import Path
import sys

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_duel_shell_metadata import ROOT, ROSTER, VERSION, write

sys.path.insert(0, str(ROOT / 'src'))
from wows_training.duel_fleet_catalog import duel_smoke_variant


def generate(game):
    hulls = json.loads(ROSTER.read_bytes())
    raw, origin = PinnedResources(game, VERSION.rsplit('.', 1)[1]).read('content/GameParams.data')
    tables, provenance = load_gameparams(raw)
    params = tables['ASIA']
    ships = {}
    for entity in params.values():
        ship = fields(entity)
        hull = hulls.get(ship.get('index'))
        if not hull or hull['ship_id'] != str(ship.get('id')):
            continue
        record = {}
        for slot in fields(ship.get('ShipAbilities')).values():
            for key, variant in fields(slot).get('abils', ()):
                definition = fields(fields(params[key]).get(variant))
                if (definition.get('consumableType') != 'smokeGenerator' or definition.get('isFake') or
                        definition.get('lifeCycleType') == 1 or
                        variant != hull['native_abilities'].get('smokeGenerator')):
                    continue
                kind = duel_smoke_variant(definition.get('titleIDs'), variant)
                logic = fields(definition['logic'])
                linger, working, radius = logic['lifeTime'], definition['workTime'], logic['radius']
                if min(linger, working, radius) <= 0:
                    raise ValueError(f'Invalid native smoke duration or radius: {key}/{variant}')
                record[kind] = dict(ability=key, variant=variant, working_s=working, linger_s=linger,
                                    radius_km=round(radius * .03, 3),
                                    duration_s=working if kind in ('fuel_smoke','creeping_smoke') else linger)
        ships[hull['ship_id']] = record
    if len(ships) != len(hulls) or not origin['crc_verified']:
        raise ValueError('Smoke metadata does not match the playable roster')
    return dict(build=VERSION, region='ASIA', gameparams_sha256=provenance['source_sha256'],
                idx_sha256=origin['idx_sha256'], ships=ships)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=ROSTER.with_name('duel_smoke_metadata.json'))
    args = parser.parse_args()
    result = generate(args.game)
    write(result, args.output)
    print('Fitted smoke generators:', sum(map(len, result['ships'].values())))
