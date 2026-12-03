"""Rotatable tactical preview of the same board edited in the north-up canvas."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

from ..replay_grid import GRID_ROWS
from .tactical_board_art import (_FLEETS, paint_map_pings, paint_objects, paint_selection_brackets, paint_ship_glyph,
                                 ship_glyph_height)
from .tactical_board_terrain import BoardProjection, paint_board_terrain


_BOARD = QRectF(0., 0., 640., 640.)
_REGISTERED = frozenset(('relief', 'flat', 'art'))


class TacticalBoardPerspective(QWidget):
    camera_changed = Signal()
    ping_requested = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('tacticalBoardPerspective')
        self.setAccessibleName('战术板立体预览')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(230, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.terrain = None
        self.board = None
        self.pings = ()
        self.azimuth, self.elevation, self.zoom = 0., 48., 1.
        self._click_start = None
        self._drag = None
        self.setToolTip('单击指示位置 · 拖动旋转 · 滚轮缩放 · 双击复位')

    def set_terrain(self, terrain):
        self.terrain = terrain
        self.reset_camera()

    def reset_camera(self):
        self.azimuth, self.elevation, self.zoom = 0., 48., 1.
        self.camera_changed.emit()
        self.update()

    def zoom_by(self, factor):
        self.zoom = max(.65, min(3., self.zoom * factor))
        self.camera_changed.emit()
        self.update()

    def _orbit(self, da, de):
        self.azimuth = (self.azimuth + da) % 360
        self.elevation = max(24., min(88., self.elevation + de))
        self.camera_changed.emit()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_start = event.position()
            self._drag = None
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._click_start is not None:
            if self._drag is None:
                if (event.position() - self._click_start).manhattanLength() < QApplication.startDragDistance():
                    event.accept()
                    return
                self._drag = self._click_start
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            delta = event.position() - self._drag
            self._drag = event.position()
            self._orbit(delta.x() * .55, -delta.y() * .40)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if (self._click_start is not None and self._drag is None
                    and (event.position() - self._click_start).manhattanLength() < QApplication.startDragDistance()):
                uv = self._board_coordinates(event.position())
                if uv is not None:
                    self.ping_requested.emit(*uv)
            self._click_start = None
            self._drag = None
            self.unsetCursor()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_start = self._drag = None
            self.reset_camera()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        if steps:
            self.zoom_by(1.16 ** steps)
            event.accept()
        else:
            event.ignore()

    def keyPressEvent(self, event):
        turns = {Qt.Key.Key_Left: (-10, 0), Qt.Key.Key_Right: (10, 0),
                 Qt.Key.Key_Up: (0, 5), Qt.Key.Key_Down: (0, -5)}
        if event.key() in turns:
            self._orbit(*turns[event.key()])
            event.accept()
        elif event.key() == Qt.Key.Key_Home:
            self.reset_camera()
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event):
        with QPainter(self) as painter:
            self._paint_scene(painter, QRectF(self.rect()), self.pings)

    def export_image(self):
        ratio = self.devicePixelRatioF()
        image = QImage(self.size() * ratio, QImage.Format.Format_ARGB32_Premultiplied)
        if image.isNull():
            return image
        image.setDevicePixelRatio(ratio)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as painter:
            self._paint_scene(painter, QRectF(self.rect()))
        return image

    def _projection(self, rect):
        if self.terrain is None or rect.width() < 80 or rect.height() < 80:
            return None
        viewport = rect.adjusted(30, 25, -30, -25)
        viewport.setSize(viewport.size() * self.zoom)
        viewport.moveCenter(rect.center())
        return BoardProjection.fit(viewport, self.terrain.bounds, self.azimuth, self.elevation,
                                   max_height=self.terrain.max_height)

    def _board_coordinates(self, pos):
        if self.terrain is None or self.terrain.kind not in _REGISTERED:
            return None
        rect = QRectF(self.rect())
        projection = self._projection(rect)
        if projection is None or not rect.contains(pos):
            return None
        inverse, invertible = projection.ground_transform().inverted()
        if invertible:
            position = inverse.map(pos)
            u, v = position.x(), position.y()
            if -1e-9 <= u <= 1. + 1e-9 and -1e-9 <= v <= 1. + 1e-9:
                return min(1., max(0., u)), min(1., max(0., v))
        return None

    def _paint_scene(self, painter, rect, pings=()):
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        wash = QLinearGradient(rect.topLeft(), rect.bottomRight())
        wash.setColorAt(0., QColor('#F4FAFE'))
        wash.setColorAt(1., QColor('#DAE8F6'))
        painter.fillRect(rect, wash)
        painter.setPen(QPen(QColor('#A7C4DD'), 1))
        painter.drawRect(rect.adjusted(.5, .5, -.5, -.5))
        projection = self._projection(rect)
        if projection is None:
            return
        paint_board_terrain(painter, self.terrain, projection)
        if self.terrain.kind in _REGISTERED and self.board is not None:
            self._paint_board(painter, projection, rect)
            paint_map_pings(painter, pings, projection.project, clip=rect)

    def _paint_board(self, painter, projection, rect):
        canvas = self.board
        painter.save()
        painter.setWorldTransform(projection.ground_transform())
        painter.scale(1 / _BOARD.width(), 1 / _BOARD.height())
        painter.setClipRect(_BOARD)
        pen = QPen(QColor(219, 241, 255, 95), .8)
        pen.setCosmetic(True)
        painter.setPen(pen)
        for i in range(1, 10):
            line = i * _BOARD.width() / 10
            painter.drawLine(QPointF(line, 0), QPointF(line, _BOARD.height()))
            painter.drawLine(QPointF(0, line), QPointF(_BOARD.width(), line))
        captured = []
        for index, point in enumerate(canvas.points):
            if not all(isinstance(point.get(field), (float, int)) for field in ('u', 'v')):
                continue
            u, v = point['u'], point['v']
            rx, ry = point.get('radius_u'), point.get('radius_v')
            selected = index == canvas.selected
            color = QColor('#FFDF96' if selected else '#C9F0FF')
            if isinstance(rx, (float, int)) and isinstance(ry, (float, int)) and min(rx, ry) > 0:
                painter.setPen(QPen(color, 2.7 if selected else 1.8))
                fill = QColor(color)
                fill.setAlpha(63 if selected else 40)
                painter.setBrush(fill)
                painter.drawEllipse(QPointF(u * _BOARD.width(), v * _BOARD.height()),
                                    rx * _BOARD.width(), ry * _BOARD.height())
            captured.append((str(point.get('name') or '?'), u, v, color))
        document = canvas.document
        if document is None:
            items = ()
        elif canvas.preview_seconds is None:
            items = document.items
        else:
            items = document.items_at(canvas.preview_seconds)
        selection = set(canvas.selected_ids) if canvas.preview_seconds is None else set()
        paint_objects(painter, _BOARD, items, selected_ids=selection, map_size_km=canvas.map_size_km, draw_ships=False)
        painter.restore()

        painter.setFont(QFont('Segoe UI', 8, QFont.Weight.DemiBold))
        painter.setPen(QColor('#395D80'))
        for i, row in enumerate(GRID_ROWS):
            coordinate = (i + .5) / 10
            for text, pos in ((str(i + 1), projection.project(coordinate, -.044)),
                              (row, projection.project(-.030, coordinate))):
                painter.drawText(QRectF(pos.x() - 10, pos.y() - 7, 20, 14),
                                 Qt.AlignmentFlag.AlignCenter, text)
        ship_labels = []
        ships = [item for item in items if item['kind'] == 'ship']
        for ship in sorted(ships, key=lambda item: projection.project(item['u'], item['v']).y()):
            color, label_pos = self._paint_ship(painter, projection, ship)
            selected = ship['id'] in selection
            radius = ship_glyph_height(ship, 20) / 2
            if selected:
                edge = radius + 3.
                paint_selection_brackets(painter, QRectF(label_pos.x() - edge, label_pos.y() - edge,
                                                        2 * edge, 2 * edge))
            ship_labels.append((ship['name'] or ship['ship_class'], label_pos, color, selected, radius + 12.))
        used = []
        for name, u, v, color in captured:
            self._label(painter, rect, used, projection.project(u, v), name, color)
        for name, pos, color, _, offset in sorted(reversed(ship_labels), key=lambda entry: not entry[3]):
            self._label(painter, rect, used, pos, name, color, offsets=(offset, -offset))

    @staticmethod
    def _label(painter, viewport, used, pos, text, color, offsets=(0,)):
        if not viewport.contains(pos):
            return
        metrics = painter.fontMetrics()
        text = metrics.elidedText(str(text), Qt.TextElideMode.ElideRight, 105)
        width = max(20, metrics.horizontalAdvance(text) + 12)
        left = max(viewport.left(), min(pos.x() - width / 2, viewport.right() - width))
        for offset in offsets:
            badge = QRectF(left, pos.y() + offset - 9, width, 18)
            if viewport.contains(badge) and not any(box.intersects(badge) for box in used):
                break
        else:
            return
        used.append(badge.adjusted(-2, -2, 2, 2))
        painter.setBrush(QColor('#153A55'))
        painter.setPen(QPen(color, 1))
        painter.drawRoundedRect(badge, 4, 4)
        painter.setPen(QColor('#F3FBFF'))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_ship(self, painter, projection, ship):
        accent, _ = _FLEETS.get(ship.get('team'), _FLEETS['neutral'])
        x0, x1, z0, z1 = self.terrain.bounds
        width, height = x1 - x0, z1 - z0
        theta = math.radians(ship.get('heading', 0))
        u, v = ship['u'], ship['v']
        ground = projection.project(u, v)
        # Project a unit of world-space heading to keep the glyph aligned with its route.
        bow = projection.project(u + math.sin(theta) / width, v - math.cos(theta) / height)
        direction = bow - ground
        heading = math.degrees(math.atan2(direction.x(), -direction.y()))
        lift = min(4., projection.vertical_scale * min(width, height) * .012)
        pos = ground - QPointF(0., lift)
        paint_ship_glyph(painter, ship.get('ship_class'), pos, heading, accent, height=ship_glyph_height(ship, 20),
                         outline=ship.get('outline'))
        return QColor(accent), pos
