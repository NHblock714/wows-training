"""Rebuild aircraft module choices and their own consumable slots for the playable CVs."""
import argparse
import json
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_ordinary_maps import translations
from prepare_duel_shell_metadata import VERSION

ROOT = Path(__file__).resolve().parents[1]
TYPES = {'Fighter':'攻击机', 'Dive':'轰炸机', 'Bomber':'鱼雷机', 'Skip':'跳弹轰炸机'}
CARRIER_MODULES = {'_Fighter', '_DiveBomber', '_TorpedoBomber', '_SkipBomber'}


def referenced_groups(ship, params, labels):
    upgrades = {key: fields(value) for key, value in fields(ship.get('ShipUpgradeInfo')).items()
                if fields(value).get('ucType') in CARRIER_MODULES}
    groups = {}
    for module_key, upgrade in upgrades.items():
        depth = 0
        previous = upgrade.get('prev')
        seen = {module_key}
        while previous in upgrades and previous not in seen:
            seen.add(previous)
            depth += 1
            previous = upgrades[previous].get('prev')
        for components in fields(upgrade.get('components')).values():
            for component in components:
                for plane_key in fields(ship.get(component)).get('planes', ()):
                    plane = fields(params.get(plane_key))
                    info = fields(plane.get('typeinfo'))
                    if info.get('type') != 'Aircraft':
                        raise ValueError(f'Aircraft data missing for {plane_key}')
                    role = info['species']
                    slots = []
                    for raw_slot in fields(plane.get('PlaneAbilities')).values():
                        slot = fields(raw_slot)
                        choices = []
                        for ident, variant in slot.get('abils', ()):
                            definition = fields(fields(params.get(ident)).get(variant))
                            if not definition.get('consumableType'):
                                raise ValueError(f'Unknown squadron consumable {ident}/{variant}')
                            choices.append(dict(id=ident, variant=variant, type=definition['consumableType'],
                                                seconds=definition.get('workTime'), cooldown=definition.get('reloadTime'),
                                                charges=definition.get('numConsumables')))
                        if choices:
                            slots.append(dict(slot=slot['slot'], choices=choices))
                    if plane_key not in groups or groups[plane_key]['module_depth'] < depth:
                        groups[plane_key] = dict(key=plane_key, index=plane['index'], type=role,
                            type_label=TYPES.get(role, role), name=labels.get('IDS_'+plane_key.upper()) or plane['index'],
                            module=module_key, component=component, module_depth=depth,
                            slots=sorted(slots, key=lambda x:x['slot']), selected=False)
    # For each role build one playable group; the dossier retains alternative/refit aircraft.
    # This also resolves multiple terminal research options reproducibly by native component/index.
    ordered = sorted(groups.values(), key=lambda x:(x['type'], x['module_depth'], x['component'], x['index']))
    choices = {g['type']:g for g in ordered}
    for group in choices.values():
        group['selected'] = True
    return ordered


def prepare(game, build, output):
    meta = json.loads((ROOT/'src/wows_training/duel_hull_metadata.json').read_text('utf8'))
    ids = {h['ship_id'] for h in meta.values() if h['ship_class'] == 'CV'}
    vfs = PinnedResources(game, build)
    raw, proof = vfs.read('content/GameParams.data')
    del vfs
    root, diagnostics = load_gameparams(raw)
    params = root['ASIA']
    labels = translations(game/'bin'/build/'res/texts/zh_sg/LC_MESSAGES/global.mo','IDS_')
    ships = {}
    for value in params.values():
        ship = fields(value)
        ident = str(ship.get('id'))
        if ident in ids and fields(ship.get('typeinfo')).get('type') == 'Ship':
            groups = referenced_groups(ship, params, labels)
            if not groups:
                raise ValueError(f'No equipped aircraft references for CV {ident}')
            ships[ident] = groups
    if ships.keys() != ids:
        raise ValueError('Missing active carrier records')
    data = dict(build=build, region='ASIA', gameparams_sha256=diagnostics['source_sha256'],
                index_sha256=proof['idx_sha256'], ships=ships)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n',encoding='utf8')
    return len(ships), sum(map(len, ships.values()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', required=True, type=Path)
    parser.add_argument('--build', default=VERSION.rsplit('.', 1)[-1])
    parser.add_argument('--output', default=ROOT/'src/wows_training/duel_squadron_metadata.json', type=Path)
    args = parser.parse_args()
    if not args.build.isdigit():
        parser.error('Expected a numeric build ID.')
    print('CVs and aircraft module groups:', prepare(args.game, args.build, args.output))
