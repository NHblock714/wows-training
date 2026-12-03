"""Position, duration and visibility of ship-laid smoke in a duel."""
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path

from .duel_match import TURN_TIME_SECONDS
from .duel_torpedoes import occupied_lanes
from .duel_shells import reveals_firing_ship_in_smoke


KINDS = ('smoke', 'fuel_smoke', 'creeping_smoke')


@lru_cache(maxsize=1)
def _metadata():
    path = Path(__file__).with_name('duel_smoke_metadata.json')
    return json.loads(path.read_text(encoding='utf8'))['ships']


def profile(ship_id, kind):
    return _metadata().get(str(ship_id), {}).get(kind)


@dataclass
class Cloud:
    kind: str
    seat: int
    remaining_s: float
    radius_km: float
    # A moving screen belongs solely to the emitting ship. An ordinary cloud
    # stays on the table even if that ship changes position or sinks.
    carrier: str | None
    lane: int | None
    position: tuple | None
    station: tuple | None = None
    hold_first_tick: bool = False


class SmokeScreens:
    def __init__(self):
        self.clouds = []

    @staticmethod
    def _location(game, seat, ship):
        route = game.conquest and game.conquest.passages[seat].get(ship.uid)
        sectors = getattr(game.conquest, 'sectors', None)
        if sectors:
            if route and not route.arrived:
                pos = (route.u, route.v)
                # Orders reserve the destination immediately. The ship is still
                # sheltered at its old berth until the first actual movement.
                if route.origin_sector == 'home' and pos == sectors.slot_position(seat, 'home', route.origin_lane):
                    return route.origin_lane, None
                return None, pos
            if ship.sector != 'home':
                return None, game.conquest._position(seat, ship.uid)
            return ship.lane, None
        if route is not None:
            return None, (route.u, route.v)
        return occupied_lanes(game._players[seat].board).index(ship), None

    def emit(self, game, seat, ship, kind):
        data = profile(ship.spec.ship_id, kind)
        if kind in ('smoke', 'short_smoke'):
            self.emit_station(game, seat, ship, data['duration_s'], data['radius_km'])
            return
        lane, position = self._location(game, seat, ship)
        self.clouds.append(Cloud(kind, seat, data['duration_s'], data['radius_km'],
                                 ship.uid, lane, position))
        self.synchronize(game)

    def emit_station(self, game, seat, ship, duration_s, radius_km, *, hold_first_tick=False):
        lane, position = self._location(game, seat, ship)
        station = None
        chart = game.conquest
        if chart and chart.sectors:
            route = chart.passages[seat].get(ship.uid)
            if not route or route.arrived:
                station = ship.sector, ship.lane
            elif (route.u, route.v) == chart.sectors.slot_position(seat, route.origin_sector, route.origin_lane):
                station = route.origin_sector, route.origin_lane
        self.clouds.append(Cloud('smoke', seat, duration_s, radius_km, None, lane, position,
                                 station=station, hold_first_tick=hold_first_tick))
        self.synchronize(game)

    def leave_board(self, ship):
        self.clouds[:] = [c for c in self.clouds if c.carrier != ship.uid]
        ship.equipment.smoke_cover = None
        ship.equipment.smoke_revealed = ship.equipment.gun_smoke_bloom = False

    @staticmethod
    def _contains(game, cloud, side, ship, lane, pos):
        if cloud.carrier is not None:
            return cloud.carrier == ship.uid
        if cloud.lane is not None:
            return side == cloud.seat and lane == cloud.lane and pos is None
        return pos is not None and game.conquest._distance(*pos, *cloud.position) <= cloud.radius_km

    def synchronize(self, game):
        units = [(side, ship) for side, player in enumerate(game._players) for ship in player.board]
        by_uid = {ship.uid:ship for _, ship in units}
        self.clouds[:] = [c for c in self.clouds if not c.carrier or c.carrier in by_uid]
        for cloud in self.clouds:
            if cloud.carrier:
                cloud.lane, cloud.position = self._location(game, cloud.seat, by_uid[cloud.carrier])
        for side, ship in units:
            gear = ship.equipment
            gear.smoke_cover = None
            if gear.submerged:
                continue
            if self.clouds:
                lane, pos = self._location(game, side, ship)
                covers = (c for c in self.clouds if self._contains(game, c, side, ship, lane, pos))
                cloud = max(covers, key=lambda c: (bool(c.carrier), c.remaining_s), default=None)
                if cloud:
                    gear.smoke_cover = dict(kind=cloud.kind, remaining_s=cloud.remaining_s,
                                            speed_factor=.5 if cloud.kind == 'creeping_smoke' else 1.)
            # The gun bloom lasts for the current clock tick regardless of which came first.
            if ship.gun_bloom_km and reveals_firing_ship_in_smoke(ship):
                gear.gun_smoke_bloom = True

    def advance(self, game):
        for cloud in self.clouds:
            if cloud.hold_first_tick:
                # A timed screen covers the opponent's response even if committed by End Turn.
                cloud.hold_first_tick = False
            else:
                cloud.remaining_s -= TURN_TIME_SECONDS
        self.clouds[:] = [cloud for cloud in self.clouds if cloud.remaining_s > 0]
        for player in game._players:
            for ship in player.board:
                ship.equipment.smoke_revealed = False
                ship.equipment.gun_smoke_bloom = False

    def view(self, game, seat):
        rows = []
        for cloud in self.clouds:
            # Enemy smoke at an unidentified course must never publish that course.
            visible = seat == cloud.seat
            if not visible:
                for side, player in enumerate(game._players):
                    for ship in player.board:
                        lane, pos = self._location(game, side, ship)
                        if not self._contains(game, cloud, side, ship, lane, pos):
                            continue
                        if side == seat or (not game.conquest or game.conquest.spotted(side, ship, game._players)):
                            visible = True
                            break
                    if visible:
                        break
            if visible:
                row = dict(kind=cloud.kind, seat=cloud.seat, radius_km=cloud.radius_km, remaining_s=cloud.remaining_s)
                if cloud.position is None:
                    row['lane'] = cloud.lane
                else:
                    row.update(u=round(cloud.position[0], 4), v=round(cloud.position[1], 4))
                if cloud.station is not None:
                    row['sector'], row['lane'] = cloud.station
                rows.append(row)
        return rows
