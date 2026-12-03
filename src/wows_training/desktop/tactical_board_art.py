"""Vector artwork and picking geometry for the north-up tactical plot."""
from __future__ import annotations

from functools import lru_cache
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QPolygonF, QTransform)

from ..tactical_board_animation import line_curve_segments
from .minimap_assets import default_assets

# A light edge keeps the team colour legible over both the sea and islands.
_FLEETS = {
    'friendly': ('#67E4D6', '#123A43'),
    'enemy': ('#FF997D', '#4A2B35'),
    'neutral': ('#CEE2F5', '#304358'),
}
_ANNOTATIONS = frozenset(('box', 'text'))
_LINES = frozenset(('path', 'stroke'))
_LAYER = {'smoke': 0, 'range': 1, 'box': 2, 'path': 3, 'stroke': 3, 'ship': 4, 'text': 5}
SHIP_OUTLINE_COLORS = {'red': '#FF5050', 'green': '#50FF50', 'white': '#F5FCFF'}
_DARK = '#122A3E'
_PAPER = '#F3FAFF'
_SELECT = '#FFE293'


def _pen(color, width, style=Qt.PenStyle.SolidLine):
    return QPen(QColor(color), width, style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def _dashes(pen, length, gap):
    width = pen.widthF()
    pen.setDashPattern([length / width, gap / width])
    return pen


def _tint(color, alpha):
    result = QColor(color)
    result.setAlpha(alpha)
    return result


def _font(size, bold=True):
    font = QFont('Microsoft YaHei UI')
    font.setPixelSize(size)
    font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return font


def _point(texture, u, v):
    return QPointF(texture.left() + u * texture.width(), texture.top() + v * texture.height())


def ship_glyph_height(item, base=24):
    return round(base * item.get('scale', 1.0))


def _annotation_geometry(item, texture):
    width = item['width'] * texture.width()
    height = item['height'] * texture.height()
    rect = QRectF(-width / 2, -height / 2, width, height)
    center = _point(texture, item['u'], item['v'])
    transform = QTransform()
    transform.translate(center.x(), center.y())
    transform.rotate(item.get('heading', 0.))
    return rect, transform


def _visible_handle(center, candidates, frame):
    available = frame.adjusted(10, 10, -10, -10)
    if available.isEmpty() or not frame.contains(center):
        return None
    for handle in candidates:
        if available.contains(handle):
            return center, handle
    point = candidates[-1]
    return center, QPointF(max(available.left(), min(available.right(), point.x())),
                           max(available.top(), min(available.bottom(), point.y())))


def heading_handle(item, texture, frame):
    """Return the object center and its draggable rotation handle in screen coordinates."""
    center = _point(texture, item['u'], item['v'])
    if item['kind'] in _ANNOTATIONS:
        rect, transform = _annotation_geometry(item, texture)
        distance = max(22., -rect.top() + 20)
        choices = [transform.map(QPointF(0., y)) for y in (-distance, distance)]
    else:
        theta = math.radians(item.get('heading', 0.))
        edge = ship_glyph_height(item) / 2 + 4
        distance = max(40., math.hypot(edge, edge) + 17.)
        stem = QPointF(distance * math.sin(theta), -distance * math.cos(theta))
        choices = [center + stem, center - stem]
    return _visible_handle(center, choices, frame)


def size_handle(item, texture, frame):
    """Return the object center and its draggable uniform size handle."""
    center = _point(texture, item['u'], item['v'])
    if item['kind'] in _ANNOTATIONS:
        rect, transform = _annotation_geometry(item, texture)
        x, y = rect.right() + 5., rect.bottom() + 5.
        candidates = [transform.map(QPointF(a, b)) for a, b in ((x, y), (-x, y), (x, -y), (-x, -y))]
    elif item['kind'] == 'ship':
        edge = ship_glyph_height(item) / 2 + 4
        candidates = [center + QPointF(x, y) for x, y in ((edge, edge), (-edge, edge),
                                                          (edge, -edge), (-edge, -edge))]
    else:
        return None
    return _visible_handle(center, candidates, frame)


def paint_heading_handle(painter, positions, heading, frame, *, highlighted, dragging):
    center, handle = positions
    painter.save()
    painter.setPen(_pen('#12344B', 3))
    painter.drawLine(center + (handle - center) * .45, handle)
    painter.setPen(_pen('#BCEFFF', 1.2))
    painter.drawLine(center + (handle - center) * .45, handle)
    painter.setBrush(QColor('#FFE293' if highlighted else '#1E526E'))
    painter.setPen(_pen('#153A55' if highlighted else '#BBF6FF', 1.4))
    radius = 8 if highlighted else 7
    painter.drawEllipse(handle, radius, radius)
    painter.setBrush(QColor('#133950' if highlighted else '#D8F6FF'))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(handle, 2.3, 2.3)
    if dragging:
        tag = QRectF(handle.x() + 13, handle.y() - 10, 55, 20)
        tag.moveLeft(min(tag.left(), frame.right() - tag.width() - 2))
        if tag.left() < handle.x() + 10:
            tag.moveRight(handle.x() - 12)
        tag.moveLeft(max(frame.left() + 2, tag.left()))
        painter.setPen(_pen('#BBF6FF', 1))
        painter.setBrush(QColor('#153A55'))
        painter.drawRoundedRect(tag, 4, 4)
        painter.setFont(_font(11))
        painter.setPen(QColor(_PAPER))
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, f'{round(heading, 1) % 360:g}°')
    painter.restore()


def paint_size_handle(painter, positions, *, highlighted=False):
    _, handle = positions
    painter.save()
    side = 7. if highlighted else 5.
    rect = QRectF(handle.x() - side, handle.y() - side, 2 * side, 2 * side)
    painter.setPen(_pen('#132F48', 3.5))
    painter.setBrush(QColor('#FFE293' if highlighted else '#286783'))
    painter.drawRoundedRect(rect, 2., 2.)
    painter.setPen(_pen('#D5F5FF', 1.25))
    painter.drawRoundedRect(rect, 2., 2.)
    center_color = QColor('#132F48' if highlighted else '#D5F5FF')
    painter.fillRect(QRectF(handle.x() - 1., handle.y() - 1., 2., 2.), center_color)
    painter.restore()


def paint_map_pings(painter, pings, project, *, clip=None):
    """Draw transient cursor marks with screen-space rings on either map projection."""
    if not pings:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if clip is not None:
        painter.setClipRect(clip, Qt.ClipOperation.IntersectClip)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for u, v, progress in pings:
        if not 0. <= progress < 1.:
            continue
        pos = project(u, v)
        for delay in (0., .20):
            elapsed = (progress - delay) / (1. - delay)
            if elapsed < 0.:
                continue
            radius = 6. + 31. * (1. - (1. - elapsed) ** 1.65)
            opacity = 1. - elapsed
            painter.setPen(_pen(_tint('#17415C', round(150 * opacity)), 4.7))
            painter.drawEllipse(pos, radius, radius)
            painter.setPen(_pen(_tint('#85F5FF', round(225 * opacity)), 1.7))
            painter.drawEllipse(pos, radius, radius)
        alpha = round(255 * (1. - progress) ** .8)
        for color, width in (('#0D2A40', 4.), ('#F5FDFF', 1.4)):
            painter.setPen(_pen(_tint(color, alpha), width))
            for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1)):
                delta = QPointF(x, y)
                painter.drawLine(pos + delta * 3., pos + delta * 8.)
        painter.fillRect(QRectF(pos.x() - 1.5, pos.y() - 1.5, 3., 3.), _tint('#E3FCFF', alpha))
    painter.restore()


def paint_selection_brackets(painter, rect):
    painter.setPen(_pen(_SELECT, 1.7))
    for corner, dx, dy in ((rect.topLeft(), 1, 1), (rect.topRight(), -1, 1),
                           (rect.bottomLeft(), 1, -1), (rect.bottomRight(), -1, -1)):
        painter.drawPolyline(QPolygonF([corner + QPointF(0, dy * 4), corner, corner + QPointF(dx * 4, 0)]))


def _ship_label(item, pos, frame):
    kind = str(item.get('ship_class') or 'OTHER')
    code = kind if kind != 'OTHER' else '•'
    name = str(item.get('name') or '')
    metrics = QFontMetricsF(_font(12))
    code_width = max(18, QFontMetricsF(_font(10)).horizontalAdvance(code) + 8)
    # The name follows the ship near an edge and stays inside the visible map.
    available = max(1., frame.width() - code_width - 15.)
    name = metrics.elidedText(name, Qt.TextElideMode.ElideRight, available)
    width = code_width + metrics.horizontalAdvance(name) + 12
    spacing = ship_glyph_height(item) / 2 + 5
    rect = QRectF(pos.x() - width / 2, pos.y() + spacing, width, 20)
    if rect.bottom() > frame.bottom():
        rect.moveBottom(pos.y() - spacing)
    rect.moveLeft(max(frame.left() + 1, min(rect.left(), frame.right() - width - 1)))
    return rect, code_width, code, name


@lru_cache(maxsize=256)
def _outlined_ship(kind, accent, height, outline_color):
    glyph = default_assets().ship(kind, '', accent, height)
    if glyph is None:
        return None
    ratio = glyph.devicePixelRatio()
    body = QImage(glyph)
    body.setDevicePixelRatio(1.)
    mask = QImage(body)
    with QPainter(mask) as painter:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(mask.rect(), QColor(outline_color))
    radius = 1.25 * ratio
    margin = math.ceil(radius)
    result = QImage(mask.width() + margin * 2, mask.height() + margin * 2, mask.format())
    result.fill(Qt.GlobalColor.transparent)
    with QPainter(result) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        center = QPointF(margin, margin)
        diagonal = math.sqrt(.5)
        for dx, dy in ((0, -1), (diagonal, -diagonal), (1, 0), (diagonal, diagonal),
                       (0, 1), (-diagonal, diagonal), (-1, 0), (-diagonal, -diagonal)):
            painter.drawImage(center + QPointF(dx * radius, dy * radius), mask)
        painter.drawImage(center, body)
    result.setDevicePixelRatio(ratio)
    return result


def paint_ship_glyph(painter, kind, pos, heading, accent, height=24, *, outline=None):
    """Draw the native north-facing minimap symbol at a screen-space heading."""
    native = 'CA' if kind == 'CL' else kind
    outline_color = SHIP_OUTLINE_COLORS.get(outline)
    try:
        glyph = (_outlined_ship(native, accent, height, outline_color) if outline_color
                 else default_assets().ship(native, '', accent, height))
    except (OSError, ValueError):
        glyph = None
    if glyph is not None:
        size = glyph.deviceIndependentSize()
        painter.save()
        painter.translate(pos)
        painter.rotate(heading)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(-size.width() / 2, -size.height() / 2, size.width(), size.height()), glyph)
        painter.restore()


def _paint_ship(painter, item, pos, frame, accent, shadow, selected):
    height = ship_glyph_height(item)
    margin = height / 2 + 2
    if not frame.adjusted(-margin, -margin, margin, margin).contains(pos):
        return
    paint_ship_glyph(painter, item.get('ship_class'), pos, item.get('heading', 0), accent, height,
                    outline=item.get('outline'))
    if selected:
        edge = height / 2 + 4
        paint_selection_brackets(painter, QRectF(pos.x() - edge, pos.y() - edge, edge * 2, edge * 2))
    rect, code_width, code, name = _ship_label(item, pos, frame)
    painter.setBrush(QColor(shadow))
    painter.setPen(_pen(_SELECT if selected else accent, 1))
    painter.drawRoundedRect(rect, 3, 3)
    code_rect = QRectF(rect.left() + 1, rect.top() + 1, code_width, rect.height() - 2)
    painter.fillRect(code_rect, QColor(accent))
    painter.setFont(_font(10))
    painter.setPen(QColor(_DARK))
    painter.drawText(code_rect, Qt.AlignmentFlag.AlignCenter, code)
    painter.setFont(_font(12))
    painter.setPen(QColor(_PAPER))
    painter.drawText(rect.adjusted(code_width + 4, 0, -4, 0), Qt.AlignmentFlag.AlignCenter, name)


def _ring_rect(item, anchor, texture, map_size_km):
    if not map_size_km or len(map_size_km) != 2 or not all(
            isinstance(span, (float, int)) and math.isfinite(span) and span > 0 for span in map_size_km):
        return None
    pos = _point(texture, anchor['u'], anchor['v'])
    rx = texture.width() * item['radius_km'] / map_size_km[0]
    ry = texture.height() * item['radius_km'] / map_size_km[1]
    return QRectF(pos.x() - rx, pos.y() - ry, rx * 2, ry * 2)


def _ring_label(rect, radius_km):
    label = f'{radius_km:g} km'
    width = QFontMetricsF(_font(10)).horizontalAdvance(label) + 9
    # A label on the NE quadrant leaves the ship and its name unobstructed.
    pos = rect.center() + QPointF(.41 * rect.width(), -.28618 * rect.height())
    return QRectF(pos.x() - width / 2, pos.y() - 7.5, width, 15), label


def _paint_ring(painter, rect, item, accent, shadow, selected):
    if item['kind'] == 'smoke':
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_tint('#DFECF7', 93 if selected else 74))
        painter.drawEllipse(rect)
        return
    painter.setBrush(Qt.BrushStyle.NoBrush)
    edge = _pen(_tint(shadow, 175), 3 if selected else 2.8)
    if item.get('line_style') == 'dashed':
        _dashes(edge, 11., 6.)
    painter.setPen(edge)
    painter.drawEllipse(rect)
    stroke = _pen(_SELECT if selected else accent, 1.6 if selected else 1.25)
    if item.get('line_style') == 'dashed':
        _dashes(stroke, 11., 6.)
    elif 'line_style' not in item:
        stroke.setDashPattern([9, 4])
    painter.setPen(stroke)
    painter.drawEllipse(rect)
    label_rect, label = _ring_label(rect, item['radius_km'])
    painter.setPen(_pen(_SELECT if selected else accent, .85))
    painter.setBrush(QColor(shadow))
    painter.drawRoundedRect(label_rect, 3, 3)
    painter.setFont(_font(10))
    painter.setPen(QColor(_PAPER))
    painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, label)


def _annotation_outline(rect):
    corner = min(7., rect.height() / 4, rect.width() / 4)
    left, right, top, bottom = rect.left(), rect.right(), rect.top(), rect.bottom()
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(left, top), QPointF(right - corner, top), QPointF(right, top + corner),
                               QPointF(right, bottom), QPointF(left + corner, bottom), QPointF(left, bottom - corner)]))
    path.closeSubpath()
    return path


def _paint_annotation(painter, item, texture, accent, shadow, selected):
    rect, transform = _annotation_geometry(item, texture)
    shape = _annotation_outline(rect)
    label = item.get('text', '')
    painter.save()
    painter.setWorldTransform(transform, combine=True)
    frame_color = _SELECT if selected else accent
    fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
    if item['kind'] == 'text':
        fill.setColorAt(0., _tint('#142E45', 231))
        fill.setColorAt(1., _tint(shadow, 222))
    else:
        fill.setColorAt(0., _tint(accent, 45 if selected else 31))
        fill.setColorAt(1., _tint(shadow, 90 if label else 32))
    edge = _pen(_tint('#102A3F', 180), 3.2)
    border = _pen(frame_color, 1.8 if selected else 1.2)
    if item.get('line_style') == 'dashed':
        _dashes(edge, 9., 5.)
        _dashes(border, 9., 5.)
    painter.setPen(edge)
    painter.setBrush(fill)
    painter.drawPath(shape)
    painter.setPen(border)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(shape)
    if rect.width() > 30 and rect.height() > 18:
        painter.setPen(_pen(frame_color, 1.5))
        start = rect.topLeft() + QPointF(7, 4)
        painter.drawLine(start, start + QPointF(min(rect.width() * .28, 24.), 0))
    if label:
        padding = min(8., rect.width() / 6, rect.height() / 5)
        content_rect = rect.adjusted(padding, padding, -padding, -padding)
        font_size = round(max(8., min(24., content_rect.height() * .62, content_rect.width() * .16 + 5)))
        painter.setClipRect(content_rect, Qt.ClipOperation.IntersectClip)
        wrap = Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere
        while True:
            painter.setFont(_font(font_size))
            fits = painter.boundingRect(content_rect, wrap, label).height() <= content_rect.height()
            if fits or font_size == 8:
                break
            font_size = max(8, font_size - 2)
        flags = wrap | (Qt.AlignmentFlag.AlignVCenter if fits else Qt.AlignmentFlag.AlignTop)
        # A dark halo keeps text inside a lightly filled region legible over islands.
        if item['kind'] == 'box':
            painter.setPen(QColor('#102A3E'))
            painter.drawText(content_rect.translated(0., 1.), flags, label)
        painter.setPen(QColor(_PAPER))
        painter.drawText(content_rect, flags, label)
    painter.restore()


def _line_geometry(texture, item):
    points = item['points']
    vertices = [_point(texture, u, v) for u, v in points]
    line = QPainterPath()
    if vertices:
        line.moveTo(vertices[0])
        if item.get('line_shape', 'smooth' if item['kind'] == 'stroke' else 'angular') == 'smooth':
            for _, first, second, endpoint in line_curve_segments(points):
                line.cubicTo(_point(texture, *first), _point(texture, *second), _point(texture, *endpoint))
        else:
            for vertex in vertices[1:]:
                line.lineTo(vertex)
    return vertices, line


def _line_width(item):
    return item.get('line_width', 3. if item['kind'] == 'stroke' else 2.5)


def _paint_line(painter, item, texture, accent, shadow, selected):
    vertices, line = _line_geometry(texture, item)
    if not vertices:
        return
    width = _line_width(item)
    outline_color = _SELECT if selected else shadow
    if item['kind'] == 'stroke' and line.isEmpty():
        painter.setPen(_pen(outline_color, 1.5))
        painter.setBrush(QColor(accent))
        painter.drawEllipse(vertices[0], width / 2., width / 2.)
        return
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for color, pen_width in ((outline_color, width + 2.5), (accent, width)):
        pen = _pen(color, pen_width)
        if item.get('line_style') == 'dashed':
            _dashes(pen, 2.4 * width + 3., 1.55 * width + 3.)
        painter.setPen(pen)
        painter.drawPath(line)
    if item['kind'] == 'path':
        _paint_route_markers(painter, vertices, line, width, accent, shadow, selected)


def _paint_route_markers(painter, vertices, line, width, accent, shadow, selected):
    painter.setPen(_pen(_SELECT if selected else accent, 1.6))
    painter.setBrush(QColor(shadow))
    painter.drawEllipse(vertices[0], 3.3, 3.3)
    for vertex in vertices[1:-1]:
        painter.drawEllipse(vertex, 3 if selected else 2, 3 if selected else 2)
    if line.isEmpty():
        return
    tip = vertices[-1]
    for prev in reversed(vertices[:-1]):
        delta = tip - prev
        length = math.hypot(delta.x(), delta.y())
        if length < 1:
            continue
        direction = delta / length
        last_control = line.elementAt(line.elementCount() - 2)
        tangent = tip - QPointF(last_control.x, last_control.y)
        tangent_length = math.hypot(tangent.x(), tangent.y())
        if tangent_length > 1e-6:
            direction = tangent / tangent_length
        normal = QPointF(-direction.y(), direction.x())
        base = tip - direction * min(max(10., 3. * width), length)
        wing = normal * min(max(4.5, width * 1.1), length * .5)
        painter.setPen(_pen(_SELECT if selected else shadow, 1.25))
        painter.setBrush(QColor(accent))
        painter.drawPolygon(QPolygonF([tip, base + wing, base - wing]))
        break


def _scene(objects, drafts=()):
    replacements = {item['id']: item for item in drafts if item.get('id') is not None}
    items = [item for item in objects if item.get('id') not in replacements]
    items.extend(item for item in drafts if replacements.get(item.get('id'), item) is item)
    ships = {item['id']: item for item in items if item.get('kind') == 'ship' and 'id' in item}
    layers = sorted((item for item in items if item.get('kind') in _LAYER), key=lambda item: _LAYER[item['kind']])
    return ships, layers


def paint_objects(painter, texture, objects, *, selected_id=None, selected_ids=(), preview=None, previews=(),
                  frame=None, map_size_km=None, draw_ships=True):
    """Draw in device-independent pixels over the supplied full-texture rectangle."""
    frame = texture if frame is None else frame
    drafts = (*previews, preview) if preview is not None else tuple(previews)
    draft_refs = {id(item) for item in drafts}
    selection = set(selected_ids)
    if selected_id is not None:
        selection.add(selected_id)
    ships, layers = _scene(objects, drafts)
    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(frame, Qt.ClipOperation.IntersectClip)
        opacity = painter.opacity()
        for item in layers:
            kind = item['kind']
            anchor = ships.get(item.get('ship_id')) if kind == 'range' else item
            if anchor is None:
                continue
            accent, shadow = _FLEETS.get(anchor.get('team'), _FLEETS['neutral'])
            is_draft = id(item) in draft_refs
            selected = item.get('id') in selection or is_draft
            painter.setOpacity(opacity * (.75 if is_draft else 1.))
            if kind == 'ship':
                if not draw_ships:
                    continue
                _paint_ship(painter, item, _point(texture, item['u'], item['v']), frame, accent, shadow, selected)
            elif kind in _LINES:
                _paint_line(painter, item, texture, accent, shadow, selected)
            elif kind in _ANNOTATIONS:
                _paint_annotation(painter, item, texture, accent, shadow, selected)
            else:
                rect = _ring_rect(item, anchor, texture, map_size_km)
                if rect is not None:
                    _paint_ring(painter, rect, item, accent, shadow, selected)
    finally:
        painter.restore()


def _pick_shapes(item, ships, texture, frame, map_size_km, stroker, *, marquee):
    kind = item['kind']
    if kind == 'ship':
        pos = _point(texture, item['u'], item['v'])
        radius = ship_glyph_height(item) / 2 + 3
        if frame.adjusted(-radius, -radius, radius, radius).contains(pos):
            marker = QPainterPath()
            marker.addEllipse(pos, radius, radius)
            yield marker
            yield _ship_label(item, pos, frame)[0]
    elif kind in _ANNOTATIONS:
        rect, transform = _annotation_geometry(item, texture)
        yield transform.map(_annotation_outline(rect))
    elif kind in _LINES:
        vertices, line = _line_geometry(texture, item)
        # Keep thin dashed lines easy to select between their painted segments.
        stroker.setWidth(max(12., _line_width(item) + 6.))
        target = stroker.createStroke(line)
        stroker.setWidth(12.)
        yield target
        for vertex in vertices if kind == 'path' else ():
            marker = QPainterPath()
            radius = max(6., _line_width(item))
            marker.addEllipse(vertex, radius, radius)
            yield marker
    else:
        anchor = ships.get(item['ship_id']) if kind == 'range' else item
        rect = _ring_rect(item, anchor, texture, map_size_km) if anchor else None
        if rect is None:
            return
        ellipse = QPainterPath()
        ellipse.addEllipse(rect)
        if kind == 'range':
            yield stroker.createStroke(ellipse)
            yield _ring_label(rect, item['radius_km'])[0]
        elif marquee:
            # A small marquee inside a broad smoke field may target another object.
            yield stroker.createStroke(ellipse)
            yield QRectF(rect.center() - QPointF(.5, .5), rect.center() + QPointF(.5, .5))
        else:
            yield ellipse


def hit_test(position, texture, objects, *, frame=None, map_size_km=None):
    """Pick the topmost painted item at a point."""
    frame = texture if frame is None else frame
    if not frame.contains(position):
        return None
    ships, layers = _scene(objects)
    stroker = QPainterPathStroker()
    stroker.setWidth(12.)
    for item in reversed(layers):
        shapes = _pick_shapes(item, ships, texture, frame, map_size_km, stroker, marquee=False)
        if any(shape.contains(position) for shape in shapes):
            return item['id']
    return None


def items_in_rect(frame, texture, objects, rect, *, map_size_km=None) -> tuple[str, ...]:
    """Return IDs touched by a marquee in painting order, clipped to the chart."""
    area = rect.normalized().intersected(frame)
    if area.isEmpty():
        return ()
    ships, layers = _scene(objects)
    stroker = QPainterPathStroker()
    stroker.setWidth(12.)
    picked = []
    for item in layers:
        shapes = _pick_shapes(item, ships, texture, frame, map_size_km, stroker, marquee=True)
        if any(shape.intersects(area) for shape in shapes):
            picked.append(item['id'])
    return tuple(picked)
