"""Refresh the small duel identity/armament table from the local client and bundled references."""
import argparse
import hashlib
import json
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_duel_shell_metadata import VERSION


ROOT = Path(__file__).resolve().parents[1]
CLASSES = {'Destroyer': 'DD', 'Cruiser': 'CA', 'Battleship': 'BB', 'AirCarrier': 'CV', 'Submarine': 'SS'}


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def bracketed(*names):
    return any(isinstance(name, str) and name.strip()[:1] in ('[','［')
               and name.strip()[-1:] in (']','］') for name in names)


def mounted_components(ship):
    groups = {}
    for upgrade in fields(ship.get('ShipUpgradeInfo')).values():
        for group, names in fields(fields(upgrade).get('components')).items():
            groups.setdefault(group, set()).update(name for name in names if name in ship)
    return {group: [fields(ship[name]) for name in sorted(names)] for group, names in groups.items()}


def armament(ship):
    """Read the fitted module graph. Native names such as A1_610 are not suffix conventions."""
    components = mounted_components(ship)
    types, guns, alternative_modes = set(), set(), set()
    for name, weapon_type in (('torpedoes', 'torpedo'), ('atba', 'secondary'), ('depthCharges', 'asw')):
        if any(k.startswith('HP_') for c in components.get(name, ()) for k in c):
            types.add(weapon_type)
    if any(components.get('pinger', ())):
        types.add('sonar_ping')
    for component in components.get('airSupport', ()):
        for ammo in component.get('ammoList', ()):
            if isinstance(ammo, str):
                types.add('asw' if '_ASW' in ammo.upper() else 'flight')
    if any(c.get('squadrons') or c.get('airSupportSquadrons') for c in components.get('flightControl', ())):
        types.add('flight')
    for component in components.get('artillery', ()):
        for name, mount in component.items():
            if not name.startswith('HP_'):
                continue
            unit = fields(mount)
            if isinstance(unit.get('barrelDiameter'), (float, int)) and isinstance(unit.get('shotDelay'), (float, int)):
                guns.add((round(unit['barrelDiameter']*1000), round(unit['shotDelay'], 2)))
        mode = fields(component.get('SwitchableModeArtilleryModule'))
        if mode.get('shotsCount', 0) > 1:
            types.add('burst')
        if mode.get('secondaryAmmoList'):
            alternative_modes.update(mode['secondaryAmmoList'])
    return sorted(types), sorted(guns), sorted(alternative_modes)


def extract(game, version):
    ref = load(ROOT/'career_data/encyclopedia.json')
    traits = load(ROOT/'ordinary_profiles'/f'ship_traits-{version}.json')
    modules = load(ROOT/'ordinary_profiles'/f'ship_builds-{version}.json')
    vfs = PinnedResources(game, version.split('.')[-1])
    raw, _ = vfs.read('content/GameParams.data')
    del vfs
    tree, meta = load_gameparams(raw)
    if not (meta['source_sha256'] == traits['gameparams_sha256'] == modules['gameparams_sha256']):
        raise ValueError('GameParams and capability references must come from the same build.')
    rows = {}
    excluded = set()
    params = tree['ASIA']
    for obj in params.values():
        ship = fields(obj)
        ident = str(ship.get('id'))
        category = fields(ship.get('typeinfo'))
        if ship.get('level') != 10 or category.get('type') != 'Ship' or category.get('species') not in CLASSES:
            continue
        t = traits['ships'][ident]
        build = modules['ships'][ident]
        if category.get('nation') == 'Events' or bracketed(build.get('display_name'), ref.get(ident, {}).get('name')):
            excluded.add(ident)
            continue
        abilities = {}
        titles = {}
        slots = {}
        edition_slots = []
        for slot in fields(ship.get('ShipAbilities')).values():
            slot = fields(slot)
            choices = []
            for name, variant in slot.get('abils', ()):
                definition = fields(fields(params.get(name)).get(variant))
                kind = definition.get('consumableType')
                if kind:
                    abilities[kind] = variant
                    slots[kind] = slot['slot']
                    if definition.get('titleIDs'):
                        titles[kind] = definition['titleIDs']
                    choices.append([kind, variant, definition.get('workTime'), definition.get('numConsumables'),
                                    definition.get('titleIDs')])
            if choices:
                edition_slots.append(sorted(choices))
        models = sorted({fields(value)['model'] for name,value in ship.items()
                         if 'hull' in name.casefold() and isinstance(fields(value).get('model'), str)})
        if not models:
            raise ValueError(f'No native hull geometry for {ident}')
        weapons, guns, alternative_modes = armament(ship)
        details = [models, sorted(edition_slots), t, weapons, guns, alternative_modes]
        fingerprint = hashlib.sha256(json.dumps(details, sort_keys=True).encode()).hexdigest()
        units = build['units'].values()
        index = ship['index']
        if index in rows:
            raise ValueError(f'Duplicate native index: {index}')
        rows[index] = dict(ship_id=ident, ship_index=index, name=build.get('display_name') or ship['name'],
                           ship_class=CLASSES[category['species']], nation=category['nation'],
                           client_group=ship.get('group'), source_status='public_encyclopedia'
                           if ref.get(ident, {}).get('tier') == 10 else 'client_only',
                           caliber=t.get('caliber'), reload=t.get('reload'), main_gun_options=guns,
                           hp_native=max((u.get('max_hp') or 0 for u in units), default=0),
                           weapon_types=weapons, alternative_ammunition=alternative_modes,
                           native_abilities=abilities, native_slots=slots, native_titles=titles,
                           edition_evidence=fingerprint)
    indexed = {row['ship_id'] for row in rows.values()}
    expected = ({i for i, s in traits['ships'].items() if s.get('tier') == 10}
                | {i for i, s in ref.items() if s.get('tier') == 10})
    if indexed != expected - excluded:
        raise ValueError('Resolve Tier X identity differences before updating the catalog.')
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, required=True)
    parser.add_argument('--version', default=VERSION)
    parser.add_argument('--output', type=Path, default=ROOT/'src/wows_training/duel_hull_metadata.json')
    args = parser.parse_args()
    rows = extract(args.game.resolve(), args.version)
    text = ',\n'.join('  '+json.dumps(key)+': '+json.dumps(row, sort_keys=True, ensure_ascii=False)
                      for key, row in sorted(rows.items()))
    args.output.write_text('{\n'+text+'\n}\n', encoding='utf8')
    print(f'{len(rows)} tier-X hull identities and armament records written.')
