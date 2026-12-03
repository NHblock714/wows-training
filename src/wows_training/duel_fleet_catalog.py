"""Local Tier X hull identities, individually authored designs and certified editions."""
import json
from math import floor
from pathlib import Path

from . import duel_native_gear as native_gear
from .duel_combat_metadata import COMBAT_PROFILES
from . import duel_timed
from .duel_repair_metadata import REPAIR_PROFILES
from . import duel_weapon_modes as weapon_modes
from . import duel_instruction_rules as instruction_rules

from .duel_air_sub_designs import SIGNATURES as AIR_SUB
from .duel_surface_designs import SIGNATURES as SURFACE


# An entry here was checked for the same native hull model, common ship-trait profile
# and consumable choices as its named original. Shared geometry alone is insufficient.
_EDITION_PAIRS = {
    '黑色': {
        'PZSD910':'PZSD510', 'PZSC910':'PZSC710', 'PASC910':'PASC610', 'PUSC810':'PUSC510',
        'PJSC590':'PJSC520', 'PISC590':'PISC510', 'PRSC530':'PRSC610', 'PASB930':'PASB720'},
    '金色': {
        'PGSD720':'PGSD710', 'PGSC920':'PGSC720', 'PASC920':'PASC720', 'PHSC720':'PHSC710',
        'PASB940':'PASB730', 'PJSB920':'PJSB720', 'PASD910':'PASD510',
        'PRSB910':'PRSB720', 'PJSB910':'PJSB730'},
    '联动': {'PJSD890':'PJSD012', 'PGSC890':'PGSC110', 'PASB820':'PASB017',
           'PJSB700':'PJSB018', 'PJSA920':'PJSA710', 'PJSS820':'PJSS720'},
    '特殊涂装': {
        'PWSD920':'PWSD610', 'PGSD910':'PGSD110', 'PFSD810':'PFSD110', 'PRSC920':'PRSC310',
        'PBSC920':'PBSC510', 'PJSC890':'PJSC034', 'PGSB930':'PGSB210', 'PBSB920':'PBSB110',
        'PISB810':'PISB510', 'PJSB710':'PJSB018', 'PASA920':'PASA020', 'PGSA910':'PGSA110',
        'PASB950':'PASB740'},
    '同型版本': {'PASD810':'PASD013', 'PASB920':'PASB017',
              'PASS910':'PASS210'},
}
_BASE = {variant:(origin, label) for label, members in _EDITION_PAIRS.items() for variant, origin in members.items()}

# Authored costs, endurance and equipment. Printed gunnery is derived for every hull below.
_STARTERS = {
    'PASD013':('tide',2,4,('smoke','torpedo'),()),
    'PJSD012':('dusk',2,4,('smoke','torpedo'),('heavy_torpedo',)),
    'PASC020':('reef',2,3,('radar','hydro'),()),
    'PFSD110':('wake',1,2,('gun_reload','engine_boost'),()),
    'PFSC210':('cape',4,4,('gun_reload','engine_boost'),()),
    'PJSB018':('dawn',5,7,('repair_party',),('armor','piercing')),
    'PFSD210':('squall',3,3,('engine_boost','torpedo'),()),
    'PJSD210':('foam',2,5,('torpedo','torpedo_reload'),()),
    'PASC210':('shoal',4,5,('radar','hydro'),()),
    'PGSC110':('meridian',4,5,('hydro','torpedo'),()),
    'PASB017':('citadel',5,7,('repair_party',),()),
    'PASB110':('solstice',6,8,('repair_party',),('armor',)),
    'PISC110':('estuary',4,4,('fuel_smoke','torpedo'),()),
    'PUSD510':('vampire',3,3,('creeping_smoke','hydro'),()),
    'PBSD110':('daring',2,3,('short_smoke','hydro'),()),
    'PASB210':('flight',5,6,('flight','repair_party'),()),
    'PGSB210':('battery',5,6,('secondary','hydro'),()),
    'PSSC110':('burst',4,5,('burst','torpedo'),()),
}

CONDITIONS = {
    'air_smoke':'本舰中队本回合布烟后，',
    'always':'', 'alone':'己方场上仅有本舰时，', 'formation':'己方场上至少有 2 艘舰船时，',
    'outnumbered':'敌方场上舰船多于己方时，', 'wounded':'本舰受损时，', 'fresh':'本舰耐久全满时，',
    'exposed':'敌方无掩护舰时，', 'screen':'敌方有掩护舰时，', 'reserve':'敌方持有储备时，',
    'hidden':'场上有敌舰处于烟幕中时，', 'spent':'本舰本回合主动攻击后，',
    'vanguard':'本舰位于己方最左侧时，', 'rear':'本舰位于己方最右侧时，',
}
EFFECTS = {
    'strike':'对一艘可见敌舰造成 {n} 点伤害', 'flank':'对敌方旗舰造成 {n} 点伤害',
    'mend':'为一艘受损友舰恢复最多 {n} 点耐久', 'supply':'为己方旗舰恢复最多 {n} 点耐久',
    'salvage':'抽 1 张牌', 'reveal':'暂时解除一艘敌舰的烟幕遮蔽，并对其造成 {n} 点伤害',
    'screening':'使一艘友舰获得水声准备，至下个己方回合开始前可抵消下次鱼雷伤害中的最多 2 点',
    'ambush':'用水雷标记一艘敌舰。该舰下回合首次主动攻击后受到 2 点伤害，回合结束时标记消失',
    'boost':'本舰火力增加 {n} 点，持续至本回合结束', 'disrupt':'使一艘可见敌舰的常规舰体装备进入冷却，直到其下回合结束仍无法使用',
    'veil':'为一艘可见友舰提供支援烟幕并解除其掩护。该舰主动攻击或下个己方回合开始时散烟', 'resupply':'为本舰第一项已消耗次数的常规舰体装备恢复 1 次使用次数，冷却时间不变',
    'strip':'解除一艘敌方掩护舰的掩护，并对它造成 {n} 点伤害',
}


def _signature(index):
    name, condition, effect, amount, cost = (SURFACE.get(index) or AIR_SUB[index])
    detail = CONDITIONS[condition] + EFFECTS[effect].format(n=amount)
    return dict(name=name, condition=condition, effect=effect, amount=amount, cost=cost,
                text=f'每张舰卡限用 1 次。{detail}。')


def _cost_and_hp(ship):
    cl, hp = ship['ship_class'], ship['hp_native']
    caliber = ship['caliber'] or max((mm for mm, _ in ship['main_gun_options']), default=0)
    if cl == 'DD':
        return 2 + int(hp>=24000), 3 + int(hp>=21500) + int(hp>=28000)
    if cl == 'CA':
        return 3 + int(hp>=50000) + int(caliber>=305), 4 + int(hp>=45000) + int(hp>=63000)
    if cl == 'BB':
        return 5 + int(caliber>=457), 6 + int(hp>=82500) + int(hp>=99000)
    if cl == 'CV':
        return 4 + int(hp>=66000), 5 + int(hp>=60000) + int(hp>=78000)
    return 2 + int(hp>=18000), 3 + int(hp>=15500)


_SMOKE_FROM_TITLE = {
    'PCY014_SmokeGeneratorOil_Premium': 'fuel_smoke',
    'PCY014_SmokeGeneratorCrawler_Premium': 'creeping_smoke',
    'PCY014_SmokeGenerator_Cycle_Premium': 'short_smoke',
}
_SMOKE_FROM_VARIANT = {
    variant: label for label, variants in (
        ('fuel_smoke', ('IT_Oil_DD_8_10','IT_Oil_DD_Barbiano','Kleber_TOURNAMENT','IT_Oil_BB',
                        'JAP_Oil_DD_Fuyutsuki','Kushiro_smoke','IT_Oil_8_10','IT_Oil_SS_Calvi',
                        'IT_Oil_BB_Sicilia','Ravenna_TestSmokegenerator','Kitakami','IT_Oil_Verde','IT_Oil_A_Vesp')),
        ('creeping_smoke', ('CMW_CA_8_10_Irresistible','CMW_CA_8_10','Vampire_2','Post_Apocalypse2')),
        ('short_smoke', ('Svea','UK_DD','UK_C_SHORT')),
    ) for variant in variants
}


def duel_smoke_variant(native_title, variant):
    """Classify the source consumable by title ID or exact known variant."""
    return _SMOKE_FROM_TITLE.get(native_title) or _SMOKE_FROM_VARIANT.get(variant, 'smoke')


def _regular_kit(ship):
    cl, i, native = ship['ship_class'], ship['ship_index'], ship['native_abilities']
    weapons = ship['weapon_types']
    smoke = duel_smoke_variant(ship['native_titles'].get('smokeGenerator'), native.get('smokeGenerator'))
    if cl == 'CV':
        # The engine expands the squadron marker from aircraft definitions. The
        # hull actions below belong solely to ShipAbilities in the native record.
        kit = ['squadron']
        if 'crashCrew' in native:
            kit.append('hull_dcp')
        if 'fighter' in native or 'autoFighter' in native:
            kit.append('hull_fighter')
        if 'regenCrew' in native:
            kit.append('repair_party')
        if i in ('PASA110', 'PBSA710', 'PGSA510', 'PVSA710') and 'asw' in weapons:
            kit.append('asw')
        return tuple(kit)
    if cl == 'SS':
        option = None
        if i in ('PFSS710', 'PJSS720') and 'artilleryBoosters' in native:
            option = 'gun_reload'
        elif i in ('PGSS510', 'PASS710') and 'regenCrew' in native:
            option = 'repair_party'
        elif i == 'PWSS710' and 'speedBoosters' in native:
            option = 'engine_boost'
        elif i == 'PISS110' and 'smokeGenerator' in native:
            option = smoke
        kit = ['dive', 'periscope', 'torpedo']
        if 'sonar_ping' in weapons:
            kit.append('sonar_ping')
        if option:
            kit.append(option)
        return tuple(kit)
    slots = ship.get('native_slots', {})
    named_weapons = {
        'PGSC710':'flight','PRSC810':'flight','PHSD610':'flight','PHSC110':'flight','PHSC710':'flight',
        'PHSC010':'flight','PHSC730':'flight','PWSB010':'torpedo','PISC510':'secondary','PVSB010':'secondary',
        'PGSB110':'secondary','PGSB310':'secondary','PASB510':'secondary','PGSB610':'secondary',
        'PASD710':'burst','PASB710':'burst','PSSD510':'burst','PJSC610':'torpedo',
        'PZSC110':'torpedo','PWSD110':'torpedo','PASD510':'torpedo',
        'PVSD710':'torpedo','PZSD110':'torpedo','PRSD410':'torpedo','PXSD022':'torpedo',
        'PBSD510':'asw','PASD610':'asw','PGSD610':'asw','PUSC510':'asw','PGSD110':'asw',
    }
    move = named_weapons.get(i)
    kit = [move] if move in weapons else []
    occupied = set()
    for source, move in (('smokeGenerator',smoke), ('rls','radar'), ('torpedoReloader','torpedo_reload'),
                         ('artilleryBoosters','gun_reload'), ('sonar','hydro'), ('regenCrew','repair_party'),
                         ('speedBoosters','engine_boost')):
        if source == 'torpedoReloader':
            if source in native and 'torpedo' in weapons and slots[source] not in occupied:
                # The separately fitted exhaust/smoke is a meaningful choice alongside tube reload.
                return ('torpedo', 'torpedo_reload') + ((smoke,) if smoke in kit else ())
            continue
        if source in native and move not in kit and slots.get(source, source) not in occupied:
            kit.append(move)
            occupied.add(slots.get(source, source))
    if cl == 'DD' and 'torpedo' not in kit and len(kit) < 2 and 'torpedo' in weapons:
        kit.append('torpedo')
    # Event builds with no standard consumables may still have a verified depth rack or gun battery.
    if not kit:
        kit.extend(move for move in ('asw', 'secondary', 'flight') if move in weapons)
    return tuple(kit[:2])


def _make_hulls():
    from .duel_aa import RATINGS
    source = json.loads(Path(__file__).with_name('duel_hull_metadata.json').read_text(encoding='utf8'))
    keys = {idx:(_STARTERS[idx][0] if idx in _STARTERS else 'ship_'+r['ship_id']) for idx,r in source.items()}
    result = {}
    for idx, ship in source.items():
        original, edition = _BASE.get(idx, (idx, '原型'))
        base = source[original]
        if ship['edition_evidence'] != base['edition_evidence']:
            raise ValueError(f'Review variant {idx}: native models, traits or equipment differ from {original}')
        cost, hp = _cost_and_hp(base)
        batteries = COMBAT_PROFILES[ship['ship_id']].get('batteries', {})
        # Continuous all-guns-on-target DPM for the most damaging normal shell type.
        dpm = max((battery['dpm'] for battery in batteries.values()), default=0)
        attack = max(1, min(8, floor(dpm / 80_000 + .5))) if dpm else 0
        abilities, traits = _regular_kit(base), ()
        if original in _STARTERS:
            _, cost, hp, abilities, traits = _STARTERS[original]
        if 'crashCrew' in ship['native_abilities'] and 'hull_dcp' not in abilities:
            abilities += ('hull_dcp',)
        if ship['native_abilities'].get('scout') == native_gear.PRECISION_SPOTTER['variant']:
            abilities += ('precision_spotter',)
        if idx in native_gear.INSTRUCTIONS:
            effect = native_gear.INSTRUCTIONS[idx].effect
            if effect in instruction_rules.RANGED_SECONDARY and 'secondary' not in abilities:
                abilities += ('secondary',)
            if effect == 'ap_accuracy':
                abilities += instruction_rules.SUPPORT_KEYS
            abilities += ('combat_instruction',)
        if idx in native_gear.BURSTS and 'burst' not in abilities:
            abilities += ('burst',)
        mode = weapon_modes.profile(ship['ship_id'])
        if mode and mode['shots_count'] == 1:
            abilities += ('weapon_mode',)
        if idx == native_gear.LAFFEY:
            abilities = tuple(a for a in abilities if a not in ('smoke', 'repair_party')) + (
                'specialized_repair', 'auxiliary_support')
            if 'torpedo' in ship['weapon_types'] and 'torpedo' not in abilities:
                abilities += ('torpedo',)
            if 'asw' in ship['weapon_types'] and 'asw' not in abilities:
                abilities += ('asw',)
        if 'hydrophone' in ship['native_abilities']:
            abilities += ('hydrophone',)
        if 'submarineLocator' in ship['native_abilities']:
            abilities += ('sub_surveillance',)
        repair = REPAIR_PROFILES.get(ship['ship_id'], {}).get('selected')
        if repair and repair['timing'] == 'charged' and not {'repair_party', 'specialized_repair'}.intersection(abilities):
            smoke = {'smoke', 'fuel_smoke', 'creeping_smoke', 'short_smoke'}
            shares_smoke_slot = (repair['slot'] == ship['native_slots'].get('smokeGenerator')
                                 and bool(smoke.intersection(abilities)))
            if shares_smoke_slot and repair['choice_index'] == 0:
                abilities = tuple(key for key in abilities if key not in smoke) + ('repair_party',)
            elif not shares_smoke_slot:
                abilities += ('repair_party',)
        abilities = duel_timed.apply_kit(abilities, ship['ship_id'])
        sig = _signature(original)
        result[keys[idx]] = {field:ship[field] for field in
                             ('ship_id','ship_index','name','ship_class','nation','source_status','client_group')}
        result[keys[idx]].update(RATINGS[ship['ship_id']])
        result[keys[idx]].update(key=keys[idx], base_key=keys[original], base_ship_id=base['ship_id'],
                                edition=edition, cost=cost, attack=attack, hp=hp, abilities=abilities,
                                traits=traits, signature=sig, text=f"{sig['name']}：{sig['text']}")
    return result


HULLS = _make_hulls()
