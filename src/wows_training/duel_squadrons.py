"""Per-aircraft-group actions and readiness derived from selected native flight modules."""
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
from . import duel_aa
from . import duel_recovery as recovery
from . import duel_sectors
from . import duel_torpedoes as torpedoes
from .duel_card_rating import duel_probability_bonus
from .ship_traits import LATEST_SHIP_BUILD, _build_profiles


@dataclass(frozen=True)
class AirAction:
    group: str
    effect: str
    name: str
    text: str
    cost: int
    charges: int
    interval: int


@lru_cache(maxsize=None)
def air_detection_km(ship_id):
    hulls = _build_profiles(LATEST_SHIP_BUILD).get('ships', {}).get(str(ship_id), {}).get('units', {}).values()
    distances = {hull.get('air_detect') for hull in hulls if hull.get('group') == '_Hull'}
    if len(distances) == 1 and None not in distances:
        return round(distances.pop() * .9 * .9, 4)
    return None


@dataclass
class AirPatrol:
    side: int
    carrier: str
    ability: str
    sector: str
    strike_available: bool = True


def spotted_from_air(chart, side, ship):
    # Recon aircraft cannot see through a cloud or into the water column.
    gear = ship.equipment
    if chart.in_reserve(side, ship) or gear.submerged or gear.smoke_cover or gear.hidden:
        return False
    radius = air_detection_km(ship.spec.ship_id)
    if radius is None:
        return False
    point = chart._position(side, ship.uid)
    return any(p.side != side and chart.actual_sector(side, ship) == p.sector
               and chart.sectors.distance_km(chart.sectors.center(side, p.sector), point) <= radius
               for p in chart.air_patrols)


def launch_keys(ship):
    gear = ship.equipment
    if gear.hangar:
        return [wing['launch'] for wing in gear.hangar.groups.values()]
    return ['flight'] if 'flight' in gear.charges else []


def sector_orders(game, seat, player, actions):
    chart = game.conquest
    if not chart or not getattr(chart, 'sectors', None):
        return actions
    fleet = [(ship, launch_keys(ship)) for ship in player.board]
    launches = {(ship.uid, key) for ship, keys in fleet for key in keys}
    if not launches:
        return actions
    enemy = game._players[1-seat]
    result = [a for a in actions if (a.get('card'), a.get('ability')) not in launches]
    for ship, keys in fleet:
        if chart.in_reserve(seat, ship):
            continue
        gear = ship.equipment
        for key in keys:
            base = dict(type='ability', card=ship.uid, ability=key)
            patrol = next((p for p in chart.air_patrols if p.carrier==ship.uid and p.ability==key), None)
            if patrol:
                if patrol.strike_available:
                    result.extend(dict(base, target=c.uid) for c in enemy.board if c.equipment.air_target
                                  and chart.spotted(1-seat, c, game._players) and chart.actual_sector(1-seat, c) == patrol.sector)
                continue
            if gear.hangar and (gear.hangar.flown or gear.hangar.active not in (None, gear.hangar.actions[key].group)):
                continue
            if gear.charges[key]>0 and not gear.cooldowns[key] and key not in gear.opening_wait and player.energy>=gear.definition(key).cost:
                result.extend(dict(base, sector=z) for z in chart.sectors.zones if z != 'home')
    return result


def torpedo_forecast(game, seat, carrier, key, target):
    chart = game.conquest
    hangar = carrier.equipment.hangar
    if not game.sector_battle or target is None or not hangar or key not in hangar.actions:
        return None
    group = hangar.actions[key].group
    wing = hangar.groups[group]
    if wing['kind'] != 'Bomber' or wing['launch'] != key:
        return None
    patrol = next((p for p in chart.air_patrols if p.carrier == carrier.uid and p.ability == key),None)
    if not patrol:
        return None
    # Patrols occupy the reconnaissance center of the attacked sector. Measure the
    # local approach, independent of the carrier's remote position or a sealed route.
    start = chart.sectors.center(1-seat,patrol.sector)
    end = chart._position(1-seat,target.uid)
    km = chart._distance(*start,*end)
    section, angle = torpedoes.impact_section(chart,start,end,chart.heading_deg(1-seat,target))
    forecast = duel_sectors.accuracy_forecast(1.,target,km,torpedo=True,
                                              hit_bonus=duel_probability_bonus(carrier.spec.rarity)[0])
    impact = torpedoes.impact_damage(2,carrier.ordnance_bonus,target,section)
    absorbed = int(bool(impact['amount'] and target.equipment.air_cover and group not in hangar.evasion))
    damage = impact.pop('amount') - absorbed
    return dict(forecast,**impact,torpedo_section=section,torpedo_aspect_deg=angle,torpedo_air_cover_saved=absorbed,
                chart_distance_km=round(km,2),damage=damage,
                expected_damage=round(min(damage,target.hp)*forecast['hit_chance'],2))


def air_weapon_forecast(game, seat, carrier, key, target):
    hangar = carrier.equipment.hangar
    action = hangar.actions.get(key) if hangar else None
    if key != 'flight' and (not action or action.effect != 'squadron'):
        return None
    torpedo = torpedo_forecast(game,seat,carrier,key,target)
    if torpedo:
        return dict(torpedo, air_torpedo=True)
    group = action.group if action else None
    role = hangar.groups[group]['kind'] if action else None
    damage = (1 if target is None or role in ('Fighter','Skip') else 2) + carrier.ordnance_bonus
    if target is not None:
        if role == 'Bomber':
            damage += int(target.equipment.pinged) - 2*int(target.equipment.hydro)
        elif role == 'Dive' and 'armor' in target.equipment.traits:
            damage += 1
        if target.equipment.air_cover and (not hangar or group not in hangar.evasion):
            damage -= 1
    damage = max(0, damage)
    forecast = duel_sectors.guaranteed_forecast(target,hit_bonus=duel_probability_bonus(carrier.spec.rarity)[0])
    hp = target.hp if target is not None else game._players[1-seat].hp
    return dict(forecast, damage=damage, expected_damage=round(min(damage,hp)*forecast['hit_chance'],2))


LAUNCH = {
    'Bomber': ('航空鱼雷', '基础鱼雷伤害 2 点。海图分区按目标机动判定命中，侧舷入射可受舰中防雷减伤。命中时声呐标定增加 1 点，水声准备最多抵消 2 点。'),
    'Dive': ('俯冲轰炸', '造成 2 点航空伤害。若目标有重装防护，则增加 1 点。'),
    'Fighter': ('火箭攻击', '暂时解除目标的烟幕遮蔽，并造成 1 点航空伤害。'),
    'Skip': ('跳弹轰炸', '造成 1 点航空伤害，再对其一艘符合出击条件的相邻舰造成 1 点航空伤害，优先左邻。'),
}
GEAR = {
    'healForsage': ('air_cooling','引擎冷却','立即结束本中队的出击冷却。每艘航母每个己方回合最多出击 1 次。'),
    'planeTacticalFighters': ('patrol','巡逻战斗机','使一艘友舰获得空中掩护。下次遭到航空攻击时，伤害减少 1 点。若为航母中队出击，还会拦截该中队。'),
    'activeManeuvering': ('air_evade','规避机动','本中队下次出击时穿过目标的空中掩护，免受此次减伤和拦截。'),
    'tacticalFireExtinguishing': ('air_dcp','空投应急支援','扑灭另一艘友方水面舰的火灾、封堵进水，并清除水雷和声呐标定。'),
    'tacticalBuffHeal': ('air_repair','空投维修支援','为另一艘受损的友方水面舰恢复最多 2 点耐久。'),
    'planeSmokeGenerator': ('air_smoke','航空布烟','为一艘可见友舰提供针对本舰的航空烟幕，并解除其掩护。该舰主动攻击或下个己方回合开始时散烟。'),
}


@lru_cache(maxsize=1)
def _records():
    return json.loads(Path(__file__).with_name('duel_squadron_metadata.json').read_text(encoding='utf8'))['ships']


@lru_cache(maxsize=None)
def flight_deck(ship_id):
    """Fixed selected aircraft; upgrades and regional variants remain accessible in source metadata."""
    groups, actions = {}, {}
    for plane in _records().get(ship_id, ()):
        if not plane['selected']:
            continue
        group = plane['index']
        role = plane['type']
        title, detail = LAUNCH[role]
        # The first launch keeps the original seed/interaction key used by the training client.
        launch = 'air_'+group.lower()+'_launch' if groups else 'squadron'
        groups[group] = dict(key=group, name=plane['type_label'], kind=role, aircraft=plane['name'], launch=launch)
        actions[launch] = AirAction(group,'squadron',title,
            '选择一艘水面敌舰或一艘已探测的潜望镜深度敌艇。'+detail+
            '敌方无掩护舰时，也可改为对旗舰造成 1 点伤害。每次出击消耗 1 点战备。',2,2,2)
        for slot in plane['slots']:
            # Only one authored option per native slot in the mounted module.
            choice = next((c for c in slot['choices'] if c['type'] in GEAR), None)
            if choice is None:
                continue
            effect, label, text = GEAR[choice['type']]
            key = 'air_'+group.lower()+'_'+effect
            limit = 2 if effect in ('patrol','air_evade','air_cooling') else 1
            if type(choice.get('charges')) is int and choice['charges'] >= 0:
                limit = min(limit,choice['charges'])
            if limit:
                actions[key] = AirAction(group,effect,label,text,1,limit,1)
    return groups, actions


class Hangar:
    def __init__(self, ship_id):
        self.groups, self.actions = flight_deck(ship_id)
        self.active = self.flown = None
        self.smoke_laid = False
        self.evasion = set()
        self.suppressed = set()

    def refresh(self, charges, cooldowns, recovery_debt):
        for group, record in self.groups.items():
            if self.flown != group:
                launch = record['launch']
                if launch in recovery_debt and charges[launch] < 2:
                    recovery_debt.remove(launch)
                else:
                    charges[launch] = min(2, charges[launch]+1)
            if not cooldowns[record['launch']]:
                self.suppressed.discard(group)
        self.active = self.flown = None
        self.smoke_laid = False

    def view(self, equipment):
        return [dict(**record, readiness=equipment.charges[record['launch']], max_readiness=2,
                     active=group == self.active, flown=group == self.flown, evasion=group in self.evasion,
                     suppressed=group in self.suppressed)
                for group,record in self.groups.items()]

    def targets(self, key, carrier, allies, enemies):
        action = self.actions[key]
        equipment = carrier.equipment
        if self.active and self.active != action.group:
            return []
        effect = action.effect
        launch = self.groups[action.group]['launch']
        if effect == 'squadron':
            if self.flown:
                return []
            return [u.uid for u in enemies if u.equipment.air_target] + (
                [] if any(e.guard for e in enemies) else ['flagship'])
        if effect == 'patrol':
            return [u.uid for u in allies if not u.equipment.air_cover]
        if effect == 'air_smoke':
            return [u.uid for u in allies if not u.equipment.hidden]
        if effect == 'air_cooling':
            return [None] if not self.flown and equipment.cooldowns[launch] and equipment.charges[launch] else []
        if effect == 'air_evade':
            return [None] if not self.flown and action.group not in self.evasion else []
        if effect == 'air_dcp':
            return [c.uid for c in allies if c is not carrier and c.spec.ship_class != 'SS'
                    and (c.mined or c.equipment.pinged or c.burn_turns or c.flood_turns)]
        if effect == 'air_repair':
            return [c.uid for c in allies if c is not carrier and c.spec.ship_class != 'SS' and c.hp < c.spec.hp]
        raise ValueError(f'未知的中队装备 {effect}')

    def activate(self, game, seat, carrier, action_key, target):
        action = self.actions[action_key]
        equipment = carrier.equipment
        group = self.active = action.group
        record = self.groups[group]
        launch = record['launch']
        if action.effect == 'squadron':
            self.flown = group
            role = record['kind']
            forecast = air_weapon_forecast(game,seat,carrier,action_key,target)
            drop = forecast.get('air_torpedo',False)
            if drop:
                hit_details = dict(duel_sectors.resolve_accuracy(forecast,game._rng.random()),
                                   air_torpedo=True,torpedo_hit_chance=forecast['hit_chance'],
                                   **{k:forecast[k] for k in ('base_hit_chance','hit_chance','evasion_chance',
                                                             'hit_bonus','evasion_bonus','accuracy_bonus',
                                                             'evasion_offset','chart_distance_km')})
            else:
                hit_details = duel_sectors.roll_guaranteed(forecast,game._rng)
            missed = hit_details.get('missed',False)
            if target is not None:
                if not missed:
                    if role == 'Bomber':
                        target.equipment.pinged = target.equipment.hydro = False
                    elif role == 'Fighter':
                        target.equipment.reveal_smoke()
                    if drop:
                        hit_details.update((k,v) for k,v in forecast.items() if k.startswith('torpedo_'))
                if target.equipment.air_cover:
                    target.equipment.air_cover = False
                    if group not in self.evasion:
                        equipment.charges[launch] = max(0, equipment.charges[launch]-1)
                        equipment.cooldowns[launch] += 1
                        self.suppressed.add(group)
                        game._event('status', 1-seat, f"{record['aircraft']} 遭到战斗机拦截",
                                    key='intercept', card=target.uid,target=carrier.uid)
            self.evasion.discard(group)
            duel_aa.defend(game, seat, carrier, launch, target, group)
            game._hit(seat,1-seat,target,0 if missed else forecast['damage'],source=carrier.uid,
                      impact='torpedo' if role == 'Bomber' else 'air',**hit_details)
            if role == 'Skip' and target is not None and not missed:
                chart = game.conquest
                fleet = game._players[1-seat].board
                if chart and getattr(chart, 'sectors', None):
                    patrol = next(p for p in chart.air_patrols if p.carrier == carrier.uid and p.ability == launch)
                    fleet = [c for c in fleet if c.sector == target.sector and
                             chart.actual_sector(1-seat, c) == patrol.sector and
                             chart.spotted(1-seat, c, game._players)]
                enemies = torpedoes.occupied_lanes(fleet, target.sector)
                i = enemies.index(target)
                neighbor = next((enemies[j] for j in (i-1,i+1) if 0 <= j < len(enemies)
                                 and enemies[j] and enemies[j].equipment.air_target), None)
                if neighbor is not None:
                    splash = duel_sectors.guaranteed_forecast(
                        neighbor,hit_bonus=duel_probability_bonus(carrier.spec.rarity)[0])
                    outcome = duel_sectors.roll_guaranteed(splash,game._rng)
                    game._hit(seat,1-seat,neighbor,0 if outcome.get('missed') else 1,
                              source=carrier.uid,impact='air',**outcome)
        elif action.effect == 'patrol':
            target.equipment.air_cover = True
        elif action.effect == 'air_smoke':
            self.smoke_laid = True
            target.equipment.smoke = 'smoke'
            target.guard = False
        elif action.effect == 'air_cooling':
            equipment.cooldowns[launch] = 0
            self.suppressed.discard(group)
        elif action.effect == 'air_evade':
            self.evasion.add(group)
        elif action.effect == 'air_repair':
            amount = recovery.repair_ship(target, cap=2)
            game._event('heal',seat,f'{target.spec.name} 收到空投补给，回复 {amount} 耐久',
                        card=carrier.uid, target=target.uid, target_seat=seat, amount=amount)
        elif action.effect == 'air_dcp':
            target.equipment.pinged = False
            target.mined = False
            target.burn_turns = target.flood_turns = 0
