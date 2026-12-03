"""Solo exercise fleets and policies that use only the active seat's legal actions."""
from dataclasses import dataclass
from itertools import combinations


DEFAULT_DIFFICULTY = 'cadet'
DEFAULT_SUPPORT = ('pursuit', 'repair', 'salvo', 'smoke', 'flare', 'salvo',
                   'watch_bill', 'relay_crew', 'crossfire', 'lifeboat')


@dataclass(frozen=True)
class ExerciseFleet:
    label: str
    ships: tuple[tuple[str, str], ...]
    honors: tuple[str, ...]
    support: tuple[str, ...]
    tactics: str


# The first six hulls form a playable fleet. Larger matches add hulls and
# honors in the same order, without changing the core of a training matchup.
EXERCISE_FLEETS = {
    'cadet': ExerciseFleet(
        '入门',
        (('tide', '白'), ('dusk', '白'), ('reef', '白'), ('wake', '绿'), ('meridian', '白'),
         ('citadel', '白'), ('daring', '绿'), ('cape', '白'), ('dawn', '白'), ('foam', '绿'),
         ('battery', '白'), ('shoal', '白')),
        ('achievement_account_age_2', 'achievement_low_tier_share', 'watch', 'achievement_low_account_damage'),
        ('pursuit', 'repair', 'salvo', 'smoke', 'flare', 'repair', 'watch_bill', 'pursuit', 'smoke', 'flare'),
        '每回合最多部署一舰、主动出手一次，主要用抢修和烟幕护舰。'),
    'standard': ExerciseFleet(
        '标准',
        (('tide', '绿'), ('dusk', '蓝'), ('reef', '蓝'), ('wake', '绿'), ('cape', '紫'),
         ('dawn', '蓝'), ('foam', '绿'), ('daring', '蓝'), ('solstice', '紫'), ('meridian', '蓝'),
         ('battery', '绿'), ('shoal', '蓝')),
        ('achievement_battle_frags', 'achievement_main_battery_accuracy', 'mines', 'bulwark'),
        DEFAULT_SUPPORT,
        '使用舰装争点，以齐射和反应牌支援舰队。'),
    'veteran': ExerciseFleet(
        '老练',
        (('daring', '紫'), ('dusk', '蓝'), ('reef', '蓝'), ('wake', '蓝'), ('cape', '紫'),
         ('dawn', '金'), ('foam', '紫'), ('meridian', '紫'), ('battery', '金'), ('squall', '紫'),
         ('flight', '金'), ('estuary', '紫')),
        ('achievement_steel_20', 'achievement_numbers_top10', 'achievement_battle_damage', 'achievement_account_age_10'),
        ('repair', 'salvo', 'salvo', 'watch_bill', 'relay_crew', 'relay_crew',
         'crossfire', 'lifeboat', 'crossfire', 'smoke'),
        '协调集火与装填，预留伏牌储备，并规避已探明的鱼雷。'),
}
DIFFICULTIES = tuple(EXERCISE_FLEETS)


def exercise_ships(difficulty, config, catalog):
    """Keep the coach's fleet and grade curve, filling restricted slots from the playable catalog."""
    plan = EXERCISE_FLEETS[difficulty]
    chosen, counts, seen = [], {}, set()
    preferred = [k for k, _ in plan.ships]
    for key in (*preferred, *catalog):
        ship = catalog.get(key)
        if ship is None or ship.kind != 'ship' or ship.ship_id in seen:
            continue
        cls = ship.ship_class
        if counts.get(cls, 0) >= config.class_limits.get(cls, config.ship_count):
            continue
        seen.add(ship.ship_id)
        counts[cls] = counts.get(cls, 0) + 1
        chosen.append((key, plan.ships[len(chosen)][1]))
        if len(chosen) == config.ship_count:
            return tuple(chosen)
    raise ValueError(f'{plan.label}陪练在当前舰种上限下仅能编入 {len(chosen)} 艘，需要 {config.ship_count} 艘')


def return_to_port(view):
    if not view.get('sector_battle'):
        return None
    seat = view['seat']
    own, enemy = view['players'][seat], view['players'][1-seat]
    ships = {ship['uid']: ship for ship in own['board']}
    # A badly damaged hull should leave a threatened station if its berth at home is available.
    threats = {ship.get('sector') for ship in enemy['board'] if not ship.get('hidden')}
    threats.update(wave.get('sector') for wave in view['torpedo_waves'] if wave['target_seat'] == seat)
    returns = [a for a in view['legal'] if a.get('point') == 'home' and a.get('contest')]
    candidates = [a for a in returns if ships[a['contest']]['sector'] in threats
                  and ships[a['contest']]['hp'] * 3 <= ships[a['contest']]['max_hp']]
    return min(candidates, key=lambda a: ships[a['contest']]['hp'], default=None)


def save_for_sortie(view, order):
    """Keep the chosen movement order affordable while considering preceding actions."""
    if not order or not view.get('sector_battle'):
        return view['legal']
    fee = view['conquest']['dispatch_cost'][order['contest']][order['point']]
    if not fee:
        return view['legal']
    player = view['players'][view['seat']]
    budget = player['energy'] - fee
    ships = {card['uid']:card for card in player['board'] + player['hand']}
    def affordable(action):
        card = ships.get(action.get('card'))
        if action['type'] == 'play':
            return card['play_cost'] <= budget
        if action['type'] == 'reposition':
            return budget >= 1 or any(status['key']=='swift_maneuver' for status in card['statuses'])
        if action['type'] == 'ability':
            return next(a['cost'] for a in card['abilities'] if a['key']==action['ability']) <= budget
        return True
    return [action for action in view['legal'] if affordable(action)]


def cadet_action(view):
    actions = view['legal']
    if view['phase'] == 'mulligan':
        return next(a for a in actions if not a['cards'])
    if view['phase'] == 'reaction':
        return next((a for a in actions if a['type']=='react'), actions[0])
    seat = view['seat']
    player, enemy = view['players'][seat], view['players'][1-seat]
    cards = {c['uid']: c for c in player['hand'] + player['board'] + enemy['board']}
    chart = view.get('conquest')
    order = None
    if chart:
        committed = {r['uid'] for r in chart['routes'][seat]}
        held = {p['name'] for p in chart['points'] if p['owner']==seat}
        orders = [a for a in actions if a.get('contest') and a['contest'] not in committed and a['point'] not in held]
        if orders:
            order = min(orders, key=lambda a: (cards[a['contest']]['hp']*3 <= cards[a['contest']]['max_hp'],
                                               chart['dispatch_eta'][a['contest']][a['point']]))
            actions = save_for_sortie(view, order)
    # Give a learner time to read one new deployment and one offensive action per turn.
    used = set()
    for event in reversed(view['events']):
        if event['type']=='turn':
            break
        if event['seat']==seat:
            used.add(event['type'])
    if 'deploy' not in used:
        for action in actions:
            if action['type']=='play' and cards[action['card']]['kind']=='ship':
                return action
    committed = bool(used.intersection(('attack','order','ability','torpedo_launch')))
    shots = [] if committed else [a for a in actions if a['type']=='attack']
    for shot in shots:
        if shot['target'] != 'flagship':
            return shot
    for action in actions:
        if action['type']=='set' and not player['trap']:
            return action
        if committed:
            continue
        if action['type']=='play' and cards[action['card']]['kind'] in ('order', 'achievement'):
            return action
        if action.get('ability') in ('repair_party','specialized_repair','secondary','squadron','asw'):
            return action
        if action.get('ability')=='torpedo' and len(action['lanes'])==1 and any(
                s['lane']==action['lanes'][0] and s.get('sector')==action.get('sector') for s in enemy['board']):
            return action
    if shots:
        return shots[0]
    if order:
        return order
    return next(a for a in actions if a['type']=='end')


def veteran_mulligan(view):
    hand = view['players'][view['seat']]['hand']
    hulls = [c for c in hand if c['kind']=='ship']
    command = view['players'][view['seat']]['opening_command']
    # Keep a pair that can deploy together and work different roles. Reserve a
    # useful opening order only when the two hulls leave command to play it.
    def opening(pair):
        cost = sum(c['cost'] for c in pair)
        return (cost<=command, len({c['ship_class'] for c in pair}), -max(0,cost-command),
                sum(c['attack'] + .4*c['hp'] for c in pair))
    retained = max(combinations(hulls,2), key=opening) if len(hulls)>1 else hulls
    keep = {c['uid'] for c in retained}
    if sum(c['cost'] for c in retained) < command:
        keep.update(c['uid'] for c in hand if c['key'] in ('salvo','lifeboat','watch_bill'))
    discard = sorted(c['uid'] for c in hand if c['uid'] not in keep)
    return next(a for a in view['legal'] if a['cards']==discard)


def veteran_action(view, base_priority, station):
    seat = view['seat']
    player, enemy = view['players'][seat], view['players'][1-seat]
    cards = {c['uid']: c for c in player['hand'] + player['board'] + enemy['board']}
    chart = view.get('conquest')
    at_stake = {r['uid'] for r in chart['routes'][1-seat] if r['arrived']} if chart else set()
    known_torpedoes = {lane for wave in view.get('torpedo_waves',()) if wave['target_seat']==seat and wave['eta']==1
                       for lane in wave['lanes']}
    lanes = {c['lane']:c for c in player['board']}
    potential = {}
    previews = view['attack_previews']
    for shooter, targets in previews.items():
        for target, pair in targets.items():
            if target != 'flagship':
                shells = pair['shells'].values() or [pair]
                potential.setdefault(target,{})[shooter] = max(s['damage'] for s in shells)
    needs_reserve = player['trap'] is not None and bool(player['board']) and bool(enemy['board'])

    def score(action):
        kind = action['type']
        card = cards.get(action.get('card'))
        target = action.get('target')
        baseline = base_priority(action)
        if kind=='attack' and target!='flagship':
            victim = cards[target]
            pair = previews[card['uid']][target]
            shot = pair['shells'][action['shell']] if 'shell' in action else pair
            damage = victim['hp']-shot['target_hp']
            taken = card['hp']-shot['attacker_hp']
            if damage==0 and not shot['can_ignite']:
                return -5
            sinks, lost = shot['target_hp']==0, shot['attacker_hp']==0
            supporting = sum(d for uid,d in potential[target].items() if uid!=card['uid'])
            finishable = not sinks and supporting>=shot['target_hp']
            # An intact counterbattery can only return fire once before reloading.
            # Leave the fragile shooter for the follow-up when a tougher unit can lead.
            if lost and not sinks and not finishable:
                return -8
            value = (54 + 3*damage - 2*taken + 24*sinks + 12*finishable
                     + (9 if target in at_stake else 0) + min(5,victim['attack'])
                     + (4 if shot['can_ignite'] and shot['target_hp']>0 else 0))
            if lost:
                value -= 34 + card['cost']
            if card['uid']==station and not (sinks or finishable):
                value -= 45
            return value
        if kind=='attack' and target=='flagship' and chart:
            if card['combat_profile']['salvo_power']>=enemy['hp']:
                return 64
            return -2 if card['uid']==station else 20 + min(8,card['attack'])
        if kind=='reposition' and card['lane'] in known_torpedoes and action['lane'] not in known_torpedoes:
            swap = lanes.get(action['lane'])
            if not swap or (swap['hp']>card['hp'] and not swap['guard']):
                return 98 if card['hp']<=3 else 72
        if kind=='play' and card['kind']=='ship':
            remaining = player['energy']-card['play_cost']
            pair = len(player['board'])<3 and any(other['kind']=='ship' and other['uid']!=card['uid']
                                                  and other['play_cost']<=remaining for other in player['hand'])
            return baseline + 9*pair + min(6,card['attack']) + (5 if not player['board'] else 0)
        if kind=='ability':
            ability = action['ability']
            gear = next(a for a in card['abilities'] if a['key']==ability)
            if ability in ('repair_party','specialized_repair','pooled_repair'):
                heal = (card.get('recovery') or {}).get('next_full_use') or 0
                if heal >= 2:
                    return 70+min(5,heal)
                if card['hp']>2:
                    return -2
            if ability=='torpedo' and baseline>0:
                return baseline + 10 + 6*sum(c['uid'] in at_stake and c['lane'] in action['lanes'] for c in enemy['board'])
            if needs_reserve and gear['cost']==player['energy'] and baseline<40:
                return -2
        if kind=='play' and needs_reserve and card['play_cost']==player['energy'] and baseline<35:
            return -2
        return baseline
    return max(view['legal'],key=score)


def veteran_sortie(view, ship, site, eta, holding, own_routes):
    chart, seat = view['conquest'], view['seat']
    if eta*2*chart['turn_cost_seconds'] > chart['remaining_seconds']:
        return -30
    if holding and holding['arrived'] and not any(
            r['uid']!=ship['uid'] and r.get('point')==holding['point'] for r in own_routes.values()):
        if any(r.get('point')==holding['point'] for r in chart['routes'][1-seat]):
            return -20
    if site['owner']==seat and not site['disputed'] and not any(
            r.get('point')==site['name'] for r in chart['routes'][1-seat]):
        return -12
    income = site['points_per_tick']/site['interval_seconds']
    # Capturing their scoring site also denies its income. Close to timeout,
    # favour points reachable now over a long transfer to a valuable site.
    return min(8, income*5)*(2 if site['owner']==1-seat else 1) / max(1,eta)
