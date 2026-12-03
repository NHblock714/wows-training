"""Read fitted WoWS AA auras, including dual-purpose main and secondary batteries."""
import argparse
import json
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_duel_shell_metadata import VERSION


ROOT = Path(__file__).resolve().parents[1]


def hull_defense(ship):
    upgrades = {key: fields(value) for key, value in fields(ship.get('ShipUpgradeInfo')).items()
                if fields(value).get('ucType') == '_Hull'}
    if not upgrades:
        return dict(status='unknown', hull='', auras=[])
    predecessors = {upgrade.get('prev') for upgrade in upgrades.values()}
    terminals = sorted(set(upgrades) - predecessors)
    if not terminals:
        return dict(status='unknown', hull='', auras=[])
    hull = terminals[0]
    components = fields(upgrades[hull].get('components'))
    modules = []
    for group in ('airDefense', 'atba', 'artillery', 'hull'):
        options = components.get(group) or []
        if options and options[0] not in modules:
            modules.append(options[0])
    auras = []
    for module in modules:
        for name, raw in fields(ship.get(module)).items():
            aura = fields(raw)
            if not aura.get('guns') or not aura.get('maxDistance') or 'areaDamage' not in aura:
                continue
            damage = float(aura['areaDamage'])
            bubble = float(aura.get('bubbleDamage') or 0)
            bursts = int(aura.get('innerBubbleCount') or 0) + int(aura.get('outerBubbleCount') or 0)
            if damage > 0 or (bubble > 0 and bursts > 0):
                auras.append(dict(module=module, aura=name, damage=damage, accuracy=float(aura['hitChance']),
                                  range_m=int(aura['maxDistance']), bursts=bursts, burst_damage=bubble))
    known = 'airDefense' in components and all(name in ship for name in modules)
    return dict(status='fitted' if auras else 'none' if known else 'unknown', hull=hull,
                auras=sorted(auras,key=lambda item:(item['module'],item['aura'])))


def prepare(game, build, output):
    ships = json.loads((ROOT/'src/wows_training/duel_hull_metadata.json').read_text(encoding='utf8'))
    ids = {ship['ship_id'] for ship in ships.values()}
    resources = PinnedResources(game, build)
    raw, proof = resources.read('content/GameParams.data')
    del resources
    tree, metadata = load_gameparams(raw)
    rows = {}
    for obj in tree['ASIA'].values():
        ship = fields(obj)
        sid = str(ship.get('id'))
        if sid in ids and fields(ship.get('typeinfo')).get('type') == 'Ship':
            rows[sid] = hull_defense(ship)
    if rows.keys() != ids:
        raise ValueError('Fitted AA extraction is missing duel hulls.')
    output.write_text(json.dumps(dict(build=build, region='ASIA', gameparams_sha256=metadata['source_sha256'],
        idx_sha256=proof['idx_sha256'], ships=dict(sorted(rows.items()))),
        ensure_ascii=False, separators=(',',':'))+'\n', encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game',type=Path,required=True)
    parser.add_argument('--build',default=VERSION.rsplit('.', 1)[-1])
    parser.add_argument('--output',type=Path,default=ROOT/'src/wows_training/duel_aa_metadata.json')
    args = parser.parse_args()
    prepare(args.game,args.build,args.output)
