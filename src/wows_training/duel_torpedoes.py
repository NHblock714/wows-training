"""Fixed fleet lanes and turn-based travel for surface and submarine torpedo salvos."""
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import combinations
import json
from pathlib import Path
from . import duel_sectors, duel_timed
from .duel_card_rating import duel_probability_bonus
from .duel_match import max_lane_gap, reload_turns


LANES = 4
MAX_TORPEDO_LANES = 3
MOVE_COST = 1
_FALLBACK_SPEED = 62
_FALLBACK_TUBES = 4
_CLASSES = {'Destroyer':'DD', 'Cruiser':'CA', 'Battleship':'BB', 'AirCarrier':'CV', 'Submarine':'SS'}


@lru_cache(maxsize=1)
def _native_profiles():
    path = Path(__file__).with_name('duel_torpedo_metadata.json')
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding='utf8'))['ships']


@lru_cache(maxsize=1)
def _belt_ratings():
    return json.loads(Path(__file__).with_name('duel_torpedo_protection.json').read_bytes())['ships']


def torpedo_protection(ship_id):
    return _belt_ratings().get(str(ship_id))


@dataclass
class LauncherBattery:
    """One broadside's ready launchers share a continuous loader across its two ammunition types."""
    capacity: int
    reload_seconds: float
    ready: int
    switch_turns: int
    elapsed: float = 0.
    ammo_index: int = 0
    switch_remaining_turns: int = 0
    fired_this_turn: bool = False

    def advance_loading(self, seconds):
        if self.ready < self.capacity:
            completed, self.elapsed = divmod(self.elapsed + seconds, self.reload_seconds)
            self.ready = min(self.capacity, self.ready + int(completed))
            if self.ready == self.capacity:
                self.elapsed = 0.


def battery_for(ship_id):
    row = _native_profiles().get(ship_id, {})
    fitted = row.get('switchable_battery')
    if fitted:
        capacity = fitted['launchers_per_group']
        return LauncherBattery(capacity, row['reload_seconds'], capacity, reload_turns(fitted['switch_seconds']))
    return None


@lru_cache(maxsize=None)
def _ammunition(ship_id):
    row = _native_profiles().get(ship_id, {})
    profiles = row.get('profiles') or [{}]
    stock = profiles[0]
    # Other modules are port refits. Only a battery with an in-battle selector can use another round.
    options = [stock]
    if row.get('switchable_battery'):
        options = [p for p in profiles if p['component'] == stock['component'] and p['unit'] == stock['unit']]
    result = []
    for item in options:
        rounds = item.get('ammo') or [{}]
        km = min((a['range_km'] for a in rounds if a.get('range_km')), default=row.get('range_km'))
        speed = item.get('speed_knots', row.get('speed_knots'))
        excluded = set.intersection(*(set(a.get('excluded_classes', ())) for a in rounds))
        deep = all(a.get('deep_water') for a in rounds)
        damage = min((a['native_max_damage'] for a in rounds if a.get('native_max_damage')),
                     default=row.get('native_max_damage'))
        knots = speed or _FALLBACK_SPEED
        result.append(dict(index=item.get('ammunition_index', 0), name='深水鱼雷' if deep else '普通鱼雷',
                           deep_water=bool(deep), range_km=km, max_lane_gap=max_lane_gap(km), speed_knots=speed,
                           arrival_turns=1 if knots >= 70 else 2 if knots >= 58 else 3, native_max_damage=damage,
                           excluded_target_classes=sorted(_CLASSES[c] for c in excluded if c in _CLASSES)))
    return result


def _lane_power(native,width):
    return (native or 14000) / 7000 * (1,.75,.45)[width-1]


def _card_damage(power,bonus):
    return max(1,int(power+.5)) + bonus


def impact_section(chart, start, end, heading):
    if start == end:
        return 'unknown', None
    bearing = chart._bearing(end[0]-start[0],end[1]-start[1])
    # Fold the impact direction about the hull's fore-and-aft axis. A beam approach
    # intersects the side belt; both bow-on and stern-on approaches strike the ends.
    aspect = round(abs((bearing - heading + 90.) % 180. - 90.),1)
    return ('midship' if aspect >= 45. else 'ends'), aspect


def impact_damage(power, bonus, target, section):
    belt = torpedo_protection(target.spec.ship_id) if section == 'midship' else 0 if section == 'ends' else None
    raw = _card_damage(power,bonus)
    protected = _card_damage(power*(1.-(belt or 0)/100.),bonus)
    marked = int(target.equipment.pinged)
    hydro = min(protected+marked, 2) if target.equipment.hydro else 0
    return dict(amount=protected+marked-hydro, torpedo_protection_pct=belt,
                torpedo_protection_saved=raw-protected if belt is not None else None,
                torpedo_hydro_saved=hydro, torpedo_ping_bonus=marked)


def profile(card):
    evidence = _native_profiles().get(card.spec.ship_id, {})
    count = evidence.get('salvo_tubes')
    tubes = count or _FALLBACK_TUBES
    width = min(MAX_TORPEDO_LANES, 1 + (tubes >= 6) + (tubes >= 12) + int(card.equipment.reload_spread))
    battery = card.equipment.torpedo_battery
    options = [dict(item, excluded_target_classes=list(item['excluded_target_classes']),
                    damage_by_width=[_card_damage(_lane_power(item['native_max_damage'],w),
                                                  card.ordnance_bonus if w==1 else 0) for w in (1,2,3)])
               for item in _ammunition(card.spec.ship_id)]
    selected = options[battery.ammo_index if battery else 0]
    result = dict(selected, salvo_tubes=count, ammo_name=selected['name'], ammo_index=selected['index'],
                  accuracy_curve=dict(duel_sectors.TORPEDO_ACCURACY),
                  ammo_options=options, reload_turns=reload_turns(evidence.get('reload_seconds') or 60),
                  reload_seconds=evidence.get('reload_seconds'), reload_spread=card.equipment.reload_spread,
                  max_lanes=min(width, battery.ready) if battery else width)
    # Keep the ability's display name separate from its loaded ammunition.
    del result['name'], result['index']
    if battery:
        native = evidence['switchable_battery']
        result['battery'] = dict(native, ready_launchers=battery.ready,
                                 reload_remaining_s=battery.reload_seconds-battery.elapsed if battery.ready < battery.capacity else 0,
                                 switch_turns=battery.switch_turns,
                                 switch_remaining_turns=battery.switch_remaining_turns, fired_this_turn=battery.fired_this_turn)
    return result


def occupied_lanes(board, sector='home'):
    slots = [None] * LANES
    unplaced = []
    for card in board:
        if getattr(card, 'sector', 'home') != sector:
            continue
        if type(card.lane) is int and 0 <= card.lane < LANES and slots[card.lane] is None:
            slots[card.lane] = card
        else:
            unplaced.append(card)
    for lane, card in zip((i for i, ship in enumerate(slots) if ship is None), unplaced):
        slots[lane] = card
    return slots


def lane_of(card, board):
    return occupied_lanes(board, getattr(card, 'sector', 'home')).index(card)


def _set_positions(player, slots, sector='home'):
    for lane, card in enumerate(slots):
        if card:
            card.lane = lane
    player.board[:] = [card for card in player.board if getattr(card, 'sector', 'home') != sector] + [card for card in slots if card]


def deploy(player, card):
    slots = occupied_lanes(player.board)
    slots[slots.index(None)] = card
    _set_positions(player, slots)


def moves(player, sector='home'):
    if player.repositioned:
        return []
    slots = occupied_lanes(player.board, sector)
    return [dict(type='reposition', card=ship.uid, lane=dest)
            for source, ship in enumerate(slots) if ship and ship.equipment.depth != 'deep'
            and (ship.equipment.free_reposition or player.energy >= MOVE_COST
                 or getattr(player, 'withdraw_open', False) and duel_timed.armed(ship.equipment, 'timed_boost'))
            for dest, other in enumerate(slots)
            if dest != source and (not other or other.equipment.depth != 'deep')]


def reposition(game, seat, uid, lane):
    player = game._players[seat]
    mover = next(ship for ship in player.board if ship.uid == uid)
    sector = mover.sector
    slots = occupied_lanes(player.board, sector)
    source = next(i for i, ship in enumerate(slots) if ship and ship.uid == uid)
    mover, other = slots[source], slots[lane]
    cost = 0 if mover.equipment.free_reposition else MOVE_COST
    mover.guard = False
    if other:
        other.guard = False
    if cost and not mover.equipment.submerged and (game.sector_battle or mover.combat_profile['maneuver'] == 'high'):
        mover.equipment.evading = True
    slots[source], slots[lane] = other, mover
    _set_positions(player, slots, sector)
    for ship in player.board:
        ship.equipment.free_reposition = False
    player.energy -= cost
    player.repositioned = True
    game._sync_screens_and_sensors()
    game._event('reposition', seat, f'{mover.spec.name} 转入 {lane+1} 号舰位',
                card=uid, lane=lane, former_lane=source, swap_card=other.uid if other else None, cost=cost)


def aim_lanes(card, allies, enemies, stats=None, unseen=()):
    origin = lane_of(card, allies)
    distance = (stats or profile(card))['max_lane_gap']
    lanes = [lane for lane in range(LANES) if abs(lane-origin) <= distance]
    if card.equipment.depth != 'deep':
        return lanes
    spotter = any(not ship.equipment.submerged for ship in allies)
    slots = occupied_lanes(enemies)
    result = []
    for lane in lanes:
        ship = slots[lane]
        if ship is None:
            if spotter:
                result.append(lane)
            continue
        gear = ship.equipment
        if gear.detected or gear.contact or gear.pinged or spotter and not gear.hidden and ship.uid not in unseen:
            result.append(lane)
    return result


def shots(card, player, enemy, unseen=()):
    battery = card.equipment.torpedo_battery
    if battery and (battery.fired_this_turn or battery.switch_remaining_turns or not battery.ready):
        return []
    stats = profile(card)
    allowed = aim_lanes(card, player.board, enemy.board, stats, unseen)
    limit = min(len(allowed), stats['max_lanes'])
    return [dict(type='ability', card=card.uid, ability='torpedo', lanes=list(lanes))
            for width in range(1, limit+1) for lanes in combinations(allowed, width)]


def _identified_berth(game, side, target):
    route = game.conquest.passages[side].get(target.uid) if target else None
    if target and (not route or route.arrived) and game.conquest.spotted(side,target,game._players):
        return target
    return None


def _sector_forecast(chart, side, target, start, end, km, range_km, native, bonus, excluded, can_hit_deep, *,
                     hit_bonus):
    base = duel_sectors.torpedo_hit_chance(km,range_km)
    # A reserved destination is private while a ship is sailing. Only identify a
    # visible hull actually berthed at the aimed slot, never a contact or last sighting.
    forecast = duel_sectors.accuracy_forecast(base,target,km,torpedo=True,hit_bonus=hit_bonus)
    if not target:
        return dict(forecast, evasion_chance=None, evasion_bonus=None)
    eligible = target.spec.ship_class not in excluded and (target.equipment.depth != 'deep' or can_hit_deep)
    section, angle = impact_section(chart,start,end,chart.heading_deg(side,target))
    damages = [impact_damage(_lane_power(native,w),bonus if w==1 else 0,target,section) for w in (1,2,3)]
    forecast.update(target=target.uid, target_eligible=eligible, torpedo_section=section,
                    torpedo_aspect_deg=angle, torpedo_protection_pct=damages[0]['torpedo_protection_pct'],
                    damage_by_width=[d['amount'] if eligible else 0 for d in damages],
                    torpedo_protection_saved_by_width=[d['torpedo_protection_saved'] for d in damages])
    if not eligible:
        forecast['hit_chance'] = 0.
    return forecast


def sector_aim(game, seat, card, stats, *, forecast=True):
    chart = game.conquest
    if chart.in_reserve(seat, card):
        return {}
    start = chart._position(seat, card.uid)
    ally_spots = any(not ship.equipment.submerged for ship in game._players[seat].board)
    needs_contact = card.equipment.depth == 'deep' and not ally_spots
    source_zone = chart.actual_sector(seat,card)
    result = {}
    for zone in chart.sectors.zones:
        if zone == 'home' or not duel_sectors.firing_neighbor(chart, source_zone, zone):
            continue
        choices = {}
        slots = occupied_lanes(game._players[1-seat].board,zone) if forecast or needs_contact else ()
        for lane in range(LANES):
            end = chart.sectors.slot_position(1-seat,zone,lane)
            km = chart._distance(*start,*end)
            if km > (stats['range_km'] or 5.):
                continue
            target = _identified_berth(game,1-seat,slots[lane]) if slots else None
            if needs_contact and not target:
                continue
            choices[lane] = {}
            if forecast:
                deep = card.equipment.submerged and target and target.equipment.detected
                choices[lane] = dict(distance_km=round(km,2),eta=duel_sectors.travel_turns(km,stats['speed_knots']),
                                     **_sector_forecast(chart,1-seat,target,start,end,km,stats['range_km'],
                                        stats['native_max_damage'],card.ordnance_bonus,stats['excluded_target_classes'],deep,
                                        hit_bonus=duel_probability_bonus(card.spec.rarity)[0]))
        if choices:
            result[zone] = choices
    return result


def sector_shots(game,seat,card):
    battery = card.equipment.torpedo_battery
    if battery and (battery.fired_this_turn or battery.switch_remaining_turns or not battery.ready):
        return []
    stats = profile(card)
    return [dict(type='ability',card=card.uid,ability='torpedo',sector=zone,lanes=list(group))
            for zone,allowed in sector_aim(game,seat,card,stats,forecast=False).items()
            for width in range(1,min(len(allowed),stats['max_lanes'])+1) for group in combinations(allowed,width)]


@dataclass
class Wave:
    id: int
    owner: int
    source_uid: str
    source_name: str
    due: int
    lanes: tuple
    deep_lanes: tuple
    excluded_target_classes: tuple
    damage: int
    detected_lanes: set
    ammo_name: str
    deep_water: bool
    range_km: float | None
    speed_knots: float | None
    origin: tuple | None
    dispatched: bool
    source_lane: int
    native_damage: int | None
    ordnance_bonus: int
    hit_bonus: float = 0.
    sector: str | None = None
    elapsed: int = 0
    targets: dict = field(default_factory=dict)
    previous_ships: dict = field(default_factory=dict)
    spent_lanes: set = field(default_factory=set)
    aim_rolls: dict = field(default_factory=dict)
    missed_ships: set = field(default_factory=set)


def launch(game, seat, card, lanes, sector=None):
    attacker, defender = game._players[seat], game._players[1-seat]
    stats = profile(card)
    lanes = tuple(lanes)
    ammo = card.equipment.definition('torpedo')
    attacker.energy -= ammo.cost
    battery = card.equipment.torpedo_battery
    if battery:
        battery.ready -= len(lanes)
        battery.fired_this_turn = True
    else:
        card.equipment.cooldowns['torpedo'] = stats['reload_turns']
    card.equipment.reload_spread = False
    opponents = occupied_lanes(defender.board,sector or 'home')
    deep_lanes = tuple(lane for lane in lanes if card.equipment.submerged and opponents[lane]
                       and opponents[lane].equipment.depth == 'deep' and opponents[lane].equipment.detected
                       and (not sector or _identified_berth(game,1-seat,opponents[lane])))
    damage = stats['damage_by_width'][len(lanes)-1]
    game._wave_serial += 1
    chart = game.conquest
    origin = chart.torpedo_origin(seat, card.uid) if chart else None
    wave = Wave(game._wave_serial, seat, card.uid, card.spec.name, defender.turns + stats['arrival_turns'],
                lanes, deep_lanes, tuple(stats['excluded_target_classes']), damage, set(), stats['ammo_name'],
                stats['deep_water'], stats['range_km'], stats['speed_knots'], origin,
                bool(chart and card.uid in chart.passages[seat]), lane_of(card, attacker.board),
                stats['native_max_damage'], card.ordnance_bonus, hit_bonus=duel_probability_bonus(card.spec.rarity)[0])
    if sector is not None:
        wave.sector = sector
        wave.targets = {lane:chart.sectors.slot_position(1-seat,sector,lane) for lane in lanes}
        wave.aim_rolls = {lane:game._rng.random() for lane in lanes}
        eta = max(duel_sectors.travel_turns(chart._distance(*origin,*pos),wave.speed_knots) for pos in wave.targets.values())
        wave.due = defender.turns + eta
        wave.previous_ships = {ship.uid:chart._position(1-seat,ship.uid) for ship in defender.board}
    else:
        eta = stats['arrival_turns']
    game._torpedo_waves.append(wave)
    forecasts = {lane:_wave_forecast(game,wave,lane)['hit_chance'] for lane in lanes} if sector else {}
    game._event('torpedo_launch', seat, f'{card.spec.name} 发射鱼雷，预计 {eta} 回合后抵达',
                card=card.uid, key='torpedo', wave_id=wave.id, eta=eta, lane_count=len(lanes),
                **({'sector':sector,'hit_chances':forecasts} if sector else {}))


def _wave_forecast(game,wave,lane):
    end = wave.targets[lane]
    km = game.conquest._distance(*wave.origin,*end)
    side = 1-wave.owner
    target = _identified_berth(game,side,occupied_lanes(game._players[side].board,wave.sector)[lane])
    forecast = _sector_forecast(game.conquest,side,target,wave.origin,end,km,wave.range_km,
                                wave.native_damage,wave.ordnance_bonus,wave.excluded_target_classes,lane in wave.deep_lanes,
                                hit_bonus=wave.hit_bonus)
    if 'damage_by_width' in forecast:
        forecast['damage_on_hit'] = forecast['damage_by_width'][len(wave.lanes)-1]
    return forecast


def reveal_incoming(game, seat, covered_lanes, sector=None, *, wave_id=None):
    if not covered_lanes:
        return
    for wave in game._torpedo_waves:
        if wave.sector != sector or wave_id is not None and wave.id != wave_id:
            continue
        contacts = covered_lanes.intersection(wave.lanes) - wave.detected_lanes - wave.spent_lanes
        if wave.owner != seat and contacts:
            wave.detected_lanes.update(contacts)
            game._event('torpedo_detected', seat, '水声搜索发现来袭鱼雷航迹',
                        key='hydro', wave_id=wave.id, target_seat=seat)


def public_waves(game, seat):
    waves = []
    for wave in game._torpedo_waves:
        target = 1 - wave.owner
        own = seat == wave.owner
        visible = list(wave.lanes) if own else sorted(wave.detected_lanes) if seat == target else []
        if wave.sector is not None:
            visible = [lane for lane in visible if lane not in wave.spent_lanes]
        if not visible:
            continue
        eta = wave.due - game._players[target].turns + int(game.active == target)
        source_identified = own or not game.conquest or any(
            c.uid == wave.source_uid and game.conquest.spotted(wave.owner,c,game._players)
            for c in game._players[wave.owner].board)
        tracks = []
        if wave.sector is not None:
            eta = 1
            for lane in visible:
                pos = wave_position(game,wave,lane)
                end = wave.targets[lane]
                distance = game.conquest._distance(*pos,*end)
                lane_eta = duel_sectors.travel_turns(distance,wave.speed_knots)
                eta = max(eta,lane_eta)
                track = dict(lane=lane, position=[round(n,4) for n in pos])
                if own:
                    track.update(start=list(wave.origin),end=list(end),eta=lane_eta,**_wave_forecast(game,wave,lane))
                tracks.append(track)
        waves.append(dict(id=wave.id, owner=wave.owner, target_seat=target, eta=max(1, eta),
                          lane_count=len(visible), revealed=bool(wave.detected_lanes),
                          source_name=wave.source_name if source_identified else None, lanes=visible, damage=wave.damage if own else None,
                          deep_lanes=[i for i in wave.deep_lanes if i in visible],
                          excluded_target_classes=list(wave.excluded_target_classes) if own else [],
                          **({'sector':wave.sector,'tracks':tracks} if wave.sector is not None else {}),
                          **(dict(ammo_name=wave.ammo_name, deep_water=wave.deep_water,
                                  range_km=wave.range_km, speed_knots=wave.speed_knots) if own else {})))
    return waves


def visible_event(event, seat):
    if event['type'] == 'torpedo_detected' and event['seat'] != seat:
        return None
    if seat is None and event['type'] in ('torpedo_arrival', 'torpedo_miss', 'torpedo_evaded'):
        return None
    if event.get('seat') != seat and (event['type'] == 'torpedo_launch' or
            event.get('ability') in ('torpedo_reload', 'torpedo_switch') or event.get('concealed')):
        return None
    if event['type'] == 'torpedo_arrival':
        visible = event['lanes'] if event['seat'] == seat else event['detected_lanes']
        result = event.copy()
        result.pop('detected_lanes')
        result['lanes'] = visible
        return result
    return event


def _strike(game, wave, seat, lane, target, forecast=None, heading=None):
    gear = target.equipment
    section, angle = (impact_section(game.conquest,wave.origin,wave.targets[lane],heading) if wave.sector else
                      ('midship' if abs(wave.source_lane-lane) >= 2 else 'ends', None))
    width = len(wave.lanes)
    impact = impact_damage(_lane_power(wave.native_damage,width),wave.ordnance_bonus if width==1 else 0,target,section)
    damage = impact.pop('amount')
    gear.hydro = gear.pinged = False
    details = dict(forecast or {})
    if wave.sector:
        details.update(sector=game.conquest.actual_sector(seat,target), torpedo_hit_chance=forecast['hit_chance'])
    game._hit(wave.owner, seat, target, damage, source=wave.source_uid, impact='torpedo',
              wave_id=wave.id, lane=lane, torpedo_section=section, torpedo_aspect_deg=angle,
              raw_torpedo_damage=wave.native_damage, **impact, **details)


def wave_position(game, wave, lane, elapsed=None):
    start,end = wave.origin,wave.targets[lane]
    distance = game.conquest._distance(*start,*end)
    turns = wave.elapsed if elapsed is None else elapsed
    part = min(1.,turns * duel_sectors.torpedo_stride(wave.speed_knots) / max(.00001,distance))
    return tuple(a + part*(b-a) for a,b in zip(start,end))


def advance_sector_waves(game, seat):
    chart = game.conquest
    for wave in tuple(game._torpedo_waves):
        if wave.owner == seat or wave.sector is None:
            continue
        ships = game._players[seat].board
        current = {c.uid:chart._position(seat,c.uid) for c in ships}
        for lane, end in wave.targets.items():
            if lane in wave.spent_lanes:
                continue
            before = wave_position(game,wave,lane)
            after = wave_position(game,wave,lane,wave.elapsed+1)
            reach = chart._distance(*before,*end)
            fraction = min(1., reach/duel_sectors.torpedo_stride(wave.speed_knots))
            hits = []
            for ship in ships:
                if chart.in_reserve(seat, ship) or ship.hp <= 0 or ship.spec.ship_class in wave.excluded_target_classes:
                    continue
                if (lane,ship.uid) in wave.missed_ships:
                    continue
                if ship.equipment.depth == 'deep' and lane not in wave.deep_lanes:
                    continue
                last = wave.previous_ships.get(ship.uid,current[ship.uid])
                moved = tuple(a + fraction*(b-a) for a,b in zip(last,current[ship.uid]))
                time = duel_sectors.segment_contact(chart.layout,before,after,last,moved,.45)
                if time is not None:
                    ship_pos = tuple(a+time*(b-a) for a,b in zip(last,moved))
                    km = chart._distance(*wave.origin,*ship_pos)
                    forecast = duel_sectors.accuracy_forecast(duel_sectors.torpedo_hit_chance(km,wave.range_km),
                                                              ship,km,torpedo=True,hit_bonus=wave.hit_bonus)
                    heading = (chart._bearing(moved[0]-last[0],moved[1]-last[1]) if moved != last else
                               chart.heading_deg(seat,ship))
                    hits.append((time,ship.uid,ship,forecast,heading))
            for _,uid,ship,forecast,heading in sorted(hits):
                roll = duel_sectors.resolve_accuracy(forecast,wave.aim_rolls[lane])
                if roll['missed']:
                    wave.missed_ships.add((lane,uid))
                    if roll['evaded'] and chart.spotted(seat,ship,game._players):
                        game._event('torpedo_evaded',wave.owner,f'{ship.spec.name} 机动避开鱼雷',
                                    wave_id=wave.id,card=wave.source_uid,target=uid,target_seat=seat,
                                    lane=lane,concealed=lane not in wave.detected_lanes,**forecast,**roll)
                    continue
                _strike(game,wave,seat,lane,ship,forecast,heading)
                wave.spent_lanes.add(lane)
                break
            if lane not in wave.spent_lanes and (fraction < 1 or chart._distance(*after,*end)<.00001):
                wave.spent_lanes.add(lane)
                game._event('torpedo_miss',wave.owner,f'{lane+1} 号舰位的鱼雷未命中',wave_id=wave.id,
                            target_seat=seat,lane=lane,concealed=lane not in wave.detected_lanes)
        wave.previous_ships = current
        wave.elapsed += 1
        if len(wave.spent_lanes)==len(wave.lanes):
            game._torpedo_waves.remove(wave)
            game._event('torpedo_arrival',wave.owner,'鱼雷航行结束',wave_id=wave.id,target_seat=seat,
                        lanes=list(wave.lanes),sector=wave.sector,detected_lanes=sorted(wave.detected_lanes),
                        concealed=not wave.detected_lanes)
        game._sweep()


def arrive(game, seat):
    defender = game._players[seat]
    impacts = [wave for wave in game._torpedo_waves if wave.owner != seat and wave.due <= defender.turns]
    for wave in impacts:
        game._torpedo_waves.remove(wave)
        game._event('torpedo_arrival', wave.owner, '鱼雷抵达目标海域',
                    wave_id=wave.id, target_seat=seat, lanes=list(wave.lanes),
                    detected_lanes=sorted(wave.detected_lanes), concealed=not wave.detected_lanes)
        slots = occupied_lanes(defender.board)
        for lane in wave.lanes:
            target = slots[lane]
            can_hit = target and target.spec.ship_class not in wave.excluded_target_classes and (
                target.equipment.depth != 'deep' or lane in wave.deep_lanes)
            if can_hit and game.conquest and wave.range_km is not None:
                can_hit = game.conquest.torpedo_reaches(wave.origin, wave.dispatched, seat, target.uid, wave.range_km)
            if not can_hit:
                game._event('torpedo_miss', wave.owner, f'{lane+1} 号舰位的鱼雷未命中',
                            wave_id=wave.id, target_seat=seat, lane=lane, concealed=lane not in wave.detected_lanes)
                continue
            forecast = duel_sectors.guaranteed_forecast(target,hit_bonus=wave.hit_bonus)
            roll = duel_sectors.roll_guaranteed(forecast,game._rng)
            if roll.get('missed'):
                game._event('torpedo_evaded',wave.owner,f'{target.spec.name} 机动避开鱼雷',
                            wave_id=wave.id,card=wave.source_uid,target=target.uid,target_seat=seat,
                            lane=lane,concealed=lane not in wave.detected_lanes,**roll)
                continue
            _strike(game,wave,seat,lane,target,roll)
        game._sweep()
