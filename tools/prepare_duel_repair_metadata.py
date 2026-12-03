"""Read fitted Repair Party and time-based hull consumables from pinned GameParams."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_duel_combat_metadata import base_hull, number
from prepare_duel_shell_metadata import ROOT, ROSTER, VERSION, write


PACKAGE = ROOT / 'src/wows_training'
OUTPUT = PACKAGE / 'duel_repair_metadata.json'
TIMED_ACTIONS = {'regenCrew': 'timed_heal', 'smokeGenerator': 'timed_smoke',
                 'speedBoosters': 'timed_boost', 'scout': 'timed_spotter',
                 'artilleryBoosters': 'timed_gun_reload'}
COMPARTMENTS = ('Hull', 'Bow', 'Cas', 'Cit', 'St', 'SS', 'SSC')


def fraction(value):
    value = number(value)
    return value if value is not None and value <= 1 else None


def recovery_caps(hull):
    sections = {}
    for name in COMPARTMENTS:
        section = fields(hull.get(name))
        cap = fraction(section.get('regeneratedHPPart'))
        if cap is not None:
            sections[name] = {'fraction': cap, 'hit_type': section.get('hlType'),
                              'enhanced_fraction': fraction(section.get('enhancedRegeneratedHPPart'))}
    ordinary = sections.get('Hull', {}).get('fraction')
    citadel = sections.get('Cit', {})
    core = citadel.get('fraction') if citadel.get('hit_type') == 'citadel_hitlocation' else None
    return dict(ordinary_fraction=ordinary, citadel_fraction=core, sections=sections)


def healing(record, logic, native_hp, caps):
    rate = number(logic.get('regenerationHPSpeed'))
    flat = number(logic.get('regenerationHPSpeedUnits'))
    # The pinned repair variants use either a fraction of max HP or fixed HP each second.
    hp_rate = flat if rate == 0 else rate * native_hp if flat == 0 and rate is not None and native_hp else None
    effective_fraction = rate if flat == 0 else flat / native_hp if flat is not None and rate == 0 and native_hp else None
    full_duration = record['duration_s'] if record['timing'] == 'charged' else record['capacity_s']
    minimum = record.get('minimum_duration_s')
    return dict(ordinary_fraction=caps['ordinary_fraction'], citadel_fraction=caps['citadel_fraction'],
                restore_per_second_fraction=rate, restore_per_second_hp=flat,
                effective_hp_per_second=round(hp_rate, 6) if hp_rate is not None else None,
                full_use_duration_s=full_duration,
                full_use_fraction=round(effective_fraction * full_duration, 8)
                if effective_fraction is not None and full_duration is not None else None,
                full_use_hp=round(hp_rate * full_duration, 6) if hp_rate is not None and full_duration is not None else None,
                minimum_use_fraction=round(effective_fraction * minimum, 8)
                if effective_fraction is not None and minimum is not None else None,
                ignore_recovery_limit=logic.get('ignoreRegenLimit') is True)


def consumable_record(params, name, variant, slot, choice, caps, native_hp):
    family = fields(params.get(name))
    raw = fields(family.get(variant))
    kind = raw.get('consumableType')
    if not kind or raw.get('isFake') is True:
        return None
    is_timed = raw.get('lifeCycleType') == 1
    logic = fields(raw.get('logic'))
    record = dict(id=name, parameter_id=family.get('id'), variant=variant,
                  slot=slot, choice_index=choice, consumable_type=kind,
                  timing='pooled' if is_timed else 'charged', cooldown_s=number(raw.get('reloadTime')),
                  duration_s=number(raw.get('workTime')), charges=raw.get('numConsumables'),
                  title_id=raw.get('titleIDs') or raw.get('descIDs') or None)
    if is_timed:
        capacity = number(raw.get('maxCapacity'), .001)
        minimum = number(raw.get('minWorkTime'), .001)
        if capacity is None or minimum is None or minimum > capacity:
            raise ValueError(f'Invalid native time-based consumable {name}/{variant}')
        record.update(runtime_key=TIMED_ACTIONS.get(kind), capacity_s=capacity,
                      minimum_duration_s=minimum, capacity_regen_fraction=number(raw.get('capacityRegenCoeff')),
                      buoyancy_states=list(raw.get('availableBuoyancyStates', ())),
                      native_effects={key: logic[key] for key in ('lifeTime', 'radius', 'speedLimit', 'boostCoeff',
                                      'forwardEngineForsag', 'backwardEngineForsag', 'forwardEngineForsagMaxSpeed',
                                      'backwardEngineForsagMaxSpeed', 'distFactor', 'scoutDistFactor',
                                      'artilleryDistCoeff', 'maxDistCoeff', 'numPlanes', 'planeName', 'planeID') if key in logic})
        if kind == 'smokeGenerator':
            record['smoke_lifetime_s'] = number(logic.get('lifeTime'))
        if kind in ('speedBoosters', 'artilleryBoosters'):
            record['boost_fraction'] = number(logic.get('boostCoeff'))
        if kind == 'scout':
            record['range_factor'] = number(logic.get('artilleryDistCoeff'))
            record['dispersion_factor'] = number(fields(logic.get('modifiers')).get('GMIdealRadius', 1))
        if kind == 'regenCrew':
            record['pool_duration_s'] = capacity
    if kind == 'regenCrew':
        record.update(healing(record, logic, native_hp, caps))
    return record


def ship_row(ship, native, params):
    upgrades = {key: fields(raw) for key, raw in fields(ship.get('ShipUpgradeInfo')).items()}
    unit, component = base_hull(ship, upgrades)
    hull = fields(ship.get(component))
    hp = number(hull.get('health'), 1)
    caps = recovery_caps(hull)
    repair_slots, repairs, timed = [], [], []
    for slot in sorted((fields(raw) for raw in fields(ship.get('ShipAbilities')).values()), key=lambda raw: raw['slot']):
        choices = []
        for index, (name, variant) in enumerate(slot.get('abils', ())):
            record = consumable_record(params, name, variant, slot['slot'], index, caps, hp)
            if record is None:
                continue
            choices.append(record)
            if record['timing'] == 'pooled':
                timed.append(record)
        repair = [choice for choice in choices if choice['consumable_type'] == 'regenCrew']
        if repair:
            repair_slots.append(dict(slot=slot['slot'], choices=choices))
            repairs.extend(repair)
    return dict(ship_index=ship['index'], ship_name=native['name'], native_name=ship['name'], ship_class=native['ship_class'],
                hull_unit=unit, hull_component=component, native_max_hp=hp, damage_caps=caps,
                status='verified' if repairs else 'not_fitted', selected=repairs[0] if repairs else None,
                slots=repair_slots, timed=timed)


def generate(game):
    roster = json.loads(ROSTER.read_text(encoding='utf8'))
    combat = json.loads((PACKAGE / 'duel_combat_metadata.json').read_text(encoding='utf8'))
    resource = PinnedResources(game, VERSION.rsplit('.', 1)[1])
    raw, origin = resource.read('content/GameParams.data')
    del resource
    tables, diagnostics = load_gameparams(raw)
    if (combat['version'] != VERSION or combat['gameparams_sha256'] != diagnostics['source_sha256']
            or combat['idx_sha256'] != origin['idx_sha256'] or not origin['crc_verified']):
        raise ValueError('Repair evidence must match the pinned hull build and resource index')
    params = tables['ASIA']
    ships = {}
    for entry in params.values():
        ship = fields(entry)
        native = roster.get(ship.get('index'))
        ship_id = str(ship.get('id'))
        if native is not None and native['ship_id'] == ship_id:
            if ship_id in ships:
                raise ValueError(f'Duplicate playable hull: {ship_id}')
            ships[ship_id] = ship_row(ship, native, params)
    if set(ships) != {row['ship_id'] for row in roster.values()}:
        raise ValueError('Repair evidence does not match the playable Tier X roster')
    coverage = dict(total=len(ships), fitted=sum(row['selected'] is not None for row in ships.values()),
                    timed_choices=sum(len(row['timed']) for row in ships.values()))
    return dict(version=VERSION, region='ASIA', gameparams_sha256=diagnostics['source_sha256'],
                idx_sha256=origin['idx_sha256'], crc32=origin['crc32'], coverage=coverage, ships=ships)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', required=True, type=Path)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    document = generate(args.game.resolve())
    write(document, args.output)
    print(json.dumps(document['coverage']))
