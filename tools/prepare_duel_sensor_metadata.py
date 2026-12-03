"""Extract the fitted radar, hydroacoustic search and damage control attributes."""
import argparse
import json
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_duel_shell_metadata import ROOT, ROSTER, VERSION, write


PACKAGE = ROOT / 'src/wows_training'
ACTIONS = {'rls': 'radar', 'sonar': 'hydro', 'crashCrew': 'hull_dcp'}


def generate(game):
    roster = json.loads(ROSTER.read_text(encoding='utf8'))
    expected = json.loads((PACKAGE / 'duel_combat_metadata.json').read_text(encoding='utf8'))
    resources = PinnedResources(game, VERSION.rsplit('.', 1)[1])
    raw, origin = resources.read('content/GameParams.data')
    del resources
    tables, diagnostics = load_gameparams(raw)
    if (diagnostics['source_sha256'] != expected['gameparams_sha256'] or
            origin['idx_sha256'] != expected['idx_sha256'] or not origin['crc_verified']):
        raise ValueError('The sensor definitions and the playable roster must use the same build.')
    params = tables['ASIA']
    profiles, ships = {}, {}
    for item in params.values():
        ship = fields(item)
        native = roster.get(ship.get('index'))
        ship_id = str(ship.get('id'))
        if not native or native['ship_id'] != ship_id:
            continue
        fitted = {}
        for slot in fields(ship.get('ShipAbilities')).values():
            for name, variant in fields(slot).get('abils', ()):
                definition = fields(fields(params[name]).get(variant))
                kind = definition.get('consumableType')
                if kind not in ACTIONS or native['native_abilities'].get(kind) != variant:
                    continue
                ref = f'{name}/{variant}'
                fitted[ACTIONS[kind]] = ref
                logic = fields(definition.get('logic'))
                record = dict(charges=definition['numConsumables'], cooldown_s=definition['reloadTime'],
                              duration_s=definition['workTime'])
                for key, label in (('distShip','ship_range_km'),('distTorpedo','torpedo_range_km')):
                    if key in logic:
                        record[label] = round(logic[key]*.03, 3)
                deep = fields(logic.get('targetBuoyancyDistances')).get('DEEP_WATER_INVUL')
                if deep:
                    record['deep_range_km'] = round(deep*.03, 3)
                profiles[ref] = record
        ships[ship_id] = fitted
    if len(ships) != len(roster):
        raise ValueError('Incomplete sensor metadata')
    return dict(version=VERSION, gameparams_sha256=diagnostics['source_sha256'], idx_sha256=origin['idx_sha256'],
                profiles=profiles, ships=ships)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', required=True, type=Path)
    args = parser.parse_args()
    write(generate(args.game), PACKAGE / 'duel_sensor_metadata.json')
