"""Public point-control state for the card adaptation of verified replay layouts."""
from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
import json
from dataclasses import dataclass
from math import atan2, ceil, degrees, hypot

from .ordinary_replay import CURRENT, _root
from .duel_match import LANE_DISTANCE_KM, TURN_TIME_SECONDS
from . import duel_sensors, duel_shells, duel_squadrons, duel_timed, duel_weapon_modes
from .tactical_distance import distance_km_per_unit
from .tactical_map_catalog import load_map_catalog


MATCH_TIME_SECONDS = 20 * 60
HOME_CONTACT_KM = (8, *LANE_DISTANCE_KM[1:])


# Some scenarios called "domination" internally are standard two-base battles.
CAPTURE_SCENARIOS = frozenset({
    'domination_3point', 'domination_4point', 'domination_localweather_3point',
    'ranked_domination', 'cvc_domination', 'domination_tournament_3point',
    'domination_tournament_3point_alt', 'domination_tournament_4point',
    'domination_tournament_4point_alt', 'domination_tournament_5point',
})


@lru_cache(maxsize=1)
def conquest_pool():
    catalog = {m.map_id: m for m in load_map_catalog().maps
               if m.client_version == CURRENT and m.has_art}
    data = json.loads((_root() / 'tactical-layouts.json').read_text(encoding='utf8'))
    by_map = defaultdict(list)
    for layout in data['layouts']:
        map_id = layout['map_id']
        if (layout['build'] != CURRENT or map_id not in catalog or not layout['points']
                or layout.get('scenario') not in CAPTURE_SCENARIOS
                or layout['evidence'].get('matches_catalog_texture') is not True):
            continue
        points = []
        for p in layout['points']:
            tick = p.get('scoring') or {}
            gain, interval = tick.get('points_per_tick'), tick.get('interval_seconds')
            if not gain or not interval or gain <= 0 or interval <= 0:
                break
            # A small objective favours light scouts; open water rewards cruiser or DD presence.
            wide = (p['radius_u'] + p['radius_v']) / 2 >= .08
            weight = dict(DD=2, CA=2 if wide else 1, BB=1, SS=1 if wide else 2, CV=1)
            points.append({**{k: p[k] for k in ('name','u','v','radius_u','radius_v')},
                           'owner': None, 'weight_by_class': weight, 'points_per_tick': gain,
                           'interval_seconds': interval, 'yield_points': (TURN_TIME_SECONDS // interval) * gain,
                           'tick_progress_seconds': 0, 'pressure': 0, 'claimant': None, 'disputed': False})
        if len(points) == len(layout['points']):
            m = catalog[map_id]
            x0, x1, z0, z1 = m.bounds
            scale = distance_km_per_unit(m.client_version)
            by_map[map_id].append(dict(map_id=map_id, map_name=m.label, layout_id=layout['id'],
                                       width_km=(x1-x0)*scale, height_km=(z1-z0)*scale,
                                       mode=layout['label'], points=points))
    if not by_map:
        raise ValueError('海图争夺需要已校准的地图、点位和跳分资料')
    return dict(by_map)


@dataclass
class Passage:
    u: float
    v: float
    destination: str
    arrived: bool = False
    bonus: int = 0
    origin_sector: str = 'home'
    origin_lane: int = 0
    course_deg: float | None = None


class ConquestGame:
    def __init__(self, rng, *, score_target=1000, hull_limit=6, sector_battle=False):
        pool = conquest_pool()
        map_id = rng.choice(sorted(pool))
        self.layout = deepcopy(rng.choice(pool[map_id]))
        self.sectors = None
        if sector_battle:
            from .duel_sector_layout import SectorLayout
            self.sectors = SectorLayout(self.layout)
            self.sectors.apply_objectives(self.layout['points'],TURN_TIME_SECONDS)
        self._sector_cards = [{}, {}]
        self.points = self.layout['points']
        self.sites = {point['name']: point for point in self.points}
        self.round = 1
        self.air_patrols = []
        self.score = [300, 300]
        self.losses = [0, 0]
        self.score_target = score_target
        self.hull_limit = hull_limit
        self.remaining_seconds = MATCH_TIME_SECONDS
        self.passages = [{}, {}]
        self.pending = [None, None]
        self.captured = [set(), set()]
        # For each fleet, only retain sightings disclosed to its opponent (also public to spectators).
        # Internal hull IDs deduplicate recontacts. They are never included in the chart markers.
        self._sightings = [{}, {}]

    @staticmethod
    def eligible(card):
        return not card.attacked and not card.equipment.submerged and (
            not card.equipment.hidden or bool(getattr(card.equipment, 'smoke_cover', None)))

    def release(self, seat, uid):
        self.air_patrols[:] = [p for p in self.air_patrols if p.carrier != uid]
        self.passages[seat].pop(uid, None)
        self._sector_cards[seat].pop(uid, None)
        if self.pending[seat] and self.pending[seat][0] == uid:
            self.pending[seat] = None

    def ship_sunk(self, seat, card):
        self.losses[seat] += 1
        self.score[seat] -= 60
        self.score[1-seat] += 40
        self.release(seat, card.uid)

    def advance_time(self):
        elapsed = min(TURN_TIME_SECONDS, self.remaining_seconds)
        self.remaining_seconds -= elapsed
        return elapsed

    def _position(self, seat, uid):
        route = self.passages[seat].get(uid)
        if route and (not self.sectors or not route.arrived):
            return route.u, route.v
        if self.sectors:
            ship = self._sector_cards[seat].get(uid)
            return self.sectors.slot_position(seat, ship.sector, ship.lane) if ship else self.sectors.center(seat, 'home')
        return .5, .84 if seat == 0 else .16

    def in_reserve(self, seat, card):
        """A reserved destination is not a physical berth until the ship arrives."""
        if not self.sectors:
            return False
        route = self.passages[seat].get(card.uid)
        if route and not route.arrived:
            return (route.origin_sector == 'home' and
                    (route.u, route.v) == self.sectors.slot_position(seat, 'home', route.origin_lane))
        return card.sector == 'home'

    def _bearing(self, du, dv):
        return degrees(atan2(du*self.layout['width_km'], -dv*self.layout['height_km'])) % 360

    def heading_deg(self, side, card):
        route = self.passages[side].get(card.uid)
        if route and not route.arrived and route.course_deg is not None:
            return route.course_deg
        if self.sectors:
            # Before the first movement tick, a sealed order cannot change the visible bow.
            sector, lane = ((route.origin_sector, route.origin_lane) if route and not route.arrived
                            else (card.sector, card.lane))
            here = self.sectors.slot_position(side, sector, lane)
            facing = self.sectors.slot_position(1-side, sector, lane)
            if here != facing:
                return self._bearing(facing[0]-here[0], facing[1]-here[1])
        return 180. if side else 0.

    def _contact(self, side, card):
        u, v = self._position(side, card.uid)
        return dict(side=side, label=card.spec.name, ship_class=card.spec.ship_class, u=round(u, 4), v=round(v, 4),
                    heading_deg=round(self.heading_deg(side,card),2) % 360,
                    last_seen_elapsed_s=MATCH_TIME_SECONDS-self.remaining_seconds)

    def observe(self, players):
        for side, player in enumerate(players):
            for card in player.board:
                if self.spotted(side, card, players):
                    self._sightings[side][card.uid] = self._contact(side, card)

    def confirm_sinking(self, side, uid):
        self._sightings[side].pop(uid, None)

    def _distance(self, u, v, x, y):
        return hypot((u-x)*self.layout['width_km'], (v-y)*self.layout['height_km'])

    @staticmethod
    def _stride(card):
        # One step is a paired tabletop round. Compress the voyage on the registered map.
        stride = max(1., (card.combat_profile['speed_knots'] or 25) * .25 * (1.25 if duel_timed.boosted(card) else 1.))
        cover = getattr(card.equipment, 'smoke_cover', None)
        return stride * cover['speed_factor'] if cover else stride

    def dispatch_cost(self, card, destination):
        if not self.sectors or card.sector == destination:
            return 0
        if card.sector == 'home':
            return card.command_cost
        return duel_timed.withdraw_cost(card)

    def destinations(self, seat, card):
        if not self.eligible(card):
            return {}
        route = self.passages[seat].get(card.uid)
        u, v = self._position(seat, card.uid)
        if self.sectors:
            if route and not route.arrived:
                return {}
            result = {}
            for zone in self.sectors.zones:
                if zone == card.sector:
                    continue
                lane = self._available_slot(seat, zone, card.lane)
                if lane is not None:
                    distance = self._distance(u, v, *self.sectors.slot_position(seat, zone, lane))
                    result[zone] = max(1, ceil(distance / self._stride(card)))
            return result
        return {name: max(1, ceil(self._distance(u, v, p['u'], p['v']) / self._stride(card)))
                for name, p in self.sites.items() if not route or route.destination != name}

    def _available_slot(self, side, zone, preferred):
        taken = {c.lane for c in self._sector_cards[side].values() if c.sector == zone}
        if preferred is not None and preferred not in taken:
            return preferred
        return next((lane for lane in range(4) if lane not in taken), None)

    @staticmethod
    def detection_range(card, *, firing=False):
        base = card.combat_profile['detect_km']
        bloom = (duel_weapon_modes.gun_range(card) or 5.) if firing else getattr(card, 'gun_bloom_km', 0.)
        return max(base or 0., bloom) + (2. if getattr(card, 'burn_turns', 0) else 0.)

    def _spotted(self, side, card, route, players, *, firing=False, observer=None):
        if self.in_reserve(side, card):
            return False
        gear = card.equipment
        smoke = getattr(gear, 'physical_smoke', '')
        flash = getattr(gear, 'gun_smoke_bloom', False) or firing and duel_shells.reveals_firing_ship_in_smoke(card)
        if observer is None and not gear.submerged and (flash or smoke and gear.smoke_revealed):
            return True
        if observer is None and self.air_patrols and duel_squadrons.spotted_from_air(self, side, card):
            return True
        if observer is None and (getattr(card.equipment, 'directly_detected', False)
                                 or getattr(card.equipment, 'radar_designated', False)):
            return True
        for scout in players[1-side].board:
            if observer is not None and scout is not observer:
                continue
            patrol = self.passages[1-side].get(scout.uid)
            if getattr(scout.equipment, 'depth', 'deep' if scout.equipment.submerged else 'surface') == 'deep':
                continue
            at_home = not self.sectors and route is None and patrol is None
            if not at_home:
                optical_distance = self.separation_km(side, card.uid, 1-side, scout.uid)
            else:
                gap = abs((getattr(card,'lane',0) or 0)-(getattr(scout,'lane',0) or 0))
                # Undispatched fleets screen each other at a minimum eight-kilometre optical contact.
                optical_distance = HOME_CONTACT_KM[gap]
            clear = (not smoke and not gear.hidden) or flash
            observing = not self.in_reserve(1-side, scout) and not getattr(scout.equipment, 'physical_smoke', '')
            if observing and clear and not card.equipment.submerged and optical_distance <= self.detection_range(card, firing=firing):
                return True
            for key, ticks in scout.equipment.sensor_ticks.items():
                data = duel_sensors.profile(scout.spec.ship_id, key)
                if not ticks or not data:
                    continue
                if key == 'radar':
                    if card.uid in duel_sensors.radar_contacts(self, 1-side, scout, data['ship_range_km'],
                                                               players[side].board, players[1-side].board):
                        return True
                    continue
                if key == 'hydro' and card.uid in duel_sensors.hydro_contacts(
                        self, 1-side, scout, data, players[side].board, players[1-side].board):
                    return True
        return False

    def spotted(self, side, card, players, **kwargs):
        return self._spotted(side, card, self.passages[side].get(card.uid), players, **kwargs)

    def unseen(self, seat, players):
        return {c.uid for c in players[1-seat].board if not self.spotted(1-seat, c, players)}

    def separation_km(self, side, uid, other, target_uid):
        if self.sectors:
            return self._distance(*self._position(side, uid), *self._position(other, target_uid))
        if uid not in self.passages[side] and target_uid not in self.passages[other]:
            return None
        return self._distance(*self._position(side, uid), *self._position(other, target_uid))

    def torpedo_origin(self, side, uid):
        return self._position(side, uid)

    def actual_sector(self, side, ship):
        route = self.passages[side].get(ship.uid)
        if not self.sectors or not route or route.arrived:
            return ship.sector
        position = self._position(side,ship.uid)
        if position == self.sectors.slot_position(side, route.origin_sector, route.origin_lane):
            return route.origin_sector
        # The reserve represents a berth, not a patch of open water. A vessel under way
        # remains on the nearest front until it docks; its sealed destination is irrelevant.
        return min(self.sites, key=lambda zone:self.sectors.distance_km(position,self.sectors.center(side,zone)))

    def torpedo_reaches(self, origin, dispatched, defender, uid, range_km):
        # Undispatched ships use the ordinary formation lanes. Only registered chart positions
        # add a second range check, measured from where the wave actually launched.
        if not dispatched and uid not in self.passages[defender]:
            return True
        return self._distance(*origin, *self._position(defender, uid)) <= range_km

    def gun_reaches(self, seat, shooter, target_uid, *, preparation=False):
        if self.sectors:
            from .duel_sectors import firing_neighbor
            target = self._sector_cards[1-seat].get(target_uid)
            if self.in_reserve(seat, shooter) or (target and self.in_reserve(1-seat, target)):
                return False
            source_sector = self.actual_sector(seat,shooter)
            target_sector = self.actual_sector(1-seat,target) if target else 'home'
            if not firing_neighbor(self,source_sector,target_sector):
                return False
        source = self.passages[seat].get(shooter.uid)
        if source is not None and not source.arrived:
            if not self.sectors:
                return False
        distance = self.separation_km(seat, shooter.uid, 1-seat, target_uid)
        return distance is None or distance <= (duel_weapon_modes.gun_range(shooter, preparation=preparation) or 5.)

    def formation_distance(self, gap):
        return HOME_CONTACT_KM[gap]

    def _sail(self, players):
        arrivals = []
        for side, player in enumerate(players):
            command = self.pending[side]
            for card in player.board:
                if command and command[0] == card.uid and not self.sectors:
                    u, v = self._position(side, card.uid)
                    self.passages[side][card.uid] = Passage(u, v, command[1], bonus=command[2])
                route = self.passages[side].get(card.uid)
                if not route or route.arrived or not self.eligible(card):
                    continue
                if self.sectors:
                    x, y = self.sectors.slot_position(side, route.destination, card.lane)
                else:
                    site = self.sites[route.destination]
                    x, y = site['u'], site['v']
                du, dv = x - route.u, y - route.v
                distance = self._distance(route.u, route.v, x, y)
                if distance:
                    route.course_deg = self._bearing(du,dv)
                stride = self._stride(card)
                if distance <= stride:
                    route.u, route.v, route.arrived = x, y, True
                    arrivals.append((side, card))
                    if self.sectors and route.destination == 'home':
                        self.passages[side].pop(card.uid)
                else:
                    route.u += du * stride / distance
                    route.v += dv * stride / distance
            self.pending[side] = None
        return arrivals

    def _forces(self, site, players, *, include_concealed=False):
        return [[c for c in p.board if (route := self.passages[i].get(c.uid)) and route.arrived
                 and route.destination == site['name'] and not (c.equipment.submerged or c.equipment.sprinted)
                 and (include_concealed or not c.equipment.hidden) and c.hp > 0]
                for i, p in enumerate(players)]

    def _weight(self, site, side, ship):
        return site['weight_by_class'][ship.spec.ship_class] + self.passages[side][ship.uid].bonus

    def end_turn(self, seat, uid, destination, players, first, engage, after_movement=None):
        elapsed = self.advance_time()
        if not elapsed:
            return []
        for card in players[seat].board:
            existing = self.passages[seat].get(card.uid)
            if existing and card.contest_bonus:
                existing.bonus = 1
        if uid:
            card = next((c for c in players[seat].board if c.uid == uid), None)
            if card and (destination in self.sites or self.sectors and destination == 'home'):
                if self.sectors:
                    u,v = self._position(seat, uid)
                    lane = self._available_slot(seat,destination,card.lane)
                    self.passages[seat][uid] = Passage(u,v,destination,bonus=int(card.contest_bonus),
                                                        origin_sector=card.sector, origin_lane=card.lane)
                    card.sector, card.lane = destination, lane
                self.pending[seat] = (uid, destination, int(card.contest_bonus))
        events = []
        for site in self.points:
            owner = site['owner']
            if owner is not None and not self._forces(site, players)[1-owner]:
                ticks, site['tick_progress_seconds'] = divmod(site['tick_progress_seconds'] + elapsed, site['interval_seconds'])
                self.score[site['owner']] += ticks * site['points_per_tick']
        arrivals = self._sail(players) if seat != first else []
        if after_movement:
            after_movement(arrivals)
        if seat != first:
            for site in self.points:
                combatants = self._forces(site, players, include_concealed=bool(self.sectors))
                if all(combatants):
                    front = [max(fleet, key=lambda ship: (self._weight(site, side, ship), ship.hp))
                             for side, fleet in enumerate(combatants)]
                    engage(site['name'], *front)
                forces = self._forces(site, players)
                weights = [sum(self._weight(site, side, ship) for ship in fleet) for side, fleet in enumerate(forces)]
                site['disputed'] = bool(all(weights) or site['owner'] is not None and weights[1-site['owner']])
                leader = None if weights[0] == weights[1] else int(weights[1] > weights[0])
                if leader is None or leader == site['owner']:
                    site.update(claimant=None, pressure=0)
                else:
                    if site['claimant'] != leader:
                        site.update(claimant=leader, pressure=0)
                    site['pressure'] += min(2, abs(weights[1]-weights[0]))
                    if site['pressure'] >= (2 if site['owner'] is None else 3):
                        site.update(owner=leader, claimant=None, pressure=0, tick_progress_seconds=0)
                        reward = site['name'] not in self.captured[leader]
                        self.captured[leader].add(site['name'])
                        self.score[leader] += 50 if reward else 0
                        events.append(f"{'红' if leader else '蓝'}方占领 {site['name']} 点" + ("，+50 分" if reward else ""))
                for side, fleet in enumerate(forces):
                    for ship in fleet:
                        self.passages[side][ship.uid].bonus = 0
            self.round += 1
        return events

    def outcome(self):
        if self.remaining_seconds == 0:
            if self.score[0] == self.score[1]:
                return 'draw', '对局时间耗尽，双方比分相同'
            return int(self.score[1] > self.score[0]), '对局时间耗尽，舰队比分领先'
        reasons = [None, None]
        for side in (0, 1):
            if self.losses[1-side] >= self.hull_limit:
                reasons[side] = '敌方舰船全部击沉'
            elif self.score[side] >= self.score_target:
                reasons[side] = f'舰队比分达到 {self.score_target}'
            elif self.score[1-side] <= 0:
                reasons[side] = '敌方比分归零'
        if all(reasons):
            return 'draw', '双方同时满足胜利条件'
        for side, reason in enumerate(reasons):
            if reason:
                return side, reason
        return None

    def view(self, seat=None, players=()):
        routes = [[], []]
        markers = [{}, {}]
        for side, sightings in enumerate(self._sightings):
            if seat != side:
                markers[side] = {uid: dict(row, status='last_seen') for uid, row in sightings.items()}
        estimates, costs = {}, {}
        for side, player in enumerate(players):
            for card in player.board:
                route = self.passages[side].get(card.uid)
                own = side == seat
                if own:
                    estimates[card.uid] = self.destinations(side, card)
                    if self.sectors:
                        costs[card.uid] = {zone: self.dispatch_cost(card, zone) for zone in estimates[card.uid]}
                if not own and not self._spotted(side, card, route, players):
                    continue
                markers[side][card.uid] = dict(self._contact(side, card), status='friendly' if own else 'spotted')
                if not route:
                    continue
                u,v = self._position(side,card.uid)
                record = dict(uid=card.uid, name=card.spec.name, u=round(u, 4), v=round(v, 4),
                              arrived=route.arrived)
                if own or route.arrived:
                    record['point'] = route.destination
                if own:
                    pos = (self.sectors.slot_position(side,route.destination,card.lane) if self.sectors else
                           (self.sites[route.destination]['u'],self.sites[route.destination]['v']))
                    record['eta'] = ceil(self._distance(u,v,*pos) / self._stride(card))
                routes[side].append(record)
        pending = None
        if seat in (0, 1) and self.pending[seat]:
            uid, site, _ = self.pending[seat]
            pending = dict(uid=uid, point=site)
        visible_score = [max(0, min(self.score_target, v) if self.remaining_seconds else v) for v in self.score]
        # A column order or board slot can also identify an otherwise hidden ship. Sort publicly.
        contacts = sorted((row for fleet in markers for row in fleet.values()),
                          key=lambda row: (row['side'], row['label'], row['status'], row['u'], row['v'], row['last_seen_elapsed_s']))
        patrols = [dict(side=p.side, sector=p.sector, remaining_turns=1, strike_available=p.strike_available,
                        **(dict(carrier=p.carrier, ability=p.ability) if seat==p.side else {})) for p in self.air_patrols]
        return dict(**deepcopy(self.layout), round=self.round, score=visible_score, routes=routes, contacts=contacts,
                    air_patrols=patrols,
                    **({'sectors': self.sectors.view(), 'dispatch_cost': costs} if self.sectors else {}),
                    dispatch_eta=estimates, pending_order=pending, target=self.score_target, hull_limit=self.hull_limit,
                    total_seconds=MATCH_TIME_SECONDS, remaining_seconds=self.remaining_seconds,
                    turn_cost_seconds=TURN_TIME_SECONDS, losses=self.losses.copy())
