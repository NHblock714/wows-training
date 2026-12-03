"""Time and geometry of manually authored, north-up tactical-board animations."""
from __future__ import annotations

import math


MAX_ANIMATION_SECONDS = 86_400


def _time(value, label):
    if type(value) not in (int, float) or not 0 <= value <= MAX_ANIMATION_SECONDS:
        raise ValueError(f'{label}应在 0 至 {MAX_ANIMATION_SECONDS} 秒之间')
    return float(value)


def _time_list(values, length, label):
    if not isinstance(values, (list, tuple)) or len(values) != length:
        raise ValueError(f'{label}应有 {length} 项')
    return [_time(value, label) for value in values]


def _reference(objects, identifier, kind, label):
    item = objects.get(identifier) if isinstance(identifier, str) else None
    if item is None or item['kind'] != kind:
        raise ValueError(f'动画找不到{label}')
    return item


def ship_track(raw, objects):
    fields = {'ship_id', 'path_id', 'departure_seconds', 'leg_seconds', 'wait_seconds'}
    if not isinstance(raw, dict) or raw.keys() != fields:
        raise ValueError('舰船动画字段无效')
    _reference(objects, raw['ship_id'], 'ship', '所属舰船')
    path = _reference(objects, raw['path_id'], 'path', '绑定的路径')
    count = len(path['points'])
    track = dict(ship_id=raw['ship_id'], path_id=path['id'],
                 departure_seconds=_time(raw['departure_seconds'], '出发时间'),
                 leg_seconds=_time_list(raw['leg_seconds'], count - 1, '航段耗时'),
                 wait_seconds=_time_list(raw['wait_seconds'], count, '航路点停留时间'))
    if any(seconds <= 0 for seconds in track['leg_seconds']):
        raise ValueError('每段航行耗时必须大于 0 秒')
    if finish_time(track) > MAX_ANIMATION_SECONDS:
        raise ValueError(f'舰船动画总时长不能超过 {MAX_ANIMATION_SECONDS} 秒')
    return track


def smoke_track(raw, objects):
    if not isinstance(raw, dict) or raw.keys() != {'smoke_id', 'start_seconds', 'end_seconds'}:
        raise ValueError('烟幕动画字段无效')
    _reference(objects, raw['smoke_id'], 'smoke', '所属烟幕')
    start = _time(raw['start_seconds'], '烟幕出现时间')
    end = _time(raw['end_seconds'], '烟幕消失时间')
    if start >= end:
        raise ValueError('烟幕消失时间必须晚于出现时间')
    return dict(smoke_id=raw['smoke_id'], start_seconds=start, end_seconds=end)


def load_animation(raw, items):
    if not isinstance(raw, dict) or raw.keys() != {'ships', 'smokes'}:
        raise ValueError('战术板动画格式无效')
    objects = {item['id']: item for item in items}

    def tracks(entries, id_key, validate):
        if not isinstance(entries, list) or len(entries) > len(items):
            raise ValueError('战术板动画数量无效')
        result = {}
        for entry in entries:
            track = validate(entry, objects)
            identifier = track[id_key]
            if identifier in result:
                raise ValueError('同一图元存在多条动画')
            result[identifier] = track
        return result

    return (tracks(raw['ships'], 'ship_id', ship_track),
            tracks(raw['smokes'], 'smoke_id', smoke_track))


def finish_time(track):
    clock = track['departure_seconds']
    for wait, leg in zip(track['wait_seconds'], track['leg_seconds']):
        clock = (clock + wait) + leg
    return clock + track['wait_seconds'][-1]


def line_curve_segments(points):
    """Interpolate every waypoint with cubic curves contained by the original drawing bounds."""
    if len(points) < 2:
        return ()
    x, y = zip(*points)
    minimum, maximum = (min(x), min(y)), (max(x), max(y))
    segments = []
    for i, (start, end) in enumerate(zip(points, points[1:])):
        if start == end:
            segments.append((start, start, end, end))
            continue
        previous = points[max(0, i - 1)]
        following = points[min(len(points) - 1, i + 2)]
        lead = tuple(max(low, min(high, a + (b - before) / 6.))
                     for a, b, before, low, high in zip(start, end, previous, minimum, maximum))
        trail = tuple(max(low, min(high, b - (after - a) / 6.))
                      for a, b, after, low, high in zip(start, end, following, minimum, maximum))
        if len(points) == 2:
            # With just two waypoints, keep existing constant-speed travel along the straight leg.
            lead = tuple(a + (b - a) / 3. for a, b in zip(start, end))
            trail = tuple(b - (b - a) / 3. for a, b in zip(start, end))
        segments.append((start, lead, trail, end))
    return tuple(segments)


def _sample_curve(segment, fraction):
    rest = 1. - fraction
    controls = tuple(zip(*segment))
    point = tuple(rest**3 * a + 3 * rest**2 * fraction * b + 3 * rest * fraction**2 * c + fraction**3 * d
                  for a, b, c, d in controls)
    tangent = tuple(rest**2 * (b - a) + 2 * rest * fraction * (c - b) + fraction**2 * (d - c)
                    for a, b, c, d in controls)
    return point, tangent


def pose_at(ship, points, track, seconds, width, height, *, line_shape='angular'):
    """Wait facing into the waypoint. A repeated node consumes time without turning."""
    heading = ship['heading']
    u, v = points[0]
    arrival = track['departure_seconds']
    curves = line_curve_segments(points) if line_shape == 'smooth' and len(points) > 2 else ()
    for index, duration in enumerate(track['leg_seconds']):
        departure = arrival + track['wait_seconds'][index]
        if seconds < departure:
            break
        next_u, next_v = points[index + 1]
        du, dv = next_u - u, next_v - v
        arrival = departure + duration
        fraction = min(1., (seconds - departure) / duration)
        if curves and (du or dv):
            (u, v), tangent = _sample_curve(curves[index], fraction)
            if any(tangent):
                du, dv = tangent
        else:
            u, v = u + du * fraction, v + dv * fraction
        if du or dv:
            heading = (math.degrees(math.atan2(du * width, -dv * height)) % 360) % 360
        if seconds < arrival:
            break
        u, v = next_u, next_v
    return dict(u=u, v=v, heading=heading)
