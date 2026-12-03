"""Read switchable main battery modes from the pinned WoWS client."""
import argparse
import json
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_duel_armor_metadata import projectile, spotter_range_factor
from prepare_duel_combat_metadata import number
from prepare_duel_shell_metadata import ROOT, ROSTER, SHELL_ORDER, SHELL_TYPES, VERSION, write


PACKAGE = ROOT / 'src/wows_training'
OUTPUT = PACKAGE / 'duel_weapon_mode_metadata.json'


def stock_ammunition(component):
    mounts = [fields(component[key]) for key in sorted(component) if key.startswith('HP_')
              and 'barrelDiameter' in fields(component[key])]
    ammo = tuple(dict.fromkeys(ammo for mount in mounts for ammo in mount.get('ammoList', ())))
    barrels = sum(mount['numBarrels'] for mount in mounts)
    return ammo, int(barrels)


def read_mode(ship, params, baseline):
    component = fields(ship.get(baseline.get('artillery_component', '')))
    mode = fields(component.get('SwitchableModeArtilleryModule'))
    if not mode:
        return None
    mods = fields(mode.get('modifiers'))
    allowed = {'GMMaxDist', 'GMMaxDistAbsoluteCap', 'GMIdealRadius', 'artilleryKruppMultiplier'}
    if set(mods) - allowed:
        raise ValueError(f'Unknown native weapon-mode coefficient for {ship["index"]}: {set(mods) - allowed}')
    base_range = baseline['main_range_km']
    new_range = min(base_range * mods.get('GMMaxDist', 1), mods.get('GMMaxDistAbsoluteCap', float('inf')) / 1000)
    stock, barrels = stock_ammunition(component)
    stock_types = {ammo_id: SHELL_TYPES[fields(params[ammo_id])['ammoType']] for ammo_id in stock}
    alt = mode.get('secondaryAmmoList') or stock
    normal = {kind: next(ammo for ammo, name in stock_types.items() if name == kind)
              for kind in SHELL_ORDER if kind in stock_types.values()}
    rounds = {}
    ammo_pool = mode.get('secondaryAmmoPool', {})
    scout_factor = spotter_range_factor(ship, params)
    for ammo_id in alt:
        kind = SHELL_TYPES[fields(params[ammo_id])['ammoType']]
        shot = projectile(ammo_id, params, kind, new_range, ap_krupp_multiplier=mods.get('artilleryKruppMultiplier', 1),
                          scout_range_factor=scout_factor)
        base_damage = (number(fields(params[normal[kind]]).get('alphaDamage'), 1) if kind in normal else None)
        shot['alpha_factor'] = round(shot['alpha_damage'] / base_damage, 5) if base_damage else 1
        if kind == 'HE' and kind in normal:
            base_fire = number(fields(params[normal[kind]]).get('burnProb'), .001)
            if base_fire is not None and shot['fire_chance'] is not None:
                shot['fire_chance_factor'] = round(shot['fire_chance'] / base_fire, 5)
        shot['stock_count'] = ammo_pool.get(ammo_id, -1)
        rounds.setdefault(kind, []).append(shot)
    return dict(ship_index=ship['index'], artillery_unit=baseline['artillery_unit'],
                artillery_component=baseline['artillery_component'], shots_count=mode['shotsCount'],
                shot_interval_s=mode['burstReloadTime'], full_reload_s=mode['fullReloadTime'],
                reload_s=mode['fullReloadTime'], normal_reload_s=baseline['reload_s'],
                base_range_km=base_range, range_km=round(new_range, 5), range_factor=round(new_range / base_range, 6),
                dispersion_factor=mods.get('GMIdealRadius', 1), main_barrels=barrels, native_modifiers=mods,
                normal_shell_types=list(normal), alternate_shell_types=[kind for kind in SHELL_ORDER if kind in rounds],
                alternate_ammo=rounds)


def generate(game):
    roster = json.loads(ROSTER.read_text(encoding='utf8'))
    combat = json.loads((PACKAGE / 'duel_combat_metadata.json').read_text(encoding='utf8'))
    raw, origin = PinnedResources(game, VERSION.rsplit('.', 1)[1]).read('content/GameParams.data')
    tree, diagnostics = load_gameparams(raw)
    if (combat['version'] != VERSION or combat['gameparams_sha256'] != diagnostics['source_sha256']
            or combat['idx_sha256'] != origin['idx_sha256'] or not origin['crc_verified']):
        raise ValueError('Weapon modes must match the pinned native artillery data')
    params = tree['ASIA']
    ships = {}
    for raw_ship in params.values():
        ship = fields(raw_ship)
        native = roster.get(ship.get('index'))
        ship_id = str(ship.get('id'))
        if native is not None and native['ship_id'] == ship_id:
            record = read_mode(ship, params, combat['ships'][ship_id])
            if record is not None:
                ships[ship_id] = record
    return dict(version=VERSION, region='ASIA', gameparams_sha256=diagnostics['source_sha256'],
                idx_sha256=origin['idx_sha256'], crc32=origin['crc32'], ships=ships)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', required=True, type=Path)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    data = generate(args.game.resolve())
    write(data, args.output)
    print(f'Extracted {len(data["ships"])} switchable main batteries')
