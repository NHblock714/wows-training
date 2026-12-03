"""Read mounted Tier X launchers directly from the pinned game client."""
from __future__ import annotations

import argparse
import hashlib
import json
from math import isfinite
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from duel_hardpoint_facings import HardpointFacings
from prepare_duel_shell_metadata import VERSION


ROOT = Path(__file__).resolve().parents[1]
ROSTER = ROOT / 'src/wows_training/duel_hull_metadata.json'
OUTPUT = ROOT / 'src/wows_training/duel_torpedo_metadata.json'
CLASSES = {'Destroyer':'DD', 'Cruiser':'CA', 'Battleship':'BB', 'AirCarrier':'CV', 'Submarine':'SS'}


def positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def angle_in(angle, sector):
    """The client's decreasing-angle pairs cross the aft bearing."""
    start, end = sector
    if end - start >= 360:
        return True
    start, end = ((value + 180) % 360 - 180 for value in (start, end))
    return start <= angle <= end if start <= end else angle >= start or angle <= end


def broadside(mounts):
    """Find the most ready tubes that can bear together at one heading.

    Checking interval middles avoids counting mounts touching only at a shared
    mathematical endpoint. Treat the engine's empty sector (0,0) as free traverse.
    """
    cuts = {-180.0, 0.0, 180.0}
    for m in mounts:
        sectors = [m['sector'], *m['dead']]
        cuts.update(normal_angle(value + m.get('facing', 0)) for pair in sectors for value in pair)
    dividers = sorted(cuts)
    headings = ((lower + upper) / 2 for lower, upper in zip(dividers, dividers[1:]))
    candidates = []
    for heading in headings:
        ready = [m for m in mounts if heading_allowed(m, heading)]
        if ready:
            candidates.append((heading, ready))
    return max(candidates, key=lambda item: (sum(m['tubes'] for m in item[1]),
                                              -abs(abs(item[0]) - 90)), default=(None, []))


def heading_allowed(mount, heading):
    local = normal_angle(heading - mount.get('facing', 0))
    return ((mount['sector'] == (0, 0) or angle_in(local, mount['sector']))
            and not any(angle_in(local, dead) for dead in mount['dead']))


def normal_angle(value):
    return (value + 180) % 360 - 180


def mounted_modules(ship):
    units = {key: fields(value) for key, value in fields(ship.get('ShipUpgradeInfo')).items()}
    launch_units = {key: unit for key, unit in units.items()
                    if unit.get('ucType') == '_Torpedoes' and fields(unit.get('components')).get('torpedoes')}

    def upgrade_depth(key):
        seen = set()
        while key in launch_units and key not in seen:
            seen.add(key)
            key = launch_units[key].get('prev')
        return len(seen)

    candidates = (sorted(launch_units, key=lambda key: (upgrade_depth(key), key))
                  if launch_units else sorted(units))
    seen = set()
    for key in candidates:
        for module in fields(units[key].get('components')).get('torpedoes', ()):
            if module in ship and module not in seen:
                seen.add(module)
                yield key, module, fields(ship[module])


def fitted_mounts(component, params):
    mounts = {}
    for hardpoint, entry in sorted(component.items()):
        if not hardpoint.startswith('HP_'):
            continue
        mount = fields(entry)
        tubes = mount.get('numBarrels')
        if not positive(tubes) or not float(tubes).is_integer():
            continue
        ammunition = []
        for key in mount.get('ammoList', ()):
            ammo = fields(params.get(key))
            speed = ammo.get('speed')
            if ammo.get('ammoType') not in ('torpedo', 'torpedo_deepwater') or not positive(speed):
                continue
            alpha, splash = ammo.get('alphaDamage'), ammo.get('damage')
            if not positive(alpha) or type(splash) not in (int, float) or not isfinite(splash) or splash < 0:
                raise ValueError(f'Missing torpedo damage for {key}')
            ammunition.append({'id': key, 'speed_knots': speed, 'alpha_damage': alpha, 'splash_damage': splash,
                               'native_max_damage': int(alpha / 3 + splash + .5),
                               'range_km': round(ammo['maxDist'] * .03, 1) if positive(ammo.get('maxDist')) else None,
                               'homing': ammo.get('torpedoType') == 1,
                               'deep_water': ammo.get('isDeepWater') is True,
                               'excluded_classes': list(ammo.get('ignoreClasses', ()))})
        if ammunition:
            mounts[hardpoint] = {'id': hardpoint, 'tubes': int(tubes), 'ammo': ammunition,
                                'reload': mount.get('shotDelay'), 'sector': tuple(mount.get('horizSector', (0, 0))),
                                'dead': tuple(mount.get('deadZone', ()))}
    return mounts


def related_hulls(ship, module):
    """Use fitted hull options declaring this torpedo component before other geometry."""
    favored, others = {}, {}
    for raw in fields(ship.get('ShipUpgradeInfo')).values():
        unit = fields(raw)
        components = fields(unit.get('components'))
        if unit.get('ucType') == '_Hull':
            target = favored if module in components.get('torpedoes', ()) else others
            for key in components.get('hull', ()):
                hull = fields(ship.get(key))
                if isinstance((model := hull.get('model')), str):
                    target.setdefault(model, None)
    return favored or others


def facing_for(hardpoint, directions):
    if hardpoint in directions:
        return directions[hardpoint]
    # Some archival GameParams names omit the visual's leading zeros.
    stem, _, number = hardpoint.rpartition('_')
    if not number.isdecimal():
        return None
    matches = []
    for candidate, bearing in directions.items():
        prefix, _, suffix = candidate.rpartition('_')
        if stem == prefix and suffix.isdecimal() and int(number) == int(suffix):
            matches.append(bearing)
    return matches[0] if len(matches) == 1 else None


def selected_mounts(mounts, component, is_submarine, ship, module, facings):
    groups = [(key, [mounts[name] for name in names if name in mounts])
              for key, names in component.get('groups', ())]
    if is_submarine and groups:
        group, ready = max(groups, key=lambda row: sum(m['tubes'] for m in row[1]))
        return ready, 'largest_submarine_group', group
    if not is_submarine:
        most = (None, [], None, False)
        for model in related_hulls(ship, module):
            by_name = facings.for_model(model)
            verified = [dict(m, facing=direction) for name, m in mounts.items()
                        if (direction := facing_for(name, by_name)) is not None]
            heading, ready = broadside(verified)
            complete = len(verified) == len(mounts)
            if (sum(m['tubes'] for m in ready), complete) > (sum(m['tubes'] for m in most[1]), most[3]):
                most = heading, ready, model, complete
        heading, ready, model, complete = most
        if ready:
            method = 'common_bearing' if complete else 'partial_common_bearing_lower_bound'
            return ready, method, dict(angle=heading, model=model)
    # If a client-only hull lacks a usable arc or a submarine has no groups,
    # assume exactly one recorded mount can fire. This is a lower bound.
    largest = max(mounts.values(), key=lambda mount: mount['tubes'])
    return [largest], 'single_mount_lower_bound', None


def profiles(ship, params, is_submarine, facings):
    for unit, module, component in mounted_modules(ship):
        mounts = fitted_mounts(component, params)
        if not mounts:
            continue
        ready, method, direction = selected_mounts(mounts, component, is_submarine, ship, module, facings)
        if not ready:
            continue
        reloads = [m['reload'] for m in ready if positive(m['reload'])]
        slots = [capacity for capacity, groups in component.get('loaders', ())
                 if method == 'largest_submarine_group' and direction in groups and positive(capacity)]
        variants = {}
        for option in range(max(len(m['ammo']) for m in ready)):
            ammunition = [m['ammo'][option] if option < len(m['ammo']) else m['ammo'][0] for m in ready]
            loadout = tuple(a['id'] for a in ammunition)
            if loadout in variants:
                continue
            speed = [a['speed_knots'] for a in ammunition]
            variants[loadout] = dict(unit=unit, component=module, ammunition_index=option,
                                     salvo_tubes=sum(m['tubes'] for m in ready), speed_knots=min(speed),
                                     max_speed_knots=max(speed), reload_seconds=max(reloads, default=None),
                                     selection=method, heading_or_group=direction,
                                     hardpoints=[m['id'] for m in ready], ammo=list({a['id']: a for a in ammunition}.values()),
                                     tube_count=sum(m['tubes'] for m in mounts.values()),
                                     native_launch_size=component.get('numTorpsInSalvo'),
                                     serial_reload_interval=component.get('reloadTime') if slots else None,
                                     loader_slots=sum(slots) if slots else None)
        yield from variants.values()


def kitakami_battery(ship, selected):
    """Read the live Kitakami's two loader groups, not interchangeable port upgrades."""
    component = fields(ship[selected['component']])
    groups = dict(component['groups'])
    loaders = {group: count for count, served in component['loaders'] for group in served}
    if not groups or set(groups) != set(loaders):
        raise ValueError('Missing Kitakami launcher groups')
    group_sizes = {len(mounts) for mounts in groups.values()}
    mounts = [fields(component[hp]) for group in groups.values() for hp in group]
    tubes = {m['numBarrels'] for m in mounts}
    switching = {round(m['shotDelay'] * m['ammoSwitchCoeff'], 1) for m in mounts}
    if any(len(values) != 1 for values in (group_sizes, tubes, switching, set(loaders.values()))):
        raise ValueError('Kitakami loader groups differ; review the broadside model')
    return dict(groups=len(groups), launchers_per_group=group_sizes.pop(), tubes_per_launcher=tubes.pop(),
                loaders_per_group=next(iter(loaders.values())), switch_seconds=switching.pop())


def booster(ship, params):
    options = []
    for entry in fields(ship.get('ShipAbilities')).values():
        slot = fields(entry)
        for name, variant in slot.get('abils', ()):
            ability = fields(fields(params.get(name)).get(variant))
            if ability.get('consumableType') == 'torpedoReloader' and ability.get('isFake') is not True:
                logic = fields(ability.get('logic'))
                options.append(dict(slot=slot.get('slot'), id=name, variant=variant,
                                    charges=ability.get('numConsumables'), cooldown_seconds=ability.get('reloadTime'),
                                    boosted_reload_seconds=logic.get('torpedoReloadTime')))
    return options


def generate(game, build):
    declarations = json.loads(ROSTER.read_text(encoding='utf8'))
    resources = PinnedResources(game, build)
    raw, origin = resources.read('content/GameParams.data')
    model_data, _ = resources.read('content/assets.bin')
    facings = HardpointFacings(model_data)
    tables, diagnostics = load_gameparams(raw)
    asia = tables['ASIA']
    ships = {}
    for entity in asia.values():
        ship = fields(entity)
        index = ship.get('index')
        native = declarations.get(index)
        if not native or str(ship.get('id')) != native['ship_id'] or fields(ship.get('typeinfo')).get('type') != 'Ship':
            continue
        options = list(profiles(ship, asia, native['ship_class'] == 'SS', facings))
        selected = options[0] if options else {}
        ammunition = selected.get('ammo', [])
        immune = set.intersection(*(set(a['excluded_classes']) for a in ammunition)) if ammunition else set()
        boosters = booster(ship, asia)
        ships[native['ship_id']] = dict(
            ship_index=index, ship_class=native['ship_class'], source_status=native['source_status'],
            status='verified' if options else 'not_fitted' if 'torpedo' not in native['weapon_types'] else 'unavailable',
            salvo_tubes=selected.get('salvo_tubes'), speed_knots=selected.get('speed_knots'),
            reload_seconds=selected.get('reload_seconds'), reload_booster=bool(boosters),
            range_km=min((a['range_km'] for a in ammunition if a['range_km'] is not None), default=None),
            deep_water=bool(ammunition and all(a['deep_water'] for a in ammunition)),
            excluded_target_classes=sorted(CLASSES[k] for k in immune if k in CLASSES),
            reload_booster_options=boosters, profiles=options)
        if index == 'PJSC610':
            ships[native['ship_id']]['switchable_battery'] = kitakami_battery(ship, selected)
    if ships.keys() != {ship['ship_id'] for ship in declarations.values()}:
        raise ValueError('Torpedo evidence does not match the Tier X roster')
    return dict(build=build, region='ASIA', gameparams_sha256=diagnostics['source_sha256'],
                assets_bin_sha256=hashlib.sha256(model_data).hexdigest(),
                idx_sha256=origin['idx_sha256'], ships=ships)


def write(document, path):
    header = {key: value for key, value in document.items() if key != 'ships'}
    rows = ',\n'.join(f'  {json.dumps(key)}: {json.dumps(row, ensure_ascii=False, separators=(",", ":"))}'
                      for key, row in sorted(document['ships'].items()))
    prefix = json.dumps(header, ensure_ascii=False)[:-1]
    path.write_text(prefix + ',\n"ships": {\n' + rows + '\n}}\n', encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, required=True)
    parser.add_argument('--build', default=VERSION.rsplit('.', 1)[-1])
    parser.add_argument('--output', default=OUTPUT, type=Path)
    args = parser.parse_args()
    result = generate(args.game.resolve(), args.build)
    write(result, args.output)
    print(f'已写入 {len(result["ships"])} 艘 X 级舰船的鱼雷数据')
