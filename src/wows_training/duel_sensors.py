"""Authoritative ship-centred sensor coverage on the four-lane table."""
import json
from pathlib import Path

from . import duel_torpedoes as torpedoes
from .duel_match import LANE_DISTANCE_KM

_DATA = json.loads(Path(__file__).with_name('duel_sensor_metadata.json').read_text(encoding='utf-8'))


def profile(ship_id, key):
    reference = _DATA['ships'].get(str(ship_id), {}).get(key)
    return _DATA['profiles'].get(reference)


def radar_berth(chart, side, ship, formation=None):
    """Return the radar cell physically occupied, never the berth reserved by a sealed order."""
    if not chart or not chart.sectors:
        lane = torpedoes.lane_of(ship, formation) if ship.lane is None and formation is not None else ship.lane
        return 'home', lane
    route = chart.passages[side].get(ship.uid)
    if not route or route.arrived:
        return ship.sector, ship.lane
    layout = chart.sectors
    position = (route.u, route.v)
    if position == layout.slot_position(side, route.origin_sector, route.origin_lane):
        return route.origin_sector, route.origin_lane
    sector = chart.actual_sector(side, ship)
    return sector, layout.nearest_lane(side, sector, position)


def radar_footprint(chart, seat, source, radius, formation=None):
    """Public enemy cells a ship's radar can cover, independent of contacts and occupancy."""
    if not radius or radius <= 0:
        return {}
    sector, lane = radar_berth(chart, seat, source, formation)
    if radius < 9:
        if chart and chart.sectors and sector == 'home':
            return {}
        return {sector: [lane]} if lane is not None else {}
    cells = {} if chart and chart.sectors and sector == 'home' else {sector: list(range(torpedoes.LANES))}
    if radius >= 12 and chart and chart.sectors:
        layout = chart.sectors
        origin = layout.center(seat, sector)
        for neighbor in layout.neighbors(sector):
            if neighbor == 'home':
                continue
            cells[neighbor] = [layout.nearest_lane(1-seat, neighbor, origin)]
    return cells


def radar_flanks(chart, seat, source, radius, formation=None):
    if not radius or not 0 < radius < 9:
        return {}
    sector, origin = radar_berth(chart, seat, source, formation)
    if origin is None or (chart and chart.sectors and sector == 'home'):
        return {}
    return {sector: [lane for lane in (origin-1, origin+1) if 0 <= lane < torpedoes.LANES]}


def _berth_priority(chart, side, target, sector, lane):
    route = chart.passages[side].get(target.uid) if chart and chart.sectors else None
    if not route or route.arrived:
        return False, 0., target.uid
    position = (route.u, route.v)
    sailing = position != chart.sectors.slot_position(side, route.origin_sector, route.origin_lane)
    offset = chart.sectors.distance_km(position, chart.sectors.slot_position(side, sector, lane))
    return sailing, offset, target.uid


def radar_contacts(chart, seat, source, radius, enemies, formation=None, *, remember=False):
    footprint = radar_footprint(chart, seat, source, radius, formation)
    flanks = radar_flanks(chart, seat, source, radius, formation)
    detected = set()
    singles = {}
    side_contacts = {}
    for target in enemies:
        if target.equipment.submerged or (chart and chart.in_reserve(1-seat, target)):
            continue
        sector, lane = radar_berth(chart, 1-seat, target, enemies)
        lanes = footprint.get(sector, ())
        if lane in lanes and len(lanes) > 1:
            detected.add(target.uid)
            continue
        if lane in lanes:
            bucket = singles
        elif lane in flanks.get(sector, ()):
            bucket = side_contacts
        else:
            continue
        cell = sector, lane
        priority = _berth_priority(chart, 1-seat, target, sector, lane)
        if cell not in bucket or priority < bucket[cell]:
            bucket[cell] = priority
    detected.update(uid for _, _, uid in singles.values())
    if flanks:
        gear = source.equipment
        chosen = None
        if side_contacts:
            # Pin a valid contact; viewing the board never rolls the host RNG.
            eligible = [side_contacts[cell][2] for cell in sorted(side_contacts)]
            chosen = gear.radar_flank_target if gear.radar_flank_target in eligible else eligible[gear.radar_flank_index % len(eligible)]
            detected.add(chosen)
        if remember:
            gear.radar_flank_target = chosen
    return detected


def hydro_footprint(chart, seat, source, radius, formation=None):
    if (radius or 0) < 5:
        return {}
    sector, lane = radar_berth(chart, seat, source, formation)
    if lane is None or (chart and chart.sectors and sector == 'home'):
        return {}
    return {sector: [lane]}


def hydro_contacts(chart, seat, source, data, enemies, formation=None):
    footprint = hydro_footprint(chart, seat, source, data['ship_range_km'], formation)
    if not footprint:
        return set()
    candidates = []
    for target in enemies:
        if chart and chart.in_reserve(1-seat, target):
            continue
        sector, lane = radar_berth(chart, 1-seat, target, enemies)
        if lane not in footprint.get(sector, ()):
            continue
        if target.equipment.depth == 'deep':
            distance = chart.separation_km(seat, source.uid, 1-seat, target.uid) if chart else None
            radius = data.get('deep_range_km')
            if not radius or (distance is not None and distance > radius):
                continue
        candidates.append(_berth_priority(chart, 1-seat, target, sector, lane))
    return {min(candidates)[2]} if candidates else set()


def friendly_lanes(origin, radius):
    spacing = LANE_DISTANCE_KM[1] - LANE_DISTANCE_KM[0]
    return {lane for lane in range(torpedoes.LANES) if abs(lane-origin)*spacing <= radius}


def allies_in_hydro(game, seat, source, radius):
    allies = game._players[seat].board
    chart = game.conquest
    if chart and chart.sectors:
        origin = chart._position(seat, source.uid)
        return [ally for ally in allies
                if chart.sectors.distance_km(origin, chart._position(seat, ally.uid)) <= radius]
    slots = torpedoes.occupied_lanes(allies)
    return [slots[lane] for lane in friendly_lanes(slots.index(source), radius) if slots[lane]]


def synchronize(game):
    chart = game.conquest
    sectors = chart and chart.sectors
    for seat, side in enumerate(game._players):
        opposite = game._players[1-seat]
        radar, sonar = set(), set()
        wards = {ally.uid:set() for ally in side.board}
        active_scans = set()
        for source in side.board:
            for key, remaining in source.equipment.sensor_ticks.items():
                if remaining <= 0:
                    continue
                data = profile(source.spec.ship_id, key)
                if key == 'radar':
                    radar.update(radar_contacts(chart, seat, source, data['ship_range_km'], opposite.board, side.board, remember=True))
                    continue
                if key == 'hydro':
                    radius = data['torpedo_range_km']
                    activation = source.equipment.hydro_activation
                    active_scans.add(activation)
                    for ally in allies_in_hydro(game, seat, source, radius):
                        wards[ally.uid].add(activation)
                    if sectors:
                        position = chart._position(seat, source.uid)
                        for wave in game._torpedo_waves:
                            if wave.owner == seat or wave.sector is None:
                                continue
                            seen = {lane for lane in wave.lanes if lane not in wave.spent_lanes and sectors.distance_km(
                                position, torpedoes.wave_position(game,wave,lane)) <= radius}
                            torpedoes.reveal_incoming(game, seat, seen, wave.sector, wave_id=wave.id)
                    else:
                        origin = torpedoes.occupied_lanes(side.board).index(source)
                        torpedoes.reveal_incoming(game, seat, friendly_lanes(origin, radius))
                    sonar.update(hydro_contacts(chart, seat, source, data, opposite.board, side.board))
        for ally in side.board:
            ally.equipment.hydro_sources = wards[ally.uid]
            ally.equipment.spent_hydro_sources.intersection_update(active_scans)
        for card in opposite.board:
            eq = card.equipment
            lock, contact = card.uid in radar, card.uid in sonar
            if lock and not eq.radar_area:
                game._event('status', seat, f'雷达锁定 {card.spec.name}', target=card.uid, key='radar_lock')
            if contact and not eq.sonar_area and (eq.submerged or eq.smoke):
                game._event('status', seat, f'水声搜索发现 {card.spec.name}', target=card.uid,
                            key='sub_detected' if eq.submerged else 'revealed')
            eq.radar_area, eq.sonar_area = lock, contact
            if lock:
                eq.initiative_prepared = False
