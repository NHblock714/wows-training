"""Editable tactical plans on one verified, north-up native minimap."""
from __future__ import annotations

from copy import deepcopy
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import unicodedata
from uuid import uuid4

from .tactical_board_animation import finish_time, load_animation, pose_at, ship_track, smoke_track


SHIP_CLASSES = ('DD', 'CL', 'CA', 'BB', 'CV', 'SS', 'OTHER')
SHIP_OUTLINES = ('red', 'green', 'white')
TEAMS = ('friendly', 'enemy', 'neutral')
ANNOTATION_TEXT_LENGTH = 256
ANNOTATION_KINDS = ('text', 'box')
LINE_KINDS = ('path', 'stroke')
LINE_STYLES = ('solid', 'dashed')
LINE_SHAPES = ('angular', 'smooth')
LINE_WIDTH_RANGE = (1.0, 12.0)
MAX_LINE_POINTS = 1024

_FORMAT = 'wows-tactical-board'
_SELECTION_FORMAT = 'wows-tactical-board-selection'
_COORDINATES = 'full_minimap_uv_north_up'
_MAX_FILE_BYTES = 3 * 1024 * 1024
_MAX_ITEMS = 2048
_MAX_BOARD_NODES = 24_000
_MAX_HISTORY = 128
_MAX_RADIUS_KM = 1000.0
_ANNOTATION_SIZE = (.02, .85)
_SHIP_SCALE = (.5, 3.0)
_ID = re.compile(r'[A-Za-z0-9_-]{1,96}')
_MAP_ID = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}')
_VERSION = re.compile(r'[0-9]+(?:\.[0-9]+){3}')
_SHA256 = re.compile(r'[0-9a-f]{64}')
_BOUNDS_KEYS = ('min_x', 'max_x', 'min_z', 'max_z')
_ANNOTATION_FIELDS = {'u', 'v', 'team', 'text', 'width', 'height', 'heading'}
_LINE_FIELDS = {'points', 'team'}
_LINE_OPTIONAL_FIELDS = {'line_style', 'line_shape', 'line_width'}
_ITEM_FIELDS = {
    'ship': {'u', 'v', 'ship_class', 'name', 'team', 'heading'},
    'range': {'ship_id', 'radius_km'},
    'path': _LINE_FIELDS,
    'stroke': _LINE_FIELDS,
    'smoke': {'u', 'v', 'radius_km', 'team'},
    'text': _ANNOTATION_FIELDS,
    'box': _ANNOTATION_FIELDS,
}
_ITEM_OPTIONAL_FIELDS = {
    'ship': {'scale', 'outline'},
    'path': _LINE_OPTIONAL_FIELDS,
    'stroke': _LINE_OPTIONAL_FIELDS,
    'range': {'line_style'},
    'box': {'line_style'},
}


def _short_text(value, max_length, label):
    if (not isinstance(value, str) or len(value) > max_length
            or any(unicodedata.category(character) in ('Cc', 'Cs', 'Zl', 'Zp') for character in value)):
        raise ValueError(f'{label}格式无效')
    return value


def _annotation_text(value, required):
    if not isinstance(value, str):
        raise ValueError('标注文本格式无效')
    value = value.replace('\r\n', '\n')
    if (len(value) > ANNOTATION_TEXT_LENGTH
            or any(unicodedata.category(character) in ('Cc', 'Cs', 'Zl', 'Zp')
                   for character in value if character != '\n')):
        raise ValueError('标注文本格式无效')
    value = value.strip()
    if required and not value:
        raise ValueError('请输入标注文字')
    return value


def _number(value, low, high, label):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f'{label}超出范围')
    return float(value)


def _finite_number(value, label):
    try:
        if type(value) in (int, float) and math.isfinite(value):
            return value
    except OverflowError:
        pass
    raise ValueError(f'{label}无效')


def _heading(value, label):
    return float(_finite_number(value, label) % 360) % 360


def _coordinate(value):
    return _number(value, 0, 1, '图元坐标')


def _radius(value):
    radius = _number(value, 0, _MAX_RADIUS_KM, '半径')
    if radius <= 0:
        raise ValueError('半径必须大于 0 km')
    return radius


def _team(value):
    if value not in TEAMS:
        raise ValueError('阵营无效')
    return value


def _layout(map_id, value):
    if value is None:
        return None
    value = _short_text(value, 192, '地图布局')
    if not value.strip() or '\\' in value or ('/' in value and value.split('/', 1)[0] != map_id):
        raise ValueError('布局与地图不匹配')
    return value


def _bounds(value):
    if value is None:
        return None
    if isinstance(value, dict) and set(value) == set(_BOUNDS_KEYS):
        value = [value[key] for key in _BOUNDS_KEYS]
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError('地图边界格式无效')
    values = tuple(_number(coordinate, -1_000_000, 1_000_000, '地图边界') for coordinate in value)
    if values[0] >= values[1] or values[2] >= values[3]:
        raise ValueError('地图边界方向无效')
    return values


def _line_points(points):
    if not isinstance(points, (list, tuple)) or not 2 <= len(points) <= MAX_LINE_POINTS:
        raise ValueError(f'线条至少需要两个点，最多 {MAX_LINE_POINTS} 个')
    route = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError('线条坐标格式无效')
        route.append([_coordinate(point[0]), _coordinate(point[1])])
    if all(point == route[0] for point in route[1:]):
        raise ValueError('线条至少需要两个不同位置的点')
    return route


def _validated_item(item):
    if not isinstance(item, dict):
        raise ValueError('图元格式无效')
    kind, identifier = item.get('kind'), item.get('id')
    if not isinstance(identifier, str) or not _ID.fullmatch(identifier):
        raise ValueError('图元编号无效')
    if not isinstance(kind, str) or kind not in _ITEM_FIELDS:
        raise ValueError('图元类型或属性无效')
    required = _ITEM_FIELDS[kind] | {'id', 'kind'}
    if not required <= item.keys() <= required | _ITEM_OPTIONAL_FIELDS.get(kind, set()):
        raise ValueError('图元类型或属性无效')
    result = {'id': identifier, 'kind': kind}
    if kind in ('ship', 'smoke', *ANNOTATION_KINDS):
        result.update(u=_coordinate(item['u']), v=_coordinate(item['v']))
    if kind != 'range':
        result['team'] = _team(item['team'])
    if kind in ('range', 'smoke'):
        result['radius_km'] = _radius(item['radius_km'])
    if (style := item.get('line_style')) is not None:
        if style not in LINE_STYLES:
            raise ValueError('线型无效')
        result['line_style'] = style
    if kind == 'ship':
        ship_class = item['ship_class']
        if ship_class not in SHIP_CLASSES:
            raise ValueError('舰种无效')
        result.update(ship_class=ship_class, name=_short_text(item['name'], 80, '舰船名').strip(),
                      heading=_heading(item['heading'], '舰首方向'))
        scale = _number(item.get('scale', 1.0), *_SHIP_SCALE, '舰种图标缩放')
        if scale != 1.0:
            result['scale'] = scale
        if (outline := item.get('outline')) is not None:
            if outline not in SHIP_OUTLINES:
                raise ValueError('舰种图标描边颜色无效')
            result['outline'] = outline
    elif kind == 'range':
        anchor = item['ship_id']
        if not isinstance(anchor, str) or not _ID.fullmatch(anchor):
            raise ValueError('距离圈的所属舰船无效')
        result['ship_id'] = anchor
    elif kind in LINE_KINDS:
        result['points'] = _line_points(item['points'])
        if (shape := item.get('line_shape')) is not None:
            if shape not in LINE_SHAPES:
                raise ValueError('线条形状无效')
            result['line_shape'] = shape
        if (width := item.get('line_width')) is not None:
            result['line_width'] = _number(width, *LINE_WIDTH_RANGE, '线宽')
    elif kind in ANNOTATION_KINDS:
        result.update(width=_number(item['width'], *_ANNOTATION_SIZE, '标注宽度'),
                      height=_number(item['height'], *_ANNOTATION_SIZE, '标注高度'),
                      heading=_heading(item['heading'], '标注角度'),
                      text=_annotation_text(item['text'], required=kind == 'text'))
    return result


def _validate_board_items(items):
    if len(items) > _MAX_ITEMS:
        raise ValueError(f'战术板最多支持 {_MAX_ITEMS} 个图元')
    item_ids = {item['id'] for item in items}
    if len(item_ids) != len(items):
        raise ValueError('战术板含有重复的图元编号')
    ships = {item['id'] for item in items if item['kind'] == 'ship'}
    if any(item['kind'] == 'range' and item['ship_id'] not in ships for item in items):
        raise ValueError('距离圈找不到所属舰船')
    if sum(len(item.get('points', ())) for item in items) > _MAX_BOARD_NODES:
        raise ValueError('战术板路径与笔画总点数超出范围')


def _translated(items, du, dv):
    """Move every centre and waypoint by one offset constrained by the whole selection."""
    if any(type(value) not in (int, float) or (isinstance(value, float) and not math.isfinite(value))
           for value in (du, dv)):
        raise ValueError('平移坐标无效')
    points = []
    for item in items:
        if item['kind'] in LINE_KINDS:
            points.extend(item['points'])
        elif item['kind'] != 'range':
            points.append((item['u'], item['v']))
    if not points:
        return {}
    us, vs = zip(*points)
    du = max(-min(us), min(du, 1 - max(us)))
    dv = max(-min(vs), min(dv, 1 - max(vs)))
    if not du and not dv:
        return {}
    moved = {}
    for item in items:
        if item['kind'] in LINE_KINDS:
            route = [[u + du, v + dv] for u, v in item['points']]
            # Very short lines can round to a single float coordinate near the map edge.
            if all(point == route[0] for point in route[1:]):
                return {}
            moved[item['id']] = {**item, 'points': route}
        elif item['kind'] != 'range':
            moved[item['id']] = {**item, 'u': item['u'] + du, 'v': item['v'] + dv}
    return moved


def _transformed(items, scale_factor, rotation_degrees):
    scale_factor = _finite_number(scale_factor, '缩放比例')
    if scale_factor <= 0:
        raise ValueError('缩放比例必须大于 0')
    rotation = _heading(rotation_degrees, '旋转角度')
    min_size, max_size = _ANNOTATION_SIZE
    min_scale, max_scale = _SHIP_SCALE
    changed = {}
    for item in items:
        kind = item['kind']
        if kind == 'ship':
            scale = max(min_scale, min(item.get('scale', 1.0) * scale_factor, max_scale))
            dimensions = {'scale': scale}
        elif kind in ANNOTATION_KINDS:
            width, height = item['width'], item['height']
            factor = max(min_size / min(width, height), min(max_size / max(width, height), scale_factor))
            dimensions = {
                'width': max(min_size, min(width * factor, max_size)),
                'height': max(min_size, min(height * factor, max_size)),
            }
        else:
            continue
        transformed = _validated_item({**item, **dimensions, 'heading': item['heading'] + rotation})
        if transformed != item:
            changed[item['id']] = transformed
    return changed


def _unique_json_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('战术板文件含有重复字段')
    return result


class TacticalBoardDocument:
    """Undoable document with an immutable map and optional historical layout.

    Positions are fractions of the full minimap texture, with top-left origin.
    Geometry in kilometres is kept as a distance rather than a viewport size.
    Heading is clockwise from north in degrees.
    """

    def __init__(self, map_id, client_version, layout_id=None, *, minimap_sha256=None, world_bounds=None):
        if not isinstance(map_id, str) or not _MAP_ID.fullmatch(map_id):
            raise ValueError('地图编号无效')
        if (not isinstance(client_version, str) or len(client_version) > 48
                or not _VERSION.fullmatch(client_version)):
            raise ValueError('客户端版本无效')
        if (minimap_sha256 is not None
                and (not isinstance(minimap_sha256, str) or not _SHA256.fullmatch(minimap_sha256))):
            raise ValueError('底图校验值无效')
        self._map_id = map_id
        self._client_version = client_version
        self._minimap_sha256 = minimap_sha256
        self._world_bounds = _bounds(world_bounds)
        self._state = (_layout(map_id, layout_id), (), {}, {})
        self._generation = 0
        self._saved_state = self._state
        self._past = []
        self._future = []
        self._path = None

    @property
    def map_id(self):
        return self._map_id

    @property
    def client_version(self):
        return self._client_version

    @property
    def minimap_sha256(self):
        return self._minimap_sha256

    @property
    def world_bounds(self):
        return dict(zip(_BOUNDS_KEYS, self._world_bounds)) if self._world_bounds is not None else None

    @property
    def map_identity(self):
        """Immutable map data shared by all revisions of one room."""
        return self._map_id, self._client_version, self._minimap_sha256, self._world_bounds

    @property
    def layout_id(self):
        return self._state[0]

    @property
    def items(self):
        return deepcopy(self._state[1])

    @property
    def path(self):
        return self._path

    @property
    def dirty(self):
        return self._state != self._saved_state

    @property
    def generation(self):
        """Monotonic edit counter for this document instance, including undo and redo."""
        return self._generation

    @property
    def can_undo(self):
        return bool(self._past)

    @property
    def can_redo(self):
        return bool(self._future)

    def _commit(self, layout_id, items, ships=None, smokes=None):
        state = (layout_id, items, self._state[2] if ships is None else ships,
                 self._state[3] if smokes is None else smokes)
        if state == self._state:
            return False
        _validate_board_items(items)
        self._past.append(self._state)
        if len(self._past) > _MAX_HISTORY:
            del self._past[0]
        self._state = state
        self._generation += 1
        self._future.clear()
        return True

    def set_layout(self, layout_id):
        return self._commit(_layout(self.map_id, layout_id), self._state[1])

    def undo(self):
        if not self._past:
            return False
        self._future.append(self._state)
        self._state = self._past.pop()
        self._generation += 1
        return True

    def redo(self):
        if not self._future:
            return False
        self._past.append(self._state)
        self._state = self._future.pop()
        self._generation += 1
        return True

    def get(self, identifier):
        return deepcopy(next((item for item in self._state[1] if item['id'] == identifier), None))

    def _add(self, kind, **fields):
        identifier = uuid4().hex
        item = _validated_item({'id': identifier, 'kind': kind, **fields})
        self._commit(self.layout_id, (*self._state[1], item))
        return identifier

    def add_ship(self, u, v, ship_class, name='', team='friendly', heading=0.0, *, scale=1.0, outline=None):
        return self._add('ship', u=u, v=v, ship_class=ship_class, name=name, team=team, heading=heading,
                         scale=scale, outline=outline)

    def add_range(self, ship_id, radius_km, *, line_style=None):
        return self._add('range', ship_id=ship_id, radius_km=radius_km, line_style=line_style)

    def add_path(self, points, team='friendly', *, line_style=None, line_shape=None, line_width=None):
        return self._add('path', points=points, team=team, line_style=line_style,
                         line_shape=line_shape, line_width=line_width)

    def add_stroke(self, points, team='friendly', *, line_style='solid', line_shape='smooth', line_width=3.0):
        return self._add('stroke', points=points, team=team, line_style=line_style,
                         line_shape=line_shape, line_width=line_width)

    def add_smoke(self, u, v, radius_km, team='friendly'):
        return self._add('smoke', u=u, v=v, radius_km=radius_km, team=team)

    def add_text(self, u, v, text, *, width=.18, height=.075, heading=0.0, team='neutral'):
        return self._add('text', u=u, v=v, width=width, height=height, heading=heading, text=text, team=team)

    def add_box(self, u, v, *, text='', width=.2, height=.14, heading=0.0, team='neutral', line_style=None):
        return self._add('box', u=u, v=v, width=width, height=height, heading=heading,
                         text=text, team=team, line_style=line_style)

    def add_smokes(self, points, radius_km, team='friendly'):
        """Add an entire smoke stroke in one edit, in drawing order."""
        radius_km, team = _radius(radius_km), _team(team)
        additions = []
        available = _MAX_ITEMS - len(self._state[1])
        for point in points:
            if len(additions) >= available:
                raise ValueError(f'战术板最多支持 {_MAX_ITEMS} 个图元')
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise ValueError('烟幕坐标格式无效')
            additions.append(dict(id=uuid4().hex, kind='smoke', u=_coordinate(point[0]),
                                  v=_coordinate(point[1]), radius_km=radius_km, team=team))
        self._commit(self.layout_id, (*self._state[1], *additions))
        return tuple(item['id'] for item in additions)

    def translated_items(self, ids, du, dv):
        """Detached drag preview, keyed by movable item ID. Rings follow their ship."""
        selected = set(ids)
        return _translated([item for item in self._state[1] if item['id'] in selected], du, dv)

    def translate_items(self, ids, du, dv):
        moved = self.translated_items(ids, du, dv)
        if not moved:
            return False
        return self._commit(self.layout_id, tuple(moved.get(item['id'], item) for item in self._state[1]))

    def transformed_items(self, ids, *, scale_factor=1.0, rotation_degrees=0.0):
        """Detached preview of changes to object size and clockwise orientation."""
        selected = set(ids)
        return _transformed((item for item in self._state[1] if item['id'] in selected),
                            scale_factor, rotation_degrees)

    def transform_items(self, ids, *, scale_factor=1.0, rotation_degrees=0.0):
        """Resize or rotate each selected ship or annotation about its own centre."""
        changed = self.transformed_items(ids, scale_factor=scale_factor, rotation_degrees=rotation_degrees)
        if not changed:
            return False
        return self._commit(self.layout_id, tuple(changed.get(item['id'], item) for item in self._state[1]))

    def update(self, identifier, **changes):
        return self.update_items((identifier,), **changes)

    def update_items(self, ids, **changes):
        """Apply the same compatible attributes to selected items in one edit."""
        selected = set(ids)
        if not selected or not changes:
            return False
        items = []
        for item in self._state[1]:
            identifier = item['id']
            if identifier not in selected:
                items.append(item)
                continue
            kind = item['kind']
            if changes.keys() - (_ITEM_FIELDS[kind] | _ITEM_OPTIONAL_FIELDS.get(kind, set())):
                raise ValueError('存在不可编辑的图元属性')
            changed = _validated_item({**item, **changes})
            if (kind == 'path' and len(item['points']) != len(changed['points'])
                    and any(track['path_id'] == identifier for track in self._state[2].values())):
                raise ValueError('修改航路点数量前请先解除绑定该路径的舰船动画')
            items.append(changed)
        return self._commit(self.layout_id, tuple(items))

    def remove(self, identifier):
        if not isinstance(identifier, str):
            return False
        return self.remove_items((identifier,))

    def remove_items(self, ids):
        selected = set(ids)
        items = tuple(item for item in self._state[1]
                      if item['id'] not in selected
                      and not (item['kind'] == 'range' and item['ship_id'] in selected))
        ships = {key: track for key, track in self._state[2].items()
                 if key not in selected and track['path_id'] not in selected}
        smokes = {key: track for key, track in self._state[3].items() if key not in selected}
        return self._commit(self.layout_id, items, ships, smokes)

    def copy_items(self, ids):
        """Detached JSON fragment containing selected objects and their internal links."""
        selected = set(ids)
        _, items, ships, smokes = self._state
        copied = [item for item in items if (item['ship_id'] if item['kind'] == 'range' else item['id']) in selected]
        animation = {'ships': [track for key, track in ships.items()
                               if key in selected and track['path_id'] in selected],
                     'smokes': [track for key, track in smokes.items() if key in selected]}
        return deepcopy({'format': _SELECTION_FORMAT, 'items': copied, 'animation': animation})

    def paste_items(self, fragment, offset=(0.02, 0.02)):
        """Validate and paste a self-contained selection in one edit, with fresh IDs."""
        if (not isinstance(fragment, dict) or fragment.keys() != {'format', 'items', 'animation'}
                or fragment['format'] != _SELECTION_FORMAT):
            raise ValueError('剪贴板图元格式无效')
        raw_items = fragment['items']
        if not isinstance(raw_items, list) or len(raw_items) + len(self._state[1]) > _MAX_ITEMS:
            raise ValueError('粘贴的图元数量超出范围')
        if not isinstance(offset, (list, tuple)) or len(offset) != 2:
            raise ValueError('平移坐标无效')
        nodes = sum(len(item.get('points', ())) for item in self._state[1])
        items = []
        for raw in raw_items:
            item = _validated_item(raw)
            nodes += len(item.get('points', ()))
            if nodes > _MAX_BOARD_NODES:
                raise ValueError('战术板路径与笔画总点数超出范围')
            items.append(item)
        _validate_board_items(items)
        ships, smokes = load_animation(fragment['animation'], items)
        moved = _translated(items, *offset)
        new_ids = {item['id']: uuid4().hex for item in items}
        additions = []
        for item in items:
            identifier = item['id']
            item = {**moved.get(identifier, item), 'id': new_ids[identifier]}
            if item['kind'] == 'range':
                item['ship_id'] = new_ids[item['ship_id']]
            additions.append(item)
        new_ships = {new_ids[key]: {**track, 'ship_id': new_ids[key], 'path_id': new_ids[track['path_id']]}
                     for key, track in ships.items()}
        new_smokes = {new_ids[key]: {**track, 'smoke_id': new_ids[key]} for key, track in smokes.items()}
        state = (self.layout_id, (*self._state[1], *additions), self._state[2] | new_ships, self._state[3] | new_smokes)
        self._file_bytes(state)
        self._commit(*state)
        return tuple(new_ids.values())

    def get_ship_animation(self, ship_id):
        return deepcopy(self._state[2].get(ship_id))

    def get_smoke_animation(self, smoke_id):
        return deepcopy(self._state[3].get(smoke_id))

    def set_ship_animation(self, ship_id, path_id, *, departure_seconds, leg_seconds, wait_seconds):
        """Bind an arrow with one positive time per leg and one wait per waypoint."""
        objects = {item['id']: item for item in self._state[1]}
        track = ship_track(dict(ship_id=ship_id, path_id=path_id, departure_seconds=departure_seconds,
                                leg_seconds=leg_seconds, wait_seconds=wait_seconds), objects)
        return self._commit(self.layout_id, self._state[1], ships={**self._state[2], ship_id: track})

    def set_smoke_animation(self, smoke_id, start_seconds, end_seconds):
        """A scheduled smoke area is visible from its start up to (excluding) its end."""
        objects = {item['id']: item for item in self._state[1]}
        track = smoke_track(dict(smoke_id=smoke_id, start_seconds=start_seconds,
                                 end_seconds=end_seconds), objects)
        return self._commit(self.layout_id, self._state[1], smokes={**self._state[3], smoke_id: track})

    def clear_ship_animation(self, ship_id):
        tracks = {key: track for key, track in self._state[2].items() if key != ship_id}
        return self._commit(self.layout_id, self._state[1], ships=tracks)

    def clear_smoke_animation(self, smoke_id):
        tracks = {key: track for key, track in self._state[3].items() if key != smoke_id}
        return self._commit(self.layout_id, self._state[1], smokes=tracks)

    @property
    def animation_duration(self):
        """The latest end of a final waypoint wait or smoke interval, in seconds."""
        last_ship = max((finish_time(track) for track in self._state[2].values()), default=0.0)
        last_smoke = max((track['end_seconds'] for track in self._state[3].values()), default=0.0)
        return max(last_ship, last_smoke)

    def items_at(self, seconds):
        """Sample the board without editing it. Ships hold the first and last waypoints.

        Stationary ships keep their authored pose. Attached rings keep their ship_id
        and follow the sampled ship. Unscheduled smoke remains visible throughout.
        """
        if (type(seconds) not in (int, float) or seconds < 0
                or (isinstance(seconds, float) and not math.isfinite(seconds))):
            raise ValueError('预览时间必须是有限的非负秒数')
        _, items, ships, smokes = self._state
        paths = {item['id']: item for item in items if item['kind'] == 'path'}
        width = height = 1.0
        if self._world_bounds is not None:
            xmin, xmax, zmin, zmax = self._world_bounds
            width, height = xmax - xmin, zmax - zmin
        frame = []
        for item in items:
            identifier = item['id']
            smoke = smokes.get(identifier)
            if smoke and not smoke['start_seconds'] <= seconds < smoke['end_seconds']:
                continue
            sampled = deepcopy(item)
            if (track := ships.get(identifier)) is not None:
                path = paths[track['path_id']]
                sampled.update(pose_at(item, path['points'], track, seconds, width, height,
                                       line_shape=path.get('line_shape', 'angular')))
            frame.append(sampled)
        return tuple(frame)

    def _file_data(self, state):
        layout_id, items, ships, smokes = state
        return {
            'format': _FORMAT, 'schema_version': 2, 'coordinate_space': _COORDINATES,
            'map': {'map_id': self.map_id, 'client_version': self.client_version, 'layout_id': layout_id,
                    'minimap_sha256': self.minimap_sha256, 'world_bounds': self.world_bounds},
            'items': list(items),
            'animation': {'ships': list(ships.values()), 'smokes': list(smokes.values())},
        }

    def snapshot(self):
        """Return a detached v2 JSON object without changing the file checkpoint."""
        return deepcopy(self._file_data(self._state))

    def _file_bytes(self, state):
        payload = json.dumps(self._file_data(state), ensure_ascii=False, allow_nan=False,
                             separators=(',', ':')).encode('utf-8') + b'\n'
        if len(payload) > _MAX_FILE_BYTES:
            raise ValueError('战术板文件超出大小限制')
        return payload

    def accept_room_snapshot(self, payload, *, record_history=True):
        """Accept an authoritative revision without changing the file checkpoint."""
        incoming = self.from_snapshot(payload)
        if incoming.map_identity != self.map_identity:
            raise ValueError('房间战术板的地图资料已改变')
        if record_history:
            return self._commit(*incoming._state)
        if incoming._state == self._state:
            return False
        self._state = incoming._state
        self._past.clear()
        self._future.clear()
        self._generation += 1
        return True

    def save(self, path=None):
        target = Path(path) if path is not None else self._path
        if target is None:
            raise ValueError('请选择战术板保存位置')
        state = self._state
        payload = self._file_bytes(state)
        temporary = None
        try:
            with NamedTemporaryFile(dir=target.parent, prefix='.tactical-board-', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self._path = target
        self._saved_state = state
        return target

    @classmethod
    def load(cls, path):
        source = Path(path)
        with source.open('rb') as stream:
            payload = stream.read(_MAX_FILE_BYTES + 1)
        if len(payload) > _MAX_FILE_BYTES:
            raise ValueError('战术板文件超出大小限制')
        try:
            value = json.loads(payload.decode('utf-8-sig'), object_pairs_hook=_unique_json_fields)
        except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
            raise ValueError('无法读取战术板文件') from error
        document = cls._from_data(value)
        document._path = source
        return document

    @classmethod
    def from_snapshot(cls, payload):
        """Validate a decoded v1/v2 board and start a detached, clean document."""
        document = cls._from_data(payload)
        document._file_bytes(document._state)
        return document

    @classmethod
    def _from_data(cls, value):
        version = value.get('schema_version') if isinstance(value, dict) else None
        if type(version) is not int or version not in (1, 2):
            raise ValueError('不支持的战术板格式或坐标版本')
        fields = {'format', 'schema_version', 'coordinate_space', 'map', 'items'}
        if version == 2:
            fields.add('animation')
        if (value.keys() != fields or value['format'] != _FORMAT or value['coordinate_space'] != _COORDINATES):
            raise ValueError('不支持的战术板格式或坐标版本')
        map_ref = value['map']
        if (not isinstance(map_ref, dict)
                or map_ref.keys() != {'map_id', 'client_version', 'layout_id', 'minimap_sha256', 'world_bounds'}):
            raise ValueError('战术板地图资料无效')
        raw_items = value['items']
        if not isinstance(raw_items, list) or len(raw_items) > _MAX_ITEMS:
            raise ValueError('战术板图元数量无效')
        document = cls(**map_ref)
        items = tuple(_validated_item(item) for item in raw_items)
        _validate_board_items(items)
        ships, smokes = load_animation(value.get('animation', {'ships': [], 'smokes': []}), items)
        document._state = document._saved_state = (document.layout_id, items, ships, smokes)
        return document
