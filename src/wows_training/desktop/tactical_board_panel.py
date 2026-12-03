"""Edit local tactical diagrams on registered client minimaps."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import time

from PySide6.QtCore import QIODevice, QMimeData, QPointF, QRectF, QSaveFile, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QCompleter, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMenu,
    QMessageBox, QPushButton, QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem,
    QToolButton, QVBoxLayout, QWidget,
)

from .instruction_label import InstructionLabel
from ..ordinary_replay import _root
from ..replay_grid import GRID_ROWS, map_cell
from ..tactical_board_animation import MAX_ANIMATION_SECONDS
from ..tactical_board_document import ANNOTATION_KINDS, ANNOTATION_TEXT_LENGTH, MAX_LINE_POINTS, TacticalBoardDocument
from ..tactical_distance import distance_km_per_unit
from . import academy_palette as colors
from .fleet_shell import FleetPageHeader
from .tactical_board_art import (
    heading_handle, hit_test, items_in_rect, paint_heading_handle, paint_map_pings, paint_objects,
    paint_size_handle, size_handle,
)
from .tactical_board_perspective import TacticalBoardPerspective
from .tactical_board_terrain import load_board_terrain
from .tactical_board_timeline import TacticalBoardTimeline
from .tactical_board_tool_rail import TacticalBoardToolRail
from .tactical_room_chat import TacticalRoomChat
from .tactical_room_controller import TacticalRoomController
from .tactical_room_dialog import TacticalRoomDialog
from .ui_components import style_table


_DRAW_TOOL_STYLE = """
QToolButton {
    color: #36566F; background: #F4F8FC; border: 1px solid #BDCDDE;
    border-radius: 4px; padding: 3px 7px;
}
QToolButton:hover { color: #164E78; background: #E6F2FD; border-color: #70A8D8; }
QToolButton:checked { color: #104F86; background: #D4E9FF; border-color: #3984C2; font-weight: bold; }
QToolButton:checked:hover { background: #C4E1FF; border-color: #246CAA; }
QToolButton:focus { border-color: #1263D3; }
QToolButton:disabled { color: #8495A5; background: #EEF3F6; border-color: #D8E1E8; }
"""
_BOARD_CLIPBOARD = 'application/x-wows-tactical-board-selection+json'
_CLIPBOARD_LIMIT = 3 * 1024 * 1024
_SMOKE_STROKE_LIMIT = 256
_PASSIVE_TOOLS = ('select', 'marquee', 'ping')
_TRANSFORMABLE = ('ship', *ANNOTATION_KINDS)
_PING_DURATION = 1.45
_LINE_DEFAULTS = {
    'path': {'line_style': 'solid', 'line_shape': 'angular', 'line_width': 2.5},
    'stroke': {'line_style': 'solid', 'line_shape': 'smooth', 'line_width': 3.},
    'box': {'line_style': 'solid'},
    'range': {'line_style': 'dashed'},
    'ship': {'outline': None},
}
_STYLE_TOOLS = {'path': 'path', 'freehand': 'stroke', 'box': 'box', 'ship': 'ship'}
_POINT_SPACING = 2.4


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


@dataclass
class _LocalBoard:
    map_id: str | None
    document: TacticalBoardDocument | None
    layers: tuple | None
    layout_id: str | None
    zoom: float
    center: QPointF
    selection: tuple[str, ...]


@dataclass
class _HeadingDrag:
    document: TacticalBoardDocument
    generation: int
    item_id: str
    center: QPointF
    offset: float
    heading: float
    handle: QPointF
    distance: float


@dataclass
class _SizeDrag:
    document: TacticalBoardDocument
    generation: int
    item_id: str
    center: QPointF
    distance: float
    factor: float = 1.0


@dataclass
class _MarqueeDrag:
    start: QPointF
    end: QPointF
    previous_selection: tuple[str, ...]


@dataclass
class _BoxDraft:
    start: QPointF
    end: QPointF
    generation: int


@dataclass
class _SmokeStroke:
    document: TacticalBoardDocument
    generation: int
    radius_km: float
    team: str
    spacing: float
    points: list[tuple[float, float]]
    last: tuple[float, float]
    remainder: float = 0.0


@dataclass
class _FreehandStroke:
    document: TacticalBoardDocument
    generation: int
    team: str
    style: dict
    points: list[tuple[float, float]]
    tip: tuple[float, float]
    spacing: float = _POINT_SPACING


def _screen_heading(delta):
    return math.degrees(math.atan2(delta.x(), -delta.y()))


def _display(value):
    return f'{value:,.2f}'.rstrip('0').rstrip('.') if _number(value) else '未核验'


def _grid_cell(bounds, x, z):
    cell = map_cell(bounds, x, z)
    if cell is not None:
        return cell
    if not isinstance(bounds, dict) or not all(_number(v) for v in (x, z)):
        return '未核验'
    edges = [bounds.get(key) for key in ('min_x', 'max_x', 'min_z', 'max_z')]
    if not all(_number(v) for v in edges):
        return '未核验'
    left, right, bottom, top = edges
    if right <= left or top <= bottom:
        return '未核验'
    # The wire format can place an edge marker one floating-point step outside.
    nx, nz = min(right, max(left, x)), min(top, max(bottom, z))
    if abs(x - nx) <= (right - left) * 1e-6 and abs(z - nz) <= (top - bottom) * 1e-6:
        return map_cell(bounds, nx, nz)
    return '图外'


def _selector(name, accessible):
    combo = QComboBox()
    combo.setObjectName(name)
    combo.setAccessibleName(accessible)
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(7)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    combo.lineEdit().setPlaceholderText(f'搜索{accessible}')
    completer = combo.completer()
    completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    # Restore the selected label after an incomplete or unmatched search.
    def finish_edit():
        if combo.currentIndex() >= 0:
            combo.setEditText(combo.itemText(combo.currentIndex()))

    def accept_match():
        text = combo.lineEdit().text().strip()
        if text:
            completer.setCompletionPrefix(text)
            if completer.completionCount() == 1:
                index = combo.findText(completer.currentCompletion())
                if index >= 0:
                    combo.setCurrentIndex(index)

    combo.lineEdit().returnPressed.connect(accept_match)
    combo.lineEdit().editingFinished.connect(finish_edit)
    return combo


class _SecondsInput(QDoubleSpinBox):
    def __init__(self, label, value):
        super().__init__()
        self.setAccessibleName(label)
        self.setDecimals(3)
        self.setRange(0, MAX_ANIMATION_SECONDS)
        self.setSuffix(' 秒')
        self.setValue(value)
        self._original_seconds = value
        self._original_display = self.value()

    def seconds(self):
        # Keep an imported sub-millisecond time when the user edits another field.
        return self._original_seconds if self.value() == self._original_display else self.value()


def _route_cell(point):
    u, v = point
    count = len(GRID_ROWS)
    return f'{GRID_ROWS[min(count - 1, int(v * count))]}{min(count, int(u * count) + 1)}'


class ShipAnimationDialog(QDialog):
    def __init__(self, document, ship, paths, parent):
        super().__init__(parent)
        self.document = document
        self.edit_generation = document.generation
        self.ship_id = ship['id']
        self.paths = paths
        self.track = document.get_ship_animation(self.ship_id)
        self.setWindowTitle(f"航行动画 · {ship['name'] or '舰船'}")
        self.resize(450, 375)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.path_combo = QComboBox()
        self.path_combo.setAccessibleName('航行箭头')
        for number, path in enumerate(paths, 1):
            points = path['points']
            self.path_combo.addItem(
                f'箭头 {number} · {_route_cell(points[0])} → {_route_cell(points[-1])} · {len(points)} 点',
                path['id'])
        if self.track:
            self.path_combo.setCurrentIndex(self.path_combo.findData(self.track['path_id']))
        form.addRow('沿箭头航行', self.path_combo)
        self.departure = _SecondsInput('航线出发时间', self.track['departure_seconds'] if self.track else 0)
        form.addRow('出发时间', self.departure)
        layout.addLayout(form)
        note = InstructionLabel('预览从箭头起点开始。每站先停留，再向下一点航行。', terms=('箭头起点', '先停留'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.times = QTableWidget(0, 3)
        self.times.setAccessibleName('航路点与航段时间')
        self.times.setHorizontalHeaderLabels(['航路点', '停留（秒）', '至下一点（秒）'])
        self.times.verticalHeader().hide()
        self.times.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.times.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked |
                                   QAbstractItemView.EditTrigger.SelectedClicked |
                                   QAbstractItemView.EditTrigger.EditKeyPressed |
                                   QAbstractItemView.EditTrigger.AnyKeyPressed)
        layout.addWidget(self.times, 1)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.path_combo.currentIndexChanged.connect(self._show_route)
        self._show_route()

    def _show_route(self):
        path = self.paths[self.path_combo.currentIndex()]
        points = path['points']
        track = self.track if self.track and self.track['path_id'] == path['id'] else None
        self.times.setRowCount(len(points))
        self.error_label.hide()
        for row, point in enumerate(points):
            label = QTableWidgetItem(f'{row + 1} · {_route_cell(point)}')
            label.setFlags(label.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.times.setItem(row, 0, label)
            wait = track['wait_seconds'][row] if track else 0.
            self.times.setItem(row, 1, QTableWidgetItem(str(wait)))
            if row + 1 < len(points):
                leg = track['leg_seconds'][row] if track else 10.
                duration = QTableWidgetItem(str(leg))
            else:
                duration = QTableWidgetItem('—')
                duration.setFlags(duration.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.times.setItem(row, 2, duration)

    def accept(self):
        if not self.parentWidget()._valid_edit(self.document, self.edit_generation):
            self.reject()
            return
        count = self.times.rowCount()
        try:
            waits = [float(self.times.item(row, 1).text().strip()) for row in range(count)]
            legs = [float(self.times.item(row, 2).text().strip()) for row in range(count - 1)]
        except ValueError:
            self.error_label.setText('请在停留和航行时间栏填写秒数。')
            self.error_label.show()
            return
        try:
            self.document.set_ship_animation(self.ship_id, self.path_combo.currentData(),
                                             departure_seconds=self.departure.seconds(), leg_seconds=legs,
                                             wait_seconds=waits)
        except ValueError as exc:
            self.error_label.setText(str(exc))
            self.error_label.show()
            return
        super().accept()


class SmokeAnimationDialog(QDialog):
    def __init__(self, document, smoke, parent):
        super().__init__(parent)
        self.document, self.smoke_id = document, smoke['id']
        self.edit_generation = document.generation
        track = document.get_smoke_animation(self.smoke_id)
        self.setWindowTitle('烟幕时间')
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.start = _SecondsInput('烟幕出现时间', track['start_seconds'] if track else 0)
        self.end = _SecondsInput('烟幕消散时间', track['end_seconds'] if track else 30)
        form.addRow('出现时间', self.start)
        form.addRow('消散时间', self.end)
        layout.addLayout(form)
        self.error_label = QLabel()
        self.error_label.hide()
        layout.addWidget(self.error_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

    def accept(self):
        if not self.parentWidget()._valid_edit(self.document, self.edit_generation):
            self.reject()
            return
        try:
            self.document.set_smoke_animation(self.smoke_id, self.start.seconds(), self.end.seconds())
        except ValueError as exc:
            self.error_label.setText(str(exc))
            self.error_label.show()
            return
        super().accept()


class TacticalMapCanvas(QWidget):
    zoom_changed = Signal(float)
    selection_changed = Signal()
    tool_changed = Signal(str)
    board_changed = Signal()
    placement_requested = Signal(str, float, float)
    box_requested = Signal(float, float, float, float)
    ping_requested = Signal(float, float)
    annotation_edit_requested = Signal(str)
    path_requested = Signal(list)
    menu_requested = Signal(str, object)
    preview_exit_requested = Signal()
    edit_error = Signal(str)
    max_zoom = 6.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('tacticalMapCanvas')
        self.setAccessibleName('北向上战术地图')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(230, 218)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.water = self.land = None
        self.registered = False
        self.points = []
        self.selected = -1
        self.empty_reason = '正在读取地图'
        self.zoom = 1.0
        self.center = QPointF(.5, .5)
        self._drag = None
        self.document = None
        self.preview_seconds = None
        self.map_size_km = None
        self.tool = 'select'
        self.selected_ids = ()
        self.path_points = []
        self.drawing_styles = {kind: defaults.copy() for kind, defaults in _LINE_DEFAULTS.items()}
        self.team = 'friendly'
        self._hover = self._move_from = self._moving = None
        self._move_generation = None
        self._marquee = self._smoke_stroke = self._box_draft = self._freehand = None
        self.smoke_radius_km = .6
        self._rotating = None
        self._resizing = None
        self._heading_hover = self._size_hover = False
        self._ping_press = None
        self.pings = ()
        self.writable = True

    def set_document(self, document, map_size_km):
        self.document, self.map_size_km = document, map_size_km
        self.preview_seconds = None
        self.cancel_gesture()
        self.select_object(None)

    @property
    def selected_id(self):
        return self.selected_ids[0] if self.selected_ids else None

    def select_object(self, identifier):
        self.select_objects((identifier,) if identifier else ())

    def select_objects(self, identifiers):
        available = {item['id'] for item in self.document.items} if self.document else set()
        ids = tuple(identifier for identifier in dict.fromkeys(identifiers) if identifier in available)
        if ids == self.selected_ids:
            return
        self.selected_ids = ids
        self._heading_hover = self._size_hover = False
        self._update_cursor()
        self.selection_changed.emit()
        self.update()

    def set_tool(self, tool):
        if tool not in (*_PASSIVE_TOOLS, 'ship', 'path', 'freehand', 'smoke', *ANNOTATION_KINDS):
            raise ValueError('未知绘图工具')
        if tool not in _PASSIVE_TOOLS and not self.writable:
            return
        if tool != self.tool:
            if not self.finish_path():
                self.tool_changed.emit(self.tool)
                return
            self.cancel_gesture()
        self.tool = tool
        self._update_cursor()
        self.tool_changed.emit(tool)

    def _update_cursor(self):
        if self._resizing is not None or self._size_hover:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        elif self._rotating is not None or self._move_from is not None or self._drag is not None:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self._heading_hover:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif self.tool == 'ping' or (self.preview_seconds is None and
                                     (self.tool == 'marquee' or self.writable and self.tool != 'select')):
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif self.zoom > 1:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()

    def cancel_gesture(self):
        self.path_points.clear()
        self._hover = self._move_from = self._moving = self._drag = None
        self._move_generation = None
        self._marquee = self._smoke_stroke = self._box_draft = self._freehand = None
        self._rotating = self._resizing = self._ping_press = None
        self._heading_hover = self._size_hover = False
        self._update_cursor()
        self.board_changed.emit()
        self.update()

    def finish_path(self):
        if len(self.path_points) >= 2:
            self.path_requested.emit(self.path_points.copy())
            if self.path_points:
                return False
        self.path_points.clear()
        self._hover = None
        self.board_changed.emit()
        return True

    def placement_style(self, kind):
        return {field: value for field, value in self.drawing_styles[kind].items()
                if value != _LINE_DEFAULTS[kind][field]}

    def set_art(self, water=None, land=None, reason='', *, registered=True):
        self.water, self.land = water, land
        self.registered = land is not None and registered
        self.empty_reason = reason
        self.set_points([])
        self.fit()

    def set_points(self, points):
        self.points = points
        self.select_point(-1)

    def select_point(self, index):
        self.selected = index
        self.update()

    def fit(self):
        self.zoom = 1.0
        self.center = QPointF(.5, .5)
        self._drag = None
        self._update_cursor()
        self.zoom_changed.emit(self.zoom)
        self.update()

    def map_rect(self, viewport=None):
        """North-up map frame, with space for row and column labels."""
        available = QRectF(self.rect() if viewport is None else viewport).adjusted(32, 24, -14, -12)
        aspect = self.land.width() / self.land.height() if self.land is not None else 1.0
        width = max(1.0, min(available.width(), available.height() * aspect))
        height = width / aspect
        return QRectF(available.center().x() - width / 2, available.center().y() - height / 2, width, height)

    def texture_rect(self):
        frame = self.map_rect()
        width, height = frame.width() * self.zoom, frame.height() * self.zoom
        return QRectF(frame.center().x() - width * self.center.x(),
                      frame.center().y() - height * self.center.y(), width, height)

    def _set_center(self, x, y):
        edge = .5 / self.zoom
        self.center = QPointF(max(edge, min(1 - edge, x)), max(edge, min(1 - edge, y)))

    def zoom_by(self, factor, anchor=None):
        if self.land is None:
            return
        frame = self.map_rect()
        old = self.texture_rect()
        pos = anchor if anchor is not None and frame.contains(anchor) else frame.center()
        u = (pos.x() - old.left()) / old.width()
        v = (pos.y() - old.top()) / old.height()
        self.zoom = max(1.0, min(self.max_zoom, self.zoom * factor))
        self._set_center(u - (pos.x() - frame.center().x()) / (frame.width() * self.zoom),
                         v - (pos.y() - frame.center().y()) / (frame.height() * self.zoom))
        self._update_cursor()
        self.zoom_changed.emit(self.zoom)
        self.update()

    def wheelEvent(self, event):
        if self._editing_gesture():
            event.accept()
            return
        if self.land is not None and self.map_rect().contains(event.position()) and event.angleDelta().y():
            self.zoom_by(1.25 ** (event.angleDelta().y() / 120), event.position())
            event.accept()
        else:
            event.ignore()

    def _uv(self, pos):
        texture = self.texture_rect()
        return [min(1., max(0., (pos.x() - texture.left()) / texture.width())),
                min(1., max(0., (pos.y() - texture.top()) / texture.height()))]

    def _hit(self, pos):
        return hit_test(pos, self.texture_rect(), self.document.items, frame=self.map_rect(),
                        map_size_km=self.map_size_km) if self.document is not None else None

    def _transform_item(self):
        if (self.document is None or not self.writable or self.preview_seconds is not None
                or self.tool not in ('select', 'marquee', 'ship')
                or self._move_from is not None or self._marquee is not None
                or len(self.selected_ids) != 1):
            return None
        item = self.document.get(self.selected_id)
        return item if item and item['kind'] in _TRANSFORMABLE else None

    def _handle_at(self, pos, handle):
        item = self._transform_item()
        positions = handle(item, self.texture_rect(), self.map_rect()) if item else None
        if positions and (pos - positions[1]).manhattanLength() <= 13:
            return item, positions[0]
        return None

    def _drag_size(self, pos):
        resize = self._resizing
        if (resize.document is not self.document or resize.generation != self.document.generation
                or not self.writable or self.preview_seconds is not None):
            self.cancel_gesture()
            return
        delta = pos - resize.center
        resize.factor = max(.05, math.hypot(delta.x(), delta.y()) / resize.distance)
        self.update()

    def _drag_heading(self, pos):
        rotation = self._rotating
        if (rotation.document is not self.document or rotation.generation != self.document.generation
                or not self.writable or self.preview_seconds is not None):
            self.cancel_gesture()
            return
        delta = pos - rotation.center
        length = math.hypot(delta.x(), delta.y())
        if length >= 6:
            rotation.heading = (_screen_heading(delta) + rotation.offset) % 360
            rotation.handle = rotation.center + delta * (rotation.distance / length)
            self.update()

    def _editing_gesture(self):
        return any(value is not None for value in
                   (self._rotating, self._resizing, self._move_from, self._marquee, self._smoke_stroke,
                    self._box_draft, self._freehand))

    def _inside_frame(self, pos):
        frame = self.map_rect()
        return QPointF(max(frame.left(), min(frame.right(), pos.x())),
                       max(frame.top(), min(frame.bottom(), pos.y())))

    def _start_selection(self, pos, extend):
        if self.document is None:
            if self.zoom > 1:
                self._drag = pos
                self._update_cursor()
            return
        identifier = self._hit(pos)
        if self.tool == 'marquee' and (extend or identifier not in self.selected_ids or not self.writable):
            self._marquee = _MarqueeDrag(pos, pos, self.selected_ids if extend else ())
        elif extend:
            if identifier is not None:
                if identifier in self.selected_ids:
                    self.select_objects(i for i in self.selected_ids if i != identifier)
                else:
                    self.select_objects((*self.selected_ids, identifier))
        elif identifier is not None:
            if identifier not in self.selected_ids:
                self.select_object(identifier)
            if self.writable and self.document.get(identifier)['kind'] != 'range':
                self._move_from = self._uv(pos)
                self._move_generation = self.document.generation
        elif self.zoom > 1:
            self.select_object(None)
            self._drag = pos
        else:
            self._marquee = _MarqueeDrag(pos, pos, ())
        self._update_cursor()
        self.update()

    def _finish_marquee(self, pos):
        drag, self._marquee = self._marquee, None
        end = self._inside_frame(pos)
        if (end - drag.start).manhattanLength() < 5:
            hits = (self._hit(end),)
        else:
            hits = items_in_rect(self.map_rect(), self.texture_rect(), self.document.items,
                                 QRectF(drag.start, end).normalized(), map_size_km=self.map_size_km)
        self.select_objects((*drag.previous_selection, *hits))
        self._update_cursor()
        self.update()

    def _begin_smoke(self, pos):
        u, v = self._uv(pos)
        spacing = max(self.smoke_radius_km * 1.2, max(self.map_size_km) / 160)
        self._smoke_stroke = _SmokeStroke(self.document, self.document.generation, self.smoke_radius_km,
                                          self.team, spacing, [(u, v)], (u, v))
        self.update()

    def _extend_smoke(self, pos):
        stroke = self._smoke_stroke
        if (stroke.document is not self.document or stroke.generation != self.document.generation
                or not self.writable or self.preview_seconds is not None):
            self.cancel_gesture()
            return
        u, v = self._uv(self._inside_frame(pos))
        previous_u, previous_v = stroke.last
        dx, dy = u - previous_u, v - previous_v
        length = math.hypot(dx * self.map_size_km[0], dy * self.map_size_km[1])
        if length <= 1e-9:
            return
        distance = stroke.spacing - stroke.remainder
        while distance <= length and len(stroke.points) < _SMOKE_STROKE_LIMIT:
            ratio = distance / length
            stroke.points.append((previous_u + dx * ratio, previous_v + dy * ratio))
            distance += stroke.spacing
        stroke.remainder = (stroke.remainder + length) % stroke.spacing
        stroke.last = (u, v)
        self.update()

    def _finish_smoke(self, pos):
        self._extend_smoke(pos)
        stroke, self._smoke_stroke = self._smoke_stroke, None
        if stroke is not None:
            centers = stroke.points
            if stroke.remainder >= stroke.spacing / 2 and len(centers) < _SMOKE_STROKE_LIMIT:
                centers.append(stroke.last)
            try:
                ids = self.document.add_smokes(centers, stroke.radius_km, stroke.team)
            except ValueError as error:
                self.edit_error.emit(str(error))
            else:
                self.select_objects(ids)
        self.update()

    def _begin_freehand(self, pos):
        point = tuple(self._uv(pos))
        self._freehand = _FreehandStroke(self.document, self.document.generation, self.team,
                                         self.drawing_styles['stroke'].copy(), [point], point)
        self.update()

    def _extend_freehand(self, pos, *, final=False):
        stroke = self._freehand
        if (not self.writable or self.document is not stroke.document
                or self.document.generation != stroke.generation):
            self.cancel_gesture()
            return
        point = tuple(self._uv(self._inside_frame(pos)))
        u, v = stroke.points[-1]
        texture = self.texture_rect()
        distance = math.hypot((point[0] - u) * texture.width(), (point[1] - v) * texture.height())
        if distance >= (1. if final else stroke.spacing):
            if len(stroke.points) == MAX_LINE_POINTS:
                stroke.points = stroke.points[::2] + [stroke.points[-1]]
                stroke.spacing *= 2.
            stroke.points.append(point)
        stroke.tip = point
        self.update()

    def _finish_freehand(self, pos):
        self._extend_freehand(pos, final=True)
        stroke, self._freehand = self._freehand, None
        if stroke is not None and len(stroke.points) >= 2:
            try:
                identifier = self.document.add_stroke(stroke.points, stroke.team, **stroke.style)
            except ValueError as error:
                self.edit_error.emit(str(error))
            else:
                self.select_object(identifier)
        self.update()

    def _finish_box(self, pos):
        draft, self._box_draft = self._box_draft, None
        if not self.writable or self.document is None or self.document.generation != draft.generation:
            self.update()
            return
        end = self._inside_frame(pos)
        if (end - draft.start).manhattanLength() < QApplication.startDragDistance():
            self.placement_requested.emit('box', *self._uv(end))
        else:
            rect = QRectF(draft.start, end).normalized()
            texture = self.texture_rect()
            width = max(.02, min(.85, rect.width() / texture.width()))
            height = max(.02, min(.85, rect.height() / texture.height()))
            self.box_requested.emit(*self._uv(rect.center()), width, height)
        self.update()

    def mousePressEvent(self, event):
        pos, button = event.position(), event.button()
        if self.land is None or not self.map_rect().contains(pos):
            return super().mousePressEvent(event)
        self.setFocus()
        if button == Qt.MouseButton.LeftButton and self.registered:
            modifiers = event.modifiers()
            pointer = self.tool == 'ping' or bool(modifiers & Qt.KeyboardModifier.AltModifier)
            if pointer or (self.tool == 'select' and not modifiers):
                self._ping_press = pos
            if pointer:
                event.accept()
                return
        if self.preview_seconds is not None:
            if button in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton) and self.zoom > 1:
                self._drag = pos
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if not self.writable:
            if button == Qt.MouseButton.LeftButton:
                extend = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                self._start_selection(pos, extend)
                if self.tool == 'select' and self.zoom > 1 and not extend:
                    self._drag = pos
                    self._update_cursor()
            if button == Qt.MouseButton.MiddleButton and self.zoom > 1:
                self._drag = pos
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if button == Qt.MouseButton.RightButton:
            if self.tool == 'path' and self.path_points:
                self.finish_path()
            elif identifier := self._hit(pos):
                if identifier not in self.selected_ids:
                    self.select_object(identifier)
                self.menu_requested.emit(identifier, event.globalPosition().toPoint())
            return
        if button == Qt.MouseButton.MiddleButton:
            self._drag = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if button != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        if (size_hit := self._handle_at(pos, size_handle)) is not None:
            item, center = size_hit
            delta = pos - center
            self._ping_press = None
            self._resizing = _SizeDrag(self.document, self.document.generation, item['id'], center,
                                       max(1., math.hypot(delta.x(), delta.y())))
            self._update_cursor()
            event.accept()
            return
        hit = self._handle_at(pos, heading_handle)
        if hit is not None:
            item, center = hit
            self._ping_press = None
            delta = pos - center
            self._rotating = _HeadingDrag(self.document, self.document.generation, item['id'], center,
                                          item['heading'] - _screen_heading(delta), item['heading'], pos,
                                          math.hypot(delta.x(), delta.y()))
            self._update_cursor()
            self.update()
            event.accept()
            return
        uv = self._uv(pos)
        if self.tool in ('select', 'marquee'):
            self._start_selection(pos, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        elif self.tool == 'path':
            if not self.path_points or self.path_points[-1] != uv:
                self.path_points.append(uv)
            self._hover = None
            self.board_changed.emit()
        elif self.tool == 'smoke' and self.document is not None and self.map_size_km:
            self._begin_smoke(pos)
        elif self.tool == 'freehand' and self.document is not None:
            self._begin_freehand(pos)
            event.accept()
        elif self.tool == 'box' and self.document is not None:
            self._box_draft = _BoxDraft(pos, pos, self.document.generation)
            event.accept()
        elif self.tool in ('ship', 'text'):
            self.placement_requested.emit(self.tool, *uv)

    def mouseDoubleClickEvent(self, event):
        if (self.writable and self.preview_seconds is None and self.tool in ('select', 'marquee')
                and event.button() == Qt.MouseButton.LeftButton and self.map_rect().contains(event.position())
                and not event.modifiers() & Qt.KeyboardModifier.AltModifier
                and self.document is not None):
            identifier = self._hit(event.position())
            item = self.document.get(identifier) if identifier else None
            if item and item['kind'] in ANNOTATION_KINDS:
                self.cancel_gesture()
                self.select_object(identifier)
                self.annotation_edit_requested.emit(identifier)
                event.accept()
                return
        if (self.writable and self.preview_seconds is None and self.tool == 'path'
                and event.button() == Qt.MouseButton.LeftButton and self.map_rect().contains(event.position())):
            uv = self._uv(event.position())
            if not self.path_points or self.path_points[-1] != uv:
                self.path_points.append(uv)
            self.finish_path()
            return
        super().mouseDoubleClickEvent(event)

    def _move_offset(self, pos):
        u, v = self._uv(pos)
        return u - self._move_from[0], v - self._move_from[1]

    def mouseMoveEvent(self, event):
        if (self._ping_press is not None and
                (event.position() - self._ping_press).manhattanLength() >= QApplication.startDragDistance()):
            self._ping_press = None
        if self._resizing is not None:
            self._drag_size(event.position())
            event.accept()
            return
        if self._rotating is not None:
            self._drag_heading(event.position())
            event.accept()
            return
        if self._smoke_stroke is not None:
            self._extend_smoke(event.position())
            event.accept()
            return
        if self._freehand is not None:
            self._extend_freehand(event.position())
            event.accept()
            return
        if self._marquee is not None:
            self._marquee.end = self._inside_frame(event.position())
            self.update()
            return
        if self._box_draft is not None:
            self._box_draft.end = self._inside_frame(event.position())
            self.update()
            event.accept()
            return
        if self._move_from is not None:
            if self._move_generation == self.document.generation and self.writable:
                self._moving = self.document.translated_items(self.selected_ids, *self._move_offset(event.position()))
            else:
                self.cancel_gesture()
            self.update()
            return
        if self._drag is None:
            if self.path_points:
                self._hover = self._uv(event.position()) if self.map_rect().contains(event.position()) else None
                self.update()
            heading_hover = self._handle_at(event.position(), heading_handle) is not None
            size_hover = self._handle_at(event.position(), size_handle) is not None
            if (heading_hover, size_hover) != (self._heading_hover, self._size_hover):
                self._heading_hover, self._size_hover = heading_hover, size_hover
                self._update_cursor()
                self.update()
            super().mouseMoveEvent(event)
            return
        delta = event.position() - self._drag
        self._drag = event.position()
        texture = self.texture_rect()
        self._set_center(self.center.x() - delta.x() / texture.width(),
                         self.center.y() - delta.y() / texture.height())
        self.update()

    def mouseReleaseEvent(self, event):
        click = False
        if event.button() == Qt.MouseButton.LeftButton and self._ping_press is not None:
            press, self._ping_press = self._ping_press, None
            click = ((event.position() - press).manhattanLength() < QApplication.startDragDistance()
                     and self.map_rect().contains(event.position()))
        if click:
            self.ping_requested.emit(*self._uv(event.position()))
        if self._resizing is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag_size(event.position())
            resize, self._resizing = self._resizing, None
            if resize and abs(resize.factor - 1.) > .002:
                if self.document.transform_items((resize.item_id,), scale_factor=resize.factor):
                    self.board_changed.emit()
            self._size_hover = self._handle_at(event.position(), size_handle) is not None
            self._update_cursor()
            self.update()
            event.accept()
        elif self._rotating is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag_heading(event.position())
            rotation, self._rotating = self._rotating, None
            if rotation and (item := self.document.get(rotation.item_id)):
                difference = (rotation.heading - item['heading'] + 180) % 360 - 180
                if abs(difference) > .001 and self.document.update(rotation.item_id, heading=round(rotation.heading, 2)):
                    self.board_changed.emit()
            self._heading_hover = self._handle_at(event.position(), heading_handle) is not None
            self._update_cursor()
            self.update()
            event.accept()
        elif self.writable and event.button() == Qt.MouseButton.LeftButton and self._move_from is not None:
            valid = self._move_generation == self.document.generation
            offset = self._move_offset(event.position())
            self._moving = self._move_from = None
            self._move_generation = None
            try:
                if valid and not click and self.document.translate_items(self.selected_ids, *offset):
                    self.board_changed.emit()
            except ValueError as error:
                self.edit_error.emit(str(error))
            self._update_cursor()
            self.update()
        elif event.button() == Qt.MouseButton.LeftButton and self._marquee is not None:
            self._finish_marquee(event.position())
            event.accept()
        elif event.button() == Qt.MouseButton.LeftButton and self._smoke_stroke is not None:
            self._finish_smoke(event.position())
            event.accept()
        elif event.button() == Qt.MouseButton.LeftButton and self._freehand is not None:
            self._finish_freehand(event.position())
            event.accept()
        elif event.button() == Qt.MouseButton.LeftButton and self._box_draft is not None:
            self._finish_box(event.position())
            event.accept()
        elif event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton) and self._drag is not None:
            self._drag = None
            self._update_cursor()
            event.accept()
        elif click:
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        self._heading_hover = self._size_hover = False
        self._update_cursor()
        self.update()
        super().leaveEvent(event)

    def hideEvent(self, event):
        if self._editing_gesture():
            self.cancel_gesture()
        super().hideEvent(event)

    def keyPressEvent(self, event):
        if self.preview_seconds is not None:
            if event.key() == Qt.Key.Key_Escape:
                self.preview_exit_requested.emit()
                event.accept()
                return
            return super().keyPressEvent(event)
        if event.key() == Qt.Key.Key_Escape:
            dragging = self._editing_gesture()
            self.cancel_gesture()
            if dragging:
                event.accept()
                return
            self.select_object(None)
            self.set_tool('select')
        elif self.writable and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.path_points:
            self.finish_path()
        elif self.writable and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.document and self.selected_ids:
            self.cancel_gesture()
            if self.document.remove_items(self.selected_ids):
                self.select_objects(())
        else:
            return super().keyPressEvent(event)
        event.accept()

    def paintEvent(self, _event):
        with QPainter(self) as painter:
            self._paint(painter, self.rect(), self.map_rect(), self.texture_rect(), editing=True)

    def export_image(self):
        if self.land is None:
            raise ValueError('此场景没有可导出的原图')
        scale = 1024 / max(self.land.width(), self.land.height())
        size = QSize(round(self.land.width() * scale) + 46, round(self.land.height() * scale) + 36)
        image = QImage(size, QImage.Format.Format_RGB32)
        frame = self.map_rect(image.rect())
        with QPainter(image) as painter:
            self._paint(painter, image.rect(), frame, frame, editing=False)
        return image

    def _paint(self, painter, viewport, frame, texture, *, editing):
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(viewport, QColor('#E7F1F8'))
        painter.setPen(QPen(QColor(colors.LINE), 1))
        painter.drawRect(QRectF(viewport).adjusted(.5, .5, -.5, -.5))
        if self.land is None:
            painter.setPen(QColor(colors.MUTED))
            painter.drawText(viewport.adjusted(20, 10, -20, -10),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.empty_reason)
            return
        painter.save()
        painter.setClipRect(frame)
        painter.drawImage(texture, self.water)
        painter.drawImage(texture, self.land)
        if not self.registered:
            painter.restore()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor('#80A9C1'), 1))
            painter.drawRect(frame)
            return
        painter.setPen(QPen(QColor(220, 238, 250, 80), .85))
        for i in range(1, len(GRID_ROWS)):
            x = texture.left() + texture.width() * i / len(GRID_ROWS)
            y = texture.top() + texture.height() * i / len(GRID_ROWS)
            painter.drawLine(QPointF(x, frame.top()), QPointF(x, frame.bottom()))
            painter.drawLine(QPointF(frame.left(), y), QPointF(frame.right(), y))
        live = editing
        editing = live and self.preview_seconds is None
        self._paint_points(painter, texture, self.selected if editing else -1)
        if self.document is not None:
            items = (self.document.items if self.preview_seconds is None
                     else self.document.items_at(self.preview_seconds))
            if editing and self._moving:
                items = tuple(self._moving.get(item['id'], item) for item in items)
            rotation = self._rotating if editing else None
            if rotation:
                items = tuple(dict(item, heading=rotation.heading) if item['id'] == rotation.item_id else item
                              for item in items)
            resize = self._resizing if editing else None
            resized = self.document.transformed_items((resize.item_id,), scale_factor=resize.factor) if resize else {}
            if resized:
                items = tuple(resized.get(item['id'], item) for item in items)
            preview = None
            if editing and self.path_points:
                points = self.path_points + ([self._hover] if self._hover else [])
                preview = dict(id='preview', kind='path', points=points, team=self.team, **self.drawing_styles['path'])
            if editing and (stroke := self._freehand) is not None:
                points = stroke.points + ([stroke.tip] if stroke.tip != stroke.points[-1] else [])
                preview = dict(id='preview', kind='stroke', points=points, team=stroke.team, **stroke.style)
            stroke = self._smoke_stroke if editing else None
            smoke_preview = (() if stroke is None else
                             [dict(kind='smoke', u=u, v=v, radius_km=stroke.radius_km, team=stroke.team)
                              for u, v in stroke.points])
            paint_objects(painter, texture, items, frame=frame, map_size_km=self.map_size_km,
                          selected_ids=self.selected_ids if editing else (), preview=preview, previews=smoke_preview)
            if editing and (item := self._transform_item()) is not None:
                item = resized.get(item['id'], item)
                positions = ((rotation.center, rotation.handle) if rotation else heading_handle(item, texture, frame))
                if positions:
                    paint_heading_handle(painter, positions, rotation.heading if rotation else item['heading'],
                                         frame, highlighted=self._heading_hover or bool(rotation),
                                         dragging=bool(rotation))
                if sizes := size_handle(item, texture, frame):
                    paint_size_handle(painter, sizes, highlighted=self._size_hover or bool(resize))
        if editing and self._marquee is not None:
            rect = QRectF(self._marquee.start, self._marquee.end).normalized()
            painter.setPen(QPen(QColor('#B7EFFF'), 1.4, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(111, 196, 243, 45))
            painter.drawRect(rect)
        if editing and self._box_draft is not None:
            painter.setPen(QPen(QColor('#C0F3FF'), 1.3, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(69, 175, 234, 45))
            painter.drawRect(QRectF(self._box_draft.start, self._box_draft.end).normalized())
        if live and self.pings:
            paint_map_pings(painter, self.pings,
                            lambda u, v: QPointF(texture.left() + u * texture.width(),
                                                 texture.top() + v * texture.height()), clip=frame)
        painter.restore()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor('#80A9C1'), 1))
        painter.drawRect(frame)
        painter.setPen(QColor('#36566F'))
        painter.setFont(QFont('Segoe UI', 9, QFont.Weight.DemiBold))
        for i, row in enumerate(GRID_ROWS):
            x = texture.left() + texture.width() * (i + .5) / len(GRID_ROWS)
            y = texture.top() + texture.height() * (i + .5) / len(GRID_ROWS)
            if frame.left() <= x <= frame.right():
                painter.drawText(QRectF(x - 12, frame.top() - 20, 24, 18), Qt.AlignmentFlag.AlignCenter, str(i + 1))
            if frame.top() <= y <= frame.bottom():
                painter.drawText(QRectF(frame.left() - 25, y - 10, 21, 20), Qt.AlignmentFlag.AlignCenter, row)

    def _paint_points(self, painter, texture, selected):
        # Draw all boundaries first so nested capture zones retain their outlines.
        markers = []
        for index, point in enumerate(self.points):
            if not all(_number(point.get(key)) for key in ('u', 'v')):
                continue
            pos = QPointF(texture.left() + point['u'] * texture.width(),
                          texture.top() + point['v'] * texture.height())
            color = QColor('#FFE295' if index == selected else '#C9F4FF')
            ru, rv = point.get('radius_u'), point.get('radius_v')
            if _number(ru) and _number(rv) and ru > 0 and rv > 0:
                fill = QColor(color)
                fill.setAlpha(42 if index == selected else 21)
                painter.setBrush(fill)
                painter.setPen(QPen(color, 2.6 if index == selected else 1.5))
                painter.drawEllipse(pos, ru * texture.width(), rv * texture.height())
            markers.append((pos, str(point.get('name') or '?'), color))
        painter.setFont(QFont('Segoe UI', 9, QFont.Weight.Bold))
        for pos, name, color in markers:
            painter.setBrush(QColor('#17354D'))
            painter.setPen(QPen(color, 1.5))
            width = max(20, painter.fontMetrics().horizontalAdvance(name) + 8)
            badge = QRectF(pos.x() - width / 2, pos.y() - 10, width, 20)
            painter.drawRoundedRect(badge, 6, 6)
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, name)


class TacticalBoardPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('tacticalBoardPanel')
        self.catalog = None
        self._loaded = False
        self._layouts = defaultdict(list)
        self._training_modes = None
        self._pack_layouts = []
        self._layout_error = ''
        self._texture_hash = self._texture_bounds = None
        self._perspective_map = None
        self._prefer_perspective = False
        self._additional_map = None
        self.document = None
        self._active_map = None
        self.room = TacticalRoomController(self)
        self._room_dialog = None
        self._room_mode = 'idle'
        self._room_seen = None
        self._map_pings = []
        self._ping_timer = QTimer(self, interval=16)
        self._ping_timer.timeout.connect(self._update_pings)
        self._applying_room = False
        self._local_board = None
        self._follow_host = False
        self._published_view = None
        self._view_timer = QTimer(self)
        self._view_timer.setInterval(120)
        self._view_timer.timeout.connect(self._publish_view)
        self._ship_catalog = getattr(parent, 'catalog', None) or {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 12)
        layout.setSpacing(7)
        layout.addWidget(FleetPageHeader('战术绘制', 'replays'))
        self.canvas = TacticalMapCanvas()
        self.perspective = TacticalBoardPerspective()
        self.perspective.board = self.canvas
        files = QHBoxLayout()
        files.setSpacing(4)
        self.new_button = self._button(files, '新建', self.new_board)
        self.open_button = self._button(files, '打开', self._open_dialog)
        self.save_button = self._button(files, '保存', lambda: self.save_board())
        save_context = QMenu(self.save_button)
        save_context.addAction('另存为…', self._save_as)
        self.save_button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.save_button.customContextMenuRequested.connect(
            lambda point: save_context.popup(self.save_button.mapToGlobal(point)))
        self.save_button.setToolTip('保存战术板，右键另存为')
        self.export_button = self._button(files, '导出 PNG', self._export_dialog)
        self.file_label = QLabel('未命名战术板')
        self.file_label.setObjectName('subtitle')
        self.file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        files.addWidget(self.file_label, 1)
        self.room_button = self._button(files, '战术室', self.show_room)
        self.room_button.setObjectName('tacticalRoomButton')
        self.room_button.setStyleSheet(_DRAW_TOOL_STYLE)
        layout.addLayout(files)
        selectors = QHBoxLayout()
        selectors.addWidget(QLabel('地图'))
        self.map_combo = _selector('tacticalMapChoice', '地图')
        selectors.addWidget(self.map_combo, 2)
        selectors.addWidget(QLabel('布局'))
        self.variant_combo = _selector('tacticalLayoutChoice', '布局')
        selectors.addWidget(self.variant_combo, 3)
        self.training_modes_button = self._button(selectors, '训练房模式', self._show_training_modes)
        self.training_modes_button.setStyleSheet(_DRAW_TOOL_STYLE)
        self.training_modes_button.hide()
        layout.addLayout(selectors)

        self.tool_rail = TacticalBoardToolRail(self)
        self._style_widgets = {
            'line_style': self.tool_rail.line_style_combo,
            'line_shape': self.tool_rail.line_shape_combo,
            'line_width': self.tool_rail.line_width_spin,
            'outline': self.tool_rail.ship_outline_combo,
        }
        self.tool_buttons = self.tool_rail.tool_buttons
        self.delete_button = self.tool_rail.delete_button
        self.undo_button, self.redo_button = self.tool_rail.undo_button, self.tool_rail.redo_button
        for key, button in self.tool_buttons.items():
            button.clicked.connect(lambda _checked=False, mode=key: self._choose_tool(mode))
        self._smoke_tooltip = self.tool_buttons['smoke'].toolTip()
        options = self.tool_rail.options_layout
        self.ship_class = QComboBox()
        self.ship_class.setAccessibleName('舰种')
        for key, label in (('DD', '驱逐舰'), ('CA', '巡洋舰'), ('CL', '轻巡洋舰'), ('BB', '战列舰'),
                           ('CV', '航空母舰'), ('SS', '潜艇'), ('OTHER', '其他舰船')):
            self.ship_class.addItem(label, key)
        options.addWidget(self.ship_class)
        self.ship_name = QComboBox()
        self.ship_name.setAccessibleName('舰船名称')
        self.ship_name.setEditable(True)
        self.ship_name.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.ship_name.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.ship_name.setMinimumContentsLength(5)
        self.ship_name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.ship_name.lineEdit().setPlaceholderText('舰名（可选）')
        self.ship_name.lineEdit().setMaxLength(80)
        self.ship_name.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.ship_name.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        options.addWidget(self.ship_name)
        self.team_combo = QComboBox()
        self.team_combo.setAccessibleName('绘制阵营')
        for label, key in (('友方', 'friendly'), ('敌方', 'enemy'), ('中立', 'neutral')):
            self.team_combo.addItem(label, key)
        options.addWidget(self.team_combo)
        self.smoke_radius = QDoubleSpinBox()
        self.smoke_radius.setAccessibleName('烟幕半径，公里')
        self.smoke_radius.setPrefix('半径 ')
        self.smoke_radius.setSuffix(' km')
        self.smoke_radius.setRange(.01, 1000)
        self.smoke_radius.setValue(.6)
        options.addWidget(self.smoke_radius)
        self.tool_hint = InstructionLabel(terms=('Shift', 'Alt', 'Esc', '回车', '双击', '按住左键', '松开', '按住拖动', '点击放舰', '拖动旋转', '拖动圆点旋转', '只读'))
        self.tool_hint.setObjectName('subtitle')
        self.tool_hint.setWordWrap(True)

        controls = QHBoxLayout()
        self.map_details = QLabel()
        self.map_details.setObjectName('subtitle')
        self.map_details.setWordWrap(True)
        controls.addWidget(self.map_details, 1)
        self.zoom_readout = QLabel('100%')
        self.zoom_readout.setAccessibleName('显示比例')
        controls.addWidget(self.zoom_readout)
        self.zoom_out = QPushButton('−')
        self.zoom_out.setAccessibleName('缩小地图')
        self.zoom_in = QPushButton('＋')
        self.zoom_in.setAccessibleName('放大地图')
        self.fit_button = QPushButton('适应窗口')
        for button in (self.zoom_out, self.zoom_in, self.fit_button):
            controls.addWidget(button)
        self.perspective_button = QToolButton(self)
        self.perspective_button.setText('立体预览')
        self.perspective_button.setCheckable(True)
        self.perspective_button.setStyleSheet(_DRAW_TOOL_STYLE)
        controls.addWidget(self.perspective_button)
        layout.addLayout(controls)
        self.map_views = QStackedWidget(self)
        self.map_views.addWidget(self.canvas)
        self.map_views.addWidget(self.perspective)
        map_area = QHBoxLayout()
        map_area.setSpacing(8)
        self.chat = TacticalRoomChat(self)
        map_area.addWidget(self.tool_rail)
        map_area.addWidget(self.map_views, 1)
        map_area.addWidget(self.chat)
        layout.addLayout(map_area, 1)
        layout.addWidget(self.tool_hint)
        self.timeline = TacticalBoardTimeline(self)
        layout.addWidget(self.timeline)
        self.source = QLabel()
        self.source.setObjectName('subtitle')
        self.source.setWordWrap(True)
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.source)
        headers = ['据点', '网格', '中心 (X, Z)', '半径 / 直径', '每次加分', '跳分间隔']
        self.table = QTableWidget(0, len(headers))
        self.table.setObjectName('tacticalCapturePoints')
        self.table.setAccessibleName('据点参数，中心和尺寸使用场景单位')
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        style_table(self.table)
        self.table.verticalHeader().setDefaultSectionSize(28)
        layout.addWidget(self.table)

        self.map_combo.currentIndexChanged.connect(self._change_map)
        self.variant_combo.currentIndexChanged.connect(self._change_variant)
        self.table.itemSelectionChanged.connect(self._select_capture_point)
        self.zoom_in.clicked.connect(lambda: self._zoom_view(1.25))
        self.zoom_out.clicked.connect(lambda: self._zoom_view(1 / 1.25))
        self.fit_button.clicked.connect(self._fit_view)
        self.canvas.zoom_changed.connect(lambda _value: self._zoom_changed())
        self.perspective.camera_changed.connect(self._zoom_changed)
        self.perspective_button.toggled.connect(self._toggle_perspective)
        self.canvas.tool_changed.connect(self._tool_changed)
        self.canvas.selection_changed.connect(self._refresh_actions)
        self.canvas.board_changed.connect(self._refresh_actions)
        self.canvas.placement_requested.connect(self._place)
        self.canvas.box_requested.connect(lambda u, v, w, h: self._place('box', u, v, width=w, height=h))
        self.canvas.annotation_edit_requested.connect(self._edit_annotation_text)
        self.canvas.ping_requested.connect(self._send_ping)
        self.perspective.ping_requested.connect(self._send_ping)
        self.canvas.path_requested.connect(self._add_path)
        self.canvas.menu_requested.connect(self._object_menu)
        self.canvas.preview_exit_requested.connect(self.timeline.stop)
        self.canvas.edit_error.connect(self._error)
        self.timeline.position_changed.connect(self._preview_position)
        self.timeline.playing_changed.connect(self._playing_changed)
        self.timeline.stopped.connect(self._stop_preview)
        self.ship_class.currentIndexChanged.connect(self._ship_names)
        self.team_combo.currentIndexChanged.connect(self._change_team)
        self.smoke_radius.valueChanged.connect(self._change_smoke_radius)
        for field, control in self._style_widgets.items():
            if field == 'line_width':
                control.setKeyboardTracking(False)
                control.valueChanged.connect(lambda value: self._edit_drawing_style('line_width', value))
            else:
                control.currentIndexChanged.connect(
                    lambda index, field=field, control=control:
                    self._edit_drawing_style(field, control.itemData(index)) if index >= 0 else None)
        self.tool_rail.copy_button.clicked.connect(self._copy_selection)
        self.tool_rail.paste_button.clicked.connect(self._paste_selection)
        self.tool_rail.duplicate_button.clicked.connect(self._duplicate_selection)
        self.delete_button.clicked.connect(self._delete_selected)
        self.undo_button.clicked.connect(lambda: self._history('undo'))
        self.redo_button.clicked.connect(lambda: self._history('redo'))
        self.tool_rail.scale_down_button.clicked.connect(lambda: self._transform_selection(scale_factor=1 / 1.18))
        self.tool_rail.scale_up_button.clicked.connect(lambda: self._transform_selection(scale_factor=1.18))
        self.tool_rail.rotate_left_button.clicked.connect(lambda: self._transform_selection(rotation_degrees=-15))
        self.tool_rail.rotate_right_button.clicked.connect(lambda: self._transform_selection(rotation_degrees=15))
        QApplication.clipboard().dataChanged.connect(self._refresh_rail_actions)
        self.room.changed.connect(self._room_changed)
        self.room.board_received.connect(self._receive_board)
        self.room.view_received.connect(self._receive_view)
        self.room.ping_received.connect(self._receive_ping)
        self.room.chat_received.connect(self.chat.append_message)
        self.room.chat_history_received.connect(self.chat.set_history)
        self.chat.send_requested.connect(self._send_chat)
        self.room.notice.connect(self._room_notice)
        self._shortcuts = []
        for key, callback in ((QKeySequence.StandardKey.New, self.new_board),
                              (QKeySequence.StandardKey.Open, self._open_dialog),
                              (QKeySequence.StandardKey.Save, lambda: self.save_board()),
                              (QKeySequence.StandardKey.SaveAs, self._save_as)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)
        # Scope editor keys to the canvas so typing or pasting a ship name uses normal text shortcuts.
        for key, callback in ((QKeySequence.StandardKey.SelectAll, self._select_all),
                              (QKeySequence.StandardKey.Copy, self._copy_selection),
                              (QKeySequence.StandardKey.Paste, self._paste_selection),
                              ('Ctrl+Z', lambda: self._history('undo')),
                              ('Ctrl+Y', lambda: self._history('redo')),
                              ('Ctrl+Shift+Z', lambda: self._history('redo')),
                              ('Ctrl+D', self._duplicate_selection),
                              ('V', lambda: self._choose_tool('select')),
                              ('M', lambda: self._choose_tool('marquee')),
                              ('B', lambda: self._choose_tool('smoke')),
                              ('F', lambda: self._choose_tool('freehand')),
                              ('T', lambda: self._choose_tool('text')),
                              ('P', lambda: self._choose_tool('ping'))):
            shortcut = QShortcut(QKeySequence(key), self.canvas)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)
        self._ship_names()
        self._tool_changed('select')
        self._refresh_actions()
        self._zoom_changed()

    def _button(self, layout, text, callback):
        button = QToolButton(self)
        button.setText(text)
        button.clicked.connect(lambda _checked=False: callback())
        layout.addWidget(button)
        return button

    def _ship_names(self):
        from .combat_layers import ship_kind
        kind = self.ship_class.currentData()
        names = {row['display_name'] for row in self._ship_catalog.values()
                 if row.get('display_name') and ship_kind(row.get('species')) == kind}
        self.ship_name.clear()
        self.ship_name.addItems(sorted(names))
        self.ship_name.setCurrentIndex(-1)

    def _change_team(self):
        self.canvas.team = self.team_combo.currentData()
        self.canvas.update()

    def _change_smoke_radius(self, radius):
        self.canvas.smoke_radius_km = radius

    def _choose_tool(self, tool):
        if self.map_views.currentWidget() is self.perspective:
            return
        if tool not in _PASSIVE_TOOLS and not self._can_edit():
            return
        if tool == 'smoke' and not self.canvas.map_size_km:
            return
        if self._follow_host and tool != 'ping':
            self.set_follow_host(False)
        if self.canvas.preview_seconds is not None and tool != 'ping':
            self.timeline.stop()
        self.canvas.set_tool(tool)
        target = self.tool_rail.text_input if self.canvas.tool == tool and tool in ANNOTATION_KINDS else self.canvas
        target.setFocus(Qt.FocusReason.OtherFocusReason)

    def _tool_changed(self, tool):
        perspective = self.map_views.currentWidget() is self.perspective
        editing = self.canvas.preview_seconds is None and not perspective
        self.tool_buttons[tool].setChecked(True)
        self.team_combo.setVisible(editing and tool in ('ship', 'path', 'freehand', 'smoke'))
        self.ship_class.setVisible(editing and tool == 'ship')
        self.ship_name.setVisible(editing and tool == 'ship')
        self.smoke_radius.setVisible(editing and tool == 'smoke')
        self.tool_rail.set_text_visible(editing and self._can_edit() and tool in ANNOTATION_KINDS)
        self.tool_rail.text_input.setPlaceholderText('框内文字（可选）' if tool == 'box' else '输入标注文字')
        hints = {'select': '点击指示位置 · 拖动移动 · Shift 点击补选或取消单个图元',
                 'marquee': '拖出选框 · Shift 补选 · 拖动选中的图元批量移动',
                 'ship': '点击放舰 · 拖动圆点旋转',
                 'path': '逐点点击 · 双击或回车完成 · Esc 取消',
                 'freehand': '按住左键绘制 · 松开保留一笔 · Esc 取消',
                 'smoke': '点击放置单个烟幕 · 按住拖动连续布设',
                 'text': '输入文字后点击放置 · 双击现有标注可编辑',
                 'box': '点击放置或拖出区域框 · 框内可加文字',
                 'ping': '点击指示地图位置 · 也可按 Alt 单击'}
        if perspective:
            terrain = self.perspective.terrain
            source = getattr(terrain, 'source', '原生底图')
            hint = f'{source} · 点击指示位置 · 拖动旋转，双击复位'
        elif self.document is None:
            hint = '拖动或缩放预览' if self.canvas.land is not None else ''
        else:
            hint = hints[tool] if editing else '动画预览 · 停止以返回编辑'
        if self.room.mode == 'guest' and not self.room.can_edit:
            hint = ('正在同步更改' if self.room.connected and self.room.role == 'editor' else
                    '只读观看 · 可缩放地图和播放推演' if self.room.connected else '正在连接' if self.room.busy
                    else '连接中断 · 可在房间中重连')
        self.tool_hint.setText(hint)
        self.canvas.setToolTip(hint + ' · 滚轮缩放，中键拖动平移')
        self._refresh_style_controls()

    def _preview_position(self, seconds):
        if self.document is None or self.canvas.path_points or not self.timeline.duration_s:
            return
        entering = self.canvas.preview_seconds is None
        self.canvas.preview_seconds = seconds
        if entering:
            self.canvas.cancel_gesture()
            self._tool_changed(self.canvas.tool)
        self.canvas.update()
        self.perspective.update()

    def _playing_changed(self, playing):
        if playing:
            self._preview_position(self.timeline.position_s)

    def _stop_preview(self):
        if self.canvas.preview_seconds is not None:
            self.canvas.preview_seconds = None
            self.canvas.cancel_gesture()
            self._tool_changed(self.canvas.tool)

    def _sync_timeline(self):
        document = self.document
        duration = document.animation_duration if document else 0
        markers = []
        selected = document.get(self.canvas.selected_id) if document and self.canvas.selected_id else None
        if selected and selected['kind'] == 'ship':
            track = document.get_ship_animation(selected['id'])
            if track:
                time = track['departure_seconds']
                markers.append(time)
                for index, wait in enumerate(track['wait_seconds']):
                    time += wait
                    markers.append(time)
                    if index < len(track['leg_seconds']):
                        time += track['leg_seconds'][index]
                        markers.append(time)
        elif selected and selected['kind'] == 'smoke':
            track = document.get_smoke_animation(selected['id'])
            if track:
                markers = [track['start_seconds'], track['end_seconds']]
        self.timeline.set_timeline(duration, markers)
        self.timeline.setEnabled(bool(duration) and not self.canvas.path_points)
        self.timeline.setVisible(bool(duration))
        self.canvas.setMinimumHeight(180 if duration else 218)
        self.perspective.setMinimumHeight(self.canvas.minimumHeight())

    def _refresh_actions(self):
        document = self.document
        ready = document is not None
        writable = self._can_edit()
        local = self.room.mode == 'idle'
        flat_view = self.map_views.currentWidget() is self.canvas
        for key, button in self.tool_buttons.items():
            button.setEnabled(flat_view and ready and (key in _PASSIVE_TOOLS or writable)
                              and (key != 'smoke' or self.canvas.map_size_km is not None))
        self.tool_buttons['smoke'].setToolTip(self._smoke_tooltip if self.canvas.map_size_km else '当前底图缺少已核验的公里比例')
        self.save_button.setEnabled(ready and (self.room.mode != 'guest' or self._local_board is not None))
        self.new_button.setEnabled(ready and local)
        self.open_button.setEnabled(local)
        self.map_combo.setEnabled(local)
        selectable = any(self.variant_combo.itemData(i) is not None for i in range(self.variant_combo.count()))
        self.variant_combo.setEnabled(self.room.mode != 'guest' and selectable)
        self.export_button.setEnabled(self.canvas.land is not None or (not flat_view and self.perspective.terrain is not None))
        self.perspective_button.setEnabled(self.canvas.land is not None)
        editing = flat_view and ready and writable and self.canvas.preview_seconds is None
        self.undo_button.setEnabled(editing and (document.can_undo or bool(self.canvas.path_points)))
        self.redo_button.setEnabled(editing and document.can_redo and not self.canvas.path_points)
        self._refresh_rail_actions()
        title = document.path.name if ready and document.path else '未命名战术板'
        if not ready:
            title = '未载入底图'
        if ready and self.room.mode == 'guest' and self._local_board is not None and not document.path:
            title = '房间战术板'
        self.file_label.setText(('● ' if ready and (document.dirty or len(self.canvas.path_points) >= 2) else '') + title)
        self.file_label.setToolTip(str(document.path) if ready and document.path else title)
        self._sync_timeline()
        self.canvas.update()
        self.perspective.update()
        if (ready and self.room.mode != 'idle' and writable and not self._applying_room
                and self._room_seen is not None and self._room_seen != (document, document.generation)):
            self._room_seen = (document, document.generation)
            if self._follow_host:
                self.set_follow_host(False)
            self.room.submit_local(document.snapshot())

    def _can_edit(self):
        if self.room.mode == 'idle':
            return True
        return self.room.can_edit and (self.room.mode == 'host' or self._local_board is not None)

    def _selection_available(self):
        return (self.document is not None and self.map_views.currentWidget() is self.canvas
                and self.canvas.preview_seconds is None)

    def _refresh_rail_actions(self):
        selected = frozenset(self.canvas.selected_ids)
        viewing = self._selection_available()
        editable = viewing and self._can_edit()
        copyable = viewing and selected and any(
            item['kind'] != 'range' and item['id'] in selected for item in self.document.items)
        mime = QApplication.clipboard().mimeData()
        self.tool_rail.set_selection_count(len(selected) if viewing else 0)
        self.tool_rail.copy_button.setEnabled(bool(copyable))
        self.tool_rail.duplicate_button.setEnabled(bool(editable and copyable))
        self.tool_rail.paste_button.setEnabled(bool(editable and mime and mime.hasFormat(_BOARD_CLIPBOARD)))
        self.delete_button.setEnabled(bool(editable and selected))
        self.tool_rail.set_transform_enabled(bool(editable and not self.canvas.path_points and selected and any(
            item['id'] in selected and item['kind'] in _TRANSFORMABLE for item in self.document.items)))
        self._refresh_style_controls()

    def _selected_style_items(self):
        if self.canvas.tool not in ('select', 'marquee') or not self._selection_available():
            return ()
        selected = set(self.canvas.selected_ids)
        return tuple(item for item in self.document.items if item['id'] in selected and item['kind'] in _LINE_DEFAULTS)

    def _refresh_style_controls(self):
        styles = []
        if self._selection_available():
            kind = _STYLE_TOOLS.get(self.canvas.tool)
            if kind is not None:
                styles = [self.canvas.drawing_styles[kind]]
            else:
                styles = [{field: item.get(field, default) for field, default in _LINE_DEFAULTS[item['kind']].items()}
                          for item in self._selected_style_items()]
        displayed = {field: list(dict.fromkeys(style[field] for style in styles if field in style))
                     for field in self._style_widgets}
        editable = self._can_edit()
        self.tool_rail.set_line_options_visible(bool(displayed['line_style']), geometry=bool(displayed['line_shape']))
        self.tool_rail.set_ship_outline_visible(bool(displayed['outline']))
        for field, control in self._style_widgets.items():
            values = displayed[field]
            control.setEnabled(editable and bool(values))
            if not values:
                continue
            with QSignalBlocker(control):
                if field == 'line_width':
                    control.setValue(values[0])
                    control.setToolTip('选中线条包含多种粗细 · 调整后应用于所选线条' if len(values) > 1
                                       else '线条粗细（像素）')
                else:
                    control.setCurrentIndex(control.findData(values[0]) if len(values) == 1 else -1)

    def _edit_drawing_style(self, field, value):
        if not self._selection_available() or not self._can_edit():
            return
        if kind := _STYLE_TOOLS.get(self.canvas.tool):
            options = self.canvas.drawing_styles[kind]
            if field in options:
                options[field] = value
                self.canvas.update()
            return
        targets = [item for item in self._selected_style_items() if field in _LINE_DEFAULTS[item['kind']]
                   and item.get(field, _LINE_DEFAULTS[item['kind']][field]) != value]
        if not targets:
            return
        saved = None if all(_LINE_DEFAULTS[item['kind']][field] == value for item in targets) else value
        try:
            if self.document.update_items((item['id'] for item in targets), **{field: saved}):
                self._refresh_actions()
        except ValueError as exc:
            self._error(exc)
            self._refresh_style_controls()

    def _transform_selection(self, *, scale_factor=1., rotation_degrees=0.):
        if (not self._selection_available() or not self._can_edit() or not self.canvas.selected_ids
                or self.canvas.path_points):
            return
        self.canvas.cancel_gesture()
        if self.document.transform_items(self.canvas.selected_ids, scale_factor=scale_factor,
                                         rotation_degrees=rotation_degrees):
            self._refresh_actions()
        self.canvas.setFocus(Qt.FocusReason.OtherFocusReason)

    def _select_all(self):
        if self._selection_available():
            self.canvas.select_objects(item['id'] for item in self.document.items)

    def _copy_selection(self):
        if not self._selection_available() or not self.canvas.selected_ids:
            return
        fragment = self.document.copy_items(self.canvas.selected_ids)
        if fragment['items']:
            raw = json.dumps(fragment, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
            if len(raw) > _CLIPBOARD_LIMIT:
                self._error('所选图元过多，请分批复制。')
                return
            mime = QMimeData()
            mime.setData(_BOARD_CLIPBOARD, raw)
            QApplication.clipboard().setMimeData(mime)
            self.canvas.setFocus(Qt.FocusReason.OtherFocusReason)

    def _paste_selection(self):
        if not self._selection_available() or not self._can_edit():
            return
        mime = QApplication.clipboard().mimeData()
        if not mime or not mime.hasFormat(_BOARD_CLIPBOARD):
            return
        raw = mime.data(_BOARD_CLIPBOARD)
        try:
            if raw.size() > _CLIPBOARD_LIMIT:
                raise ValueError('剪贴板中的图元过多。')
            fragment = json.loads(bytes(raw))
        except (ValueError, RecursionError):
            self._error('剪贴板中的战术板图元无法读取。')
            return
        self._insert_selection(fragment)

    def _duplicate_selection(self):
        if self._selection_available() and self._can_edit() and self.canvas.selected_ids:
            self._insert_selection(self.document.copy_items(self.canvas.selected_ids))

    def _insert_selection(self, fragment):
        if self.canvas.path_points and not self.canvas.finish_path():
            return
        self.canvas.cancel_gesture()
        if not self._selection_available() or not self._can_edit():
            return
        try:
            ids = self.document.paste_items(fragment)
        except ValueError as error:
            self._error(error)
        else:
            if ids:
                self.canvas.select_objects(ids)
                self.canvas.setFocus(Qt.FocusReason.OtherFocusReason)

    def _valid_edit(self, document, generation):
        return (self._can_edit() and self.document is document and document.generation == generation
                and self.canvas.preview_seconds is None)

    def show_room(self):
        if self._room_dialog is None:
            self._room_dialog = TacticalRoomDialog(self)
        self._room_dialog.refresh()
        self._room_dialog.show()
        self._room_dialog.raise_()
        self._room_dialog.activateWindow()

    def _room_notice(self, text):
        self.room_button.setToolTip(text)
        if not self._room_dialog or not self._room_dialog.isVisible():
            if text:
                self.tool_hint.setText(text)

    def _room_changed(self):
        mode = self.room.mode
        if self._room_mode != mode:
            self._room_mode = mode
            self.chat.clear()
            self._published_view = None
            if mode == 'host':
                self._view_timer.start()
            else:
                self._view_timer.stop()
            if mode != 'guest':
                self.set_follow_host(False)
            self._room_seen = ((self.document, self.document.generation)
                               if mode == 'host' and self.document else None)
            if mode == 'idle' and self._local_board is not None:
                original = self._local_board
                self._local_board = None
                self._select_board_map(original.map_id)
                self._show_map(original.map_id, document=original.document, layers=original.layers)
                if original.document is None:
                    self.variant_combo.setCurrentIndex(self.variant_combo.findData(original.layout_id))
                self.canvas.zoom = original.zoom
                self.canvas.center = original.center
                self.canvas.zoom_changed.emit(original.zoom)
                self.canvas.select_objects(original.selection)
        writable = self._can_edit()
        if self.canvas.writable and not writable:
            self.canvas.writable = False
            self.canvas.cancel_gesture()
            if self.room.role != 'editor' or not self.room.connected:
                self.canvas.set_tool('select')
        else:
            self.canvas.writable = writable
        labels = {'idle': '战术室', 'host': '房间 · 房主', 'guest': '房间 · 只读'}
        if mode == 'guest':
            if not self.room.connected:
                labels[mode] = '房间 · 连接中' if self.room.busy else '房间 · 已断线'
            elif self.room.role == 'editor':
                labels[mode] = '房间 · 可编辑'
        self.room_button.setText(labels[mode])
        if self.room.chat_available:
            self.chat.set_room(True, '已连接')
        else:
            status = ('加入战术室后可聊天' if mode == 'idle' else '正在连接战术室' if self.room.busy else
                      '房主客户端暂未支持聊天' if self.room.connected else '连接已断开')
            self.chat.set_room(False, status)
        self._tool_changed(self.canvas.tool)
        self._refresh_actions()

    def _send_chat(self, value):
        if self.room.send_chat(value):
            self.chat.message_sent()

    def _receive_board(self, payload):
        if self.room.mode == 'idle':
            return
        self._applying_room = True
        try:
            if self.room.mode == 'guest' and self._local_board is None:
                document = TacticalBoardDocument.from_snapshot(payload)
                layers = self._verified_layers(document)
                old_layers = ((self.canvas.water, self.canvas.land, self._texture_hash)
                              if self.canvas.land is not None else None)
                self._local_board = _LocalBoard(self._active_map, self.document, old_layers,
                                               self.variant_combo.currentData(), self.canvas.zoom,
                                               QPointF(self.canvas.center), self.canvas.selected_ids)
                self._select_board_map(document.map_id)
                self._show_map(document.map_id, document=document, layers=layers)
            elif self.document is not None:
                layout_id = payload['map']['layout_id']
                layout = next((row for row in self._layouts.get(self.document.map_id, ())
                               if row['id'] == layout_id), None)
                if layout_id is not None and layout is None:
                    raise ValueError('此战术板所需的据点布局不可用')
                if self.document.accept_room_snapshot(payload, record_history=self.room.mode == 'host'):
                    self.canvas.cancel_gesture()
                    self.canvas.select_objects(self.canvas.selected_ids)
                    if self.variant_combo.currentData() != self.document.layout_id:
                        index = self.variant_combo.findData(layout_id)
                        if index < 0:
                            label = f"{layout['label']} · {layout['build']}" if layout else '无据点布局'
                            index = self.variant_combo.count()
                            self.variant_combo.addItem(label, layout_id)
                        self.variant_combo.setCurrentIndex(index)
            if self.document is not None:
                self._room_seen = (self.document, self.document.generation)
        except (ValueError, OSError) as exc:
            self.room.leave()
            self._room_notice(str(exc))
            if self._room_dialog:
                self._room_dialog.show_notice(str(exc))
            return
        finally:
            self._applying_room = False
        self._room_changed()
        if self.room.last_view:
            self._receive_view(self.room.last_view)

    def set_follow_host(self, follow):
        self._follow_host = bool(follow) and self.room.mode == 'guest'
        if self._room_dialog:
            with QSignalBlocker(self._room_dialog.follow):
                self._room_dialog.follow.setChecked(self._follow_host)
        if self._follow_host:
            self.canvas.cancel_gesture()
            self.canvas.set_tool('select')
            if self.room.last_view:
                self._receive_view(self.room.last_view)

    def _publish_view(self):
        if self.room.mode != 'host' or self.document is None:
            return
        view = dict(zoom=self.canvas.zoom, u=self.canvas.center.x(), v=self.canvas.center.y(),
                    seconds=self.canvas.preview_seconds)
        if view != self._published_view:
            self._published_view = view
            self.room.publish_view(view)

    def _receive_view(self, view):
        if not self._follow_host or self.room.mode != 'guest' or self._local_board is None:
            return
        self.canvas.zoom = max(1., min(self.canvas.max_zoom, view['zoom']))
        self.canvas._set_center(view['u'], view['v'])
        self.canvas.zoom_changed.emit(self.canvas.zoom)
        self.canvas._update_cursor()
        self.canvas.update()
        if view['seconds'] is None:
            if self.canvas.preview_seconds is not None:
                self.timeline.stop()
        elif self.timeline.duration_s:
            self.timeline.pause()
            self.timeline.seek(view['seconds'])

    def _send_ping(self, u, v):
        self._receive_ping({'u': u, 'v': v})
        self.room.publish_ping(u, v)

    def _receive_ping(self, ping):
        if self.canvas.land is None or not self.canvas.registered or not self.isVisible():
            return
        self._map_pings.append((ping['u'], ping['v'], time.monotonic()))
        self._map_pings = self._map_pings[-6:]
        self._update_pings()
        if not self._ping_timer.isActive():
            self._ping_timer.start()

    def _update_pings(self):
        now = time.monotonic()
        self._map_pings = [ping for ping in self._map_pings if now - ping[2] < _PING_DURATION]
        frames = tuple((u, v, (now - start) / _PING_DURATION) for u, v, start in self._map_pings)
        self.canvas.pings = self.perspective.pings = frames
        self.map_views.currentWidget().update()
        if not frames:
            self._ping_timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._loaded:
            self._loaded = True
            self._load()

    def hideEvent(self, event):
        self.timeline.pause()
        self._map_pings.clear()
        self._update_pings()
        super().hideEvent(event)

    def _load(self):
        from ..tactical_map_catalog import load_map_catalog, load_training_room_modes, training_map_pool

        try:
            self.catalog = load_map_catalog()
        except (OSError, ValueError) as exc:
            self.canvas.set_art(reason='无法读取客户端地图目录')
            self.source.setText(str(exc))
            self.table.hide()
            return
        try:
            self._training_modes = load_training_room_modes()
        except (OSError, ValueError, KeyError, TypeError):
            self._training_modes = None
        try:
            data = json.loads((_root() / 'tactical-layouts.json').read_bytes())
            if data['schema_version'] != 1:
                raise ValueError('不支持的据点资料版本')
            for row in data['layouts']:
                self._layouts[row['map_id']].append(row)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self._layouts.clear()
            self._layout_error = f'据点资料无法读取（{exc}）'

        maps = sorted(training_map_pool(self.catalog, self._training_modes), key=lambda item: item.map_id)
        preferred = max(maps, key=lambda item: (
            item.has_art, item.map_id == '40_Okinawa', len(self._layouts.get(item.map_id, ())),
            any(row.get('build') == self.catalog.client_version for row in self._layouts.get(item.map_id, ()))),
            default=None)
        with QSignalBlocker(self.map_combo):
            for item in maps:
                labels = dict.fromkeys(value for value in (item.label, item.label_en, item.map_id) if value)
                self.map_combo.addItem(' · '.join(labels), item.map_id)
            if not (self._training_modes and self._training_modes.complete):
                for item in self.catalog.maps:
                    if (item.client_version != self.catalog.inventory_version or item.category_label != '编号地图'
                            or not item.has_minimap_pair or item.has_art):
                        continue
                    self.map_combo.addItem(f'{item.label} · 待配准', item.map_id)
                    self.map_combo.model().item(self.map_combo.count() - 1).setEnabled(False)
            if preferred:
                self.map_combo.setCurrentIndex(self.map_combo.findData(preferred.map_id))
        self._change_map()

    @staticmethod
    def _read_layers(map_id):
        from ..tactical_map_catalog import read_map_art

        return TacticalBoardPanel._decode_layers(*read_map_art(map_id))

    @staticmethod
    def _decode_layers(water_png, land_png):
        water, land = QImage.fromData(water_png), QImage.fromData(land_png)
        if water.isNull() or land.isNull():
            raise ValueError('PNG 解码失败')
        return water, land, hashlib.sha256(land_png).hexdigest()

    def _change_map(self):
        map_id = self.map_combo.currentData()
        current = self.map_combo.model().item(self.map_combo.currentIndex())
        if current is not None and not current.isEnabled():
            with QSignalBlocker(self.map_combo):
                self.map_combo.setCurrentIndex(self.map_combo.findData(self._active_map))
            return
        if self.room.mode != 'idle' and map_id != self._active_map:
            with QSignalBlocker(self.map_combo):
                self.map_combo.setCurrentIndex(self.map_combo.findData(self._active_map))
            return
        if self._active_map is not None and map_id != self._active_map and not self.confirm_discard():
            with QSignalBlocker(self.map_combo):
                self.map_combo.setCurrentIndex(self.map_combo.findData(self._active_map))
            return
        self._show_map(map_id)

    def _remove_additional_map(self):
        if self._additional_map is not None:
            with QSignalBlocker(self.map_combo):
                self.map_combo.removeItem(self.map_combo.findData(self._additional_map))
            self._additional_map = None

    def _select_board_map(self, map_id):
        if self._additional_map != map_id:
            self._remove_additional_map()
        with QSignalBlocker(self.map_combo):
            index = self.map_combo.findData(map_id)
            if map_id and index < 0:
                entry = next(row for row in self.catalog.maps if row.map_id == map_id)
                self._additional_map = map_id
                index = self.map_combo.count()
                self.map_combo.addItem(f'{entry.label} · 已保存战术板', map_id)
            self.map_combo.setCurrentIndex(index)

    def _show_map(self, map_id, *, layers=None, document=None):
        entry = next((item for item in self.catalog.maps if item.map_id == map_id), None) if self.catalog else None
        self.timeline.stop()
        self._active_map = map_id
        if self._additional_map != map_id:
            self._remove_additional_map()
        modes = self._training_modes.maps.get(map_id, ()) if self._training_modes else ()
        self._pack_layouts = [row for row in self._layouts.get(map_id, ())
                              if row.get('evidence', {}).get('map_pack_samples')
                              and row.get('build') == self.catalog.client_version]
        show_pack = self._pack_layouts and not (self._training_modes and self._training_modes.complete)
        self.training_modes_button.setVisible(bool(modes or show_pack))
        self.training_modes_button.setText(f'训练房模式 {len(modes)}' if modes else f'地图包布局 {len(self._pack_layouts)}')
        self.document = None
        self.canvas.set_document(None, None)
        self.canvas.set_tool('select')
        self._texture_hash = self._texture_bounds = None
        if entry is not None:
            detail = ('已保存战术板' if map_id == self._additional_map else
                      f'训练房 · {self._training_modes.region}' if modes else
                      '地图包录像已核验' if show_pack else
                      '常规对战地图 · 训练房可选模式待核验')
            self.map_details.setText(f'{detail} · 客户端 {entry.client_version}')
            self.map_details.setToolTip('网格等分完整客户端底图，每边 10 格。' if entry.has_art else detail)
        if entry is not None and entry.has_art:
            try:
                water, land, self._texture_hash = layers if layers is not None else self._read_layers(map_id)
                self._texture_bounds = dict(zip(('min_x', 'max_x', 'min_z', 'max_z'), entry.bounds))
                self.canvas.set_art(water, land)
            except (OSError, ValueError) as exc:
                self.canvas.set_art(reason=f'无法读取此地图底图\n{exc}')
        else:
            reason = '此场景的地图纹理尚未配准' if entry and entry.has_minimap_pair else '此场景缺少完整的地图纹理'
            self.canvas.set_art(reason=reason if entry else '地图目录为空')

        expected = {scenario.casefold() for scenario, _ in modes}
        variants = (row for row in self._layouts.get(map_id, ()) if
                    self._training_modes is None or not self._training_modes.complete
                    or row.get('scenario', '').casefold() in expected
                    or (document is not None and row['id'] == document.layout_id))
        variants = sorted(variants, key=lambda row: (
            row.get('build') != self.catalog.client_version, row.get('label', ''), row['id']))
        with QSignalBlocker(self.variant_combo):
            self.variant_combo.clear()
            for variant in variants:
                self.variant_combo.addItem(f"{variant['label']} · {variant['build']}", variant['id'])
            if not variants:
                self.variant_combo.addItem('待核验据点布局', None)
            if document is not None:
                if document.layout_id is None and variants:
                    self.variant_combo.addItem('无据点布局', None)
                self.variant_combo.setCurrentIndex(self.variant_combo.findData(document.layout_id))
            self.variant_combo.setEnabled(bool(variants))
        self._change_variant()
        self._set_document(document if document is not None else self._blank_document())
        self._switch_perspective(self._prefer_perspective and self.canvas.land is not None)

    def _show_training_modes(self):
        modes = self._training_modes.maps.get(self._active_map, ()) if self._training_modes else ()
        if not modes and not self._pack_layouts:
            return
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle('训练房模式' if modes else '地图包布局')
        dialog.resize(670, 350)
        layout = QVBoxLayout(dialog)
        caption = QLabel(f'{self._training_modes.region} 服训练房选单' if modes else '地图包录像中的模式与布局')
        caption.setObjectName('subtitle')
        layout.addWidget(caption)
        entries = modes or [(row['scenario'], row['label']) for row in self._pack_layouts]
        table = QTableWidget(len(entries), 3, dialog)
        table.setHorizontalHeaderLabels(['名称', '模式编号', '点位资料'])
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        style_table(table)
        captured = {row.get('scenario', '').casefold() for row in self._layouts.get(self._active_map, ())}
        for row, (code, label) in enumerate(entries):
            available = '已有录像布局' if code.casefold() in captured else '待核验'
            for col, value in enumerate((label, code, available)):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                table.setItem(row, col, cell)
        layout.addWidget(table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.open()

    def _blank_document(self):
        if self._texture_bounds is None or self.canvas.land is None:
            return None
        try:
            return TacticalBoardDocument(self._active_map, self.catalog.client_version,
                                         self.variant_combo.currentData(), minimap_sha256=self._texture_hash,
                                         world_bounds=self._texture_bounds)
        except ValueError as exc:
            self.map_details.setToolTip(f'此地图只读：{exc}')
            return None

    def _set_document(self, document):
        self.timeline.stop()
        self._map_pings.clear()
        self._update_pings()
        self.document = document
        size = None
        if document and (scale := distance_km_per_unit(document.client_version)):
            bounds = self._texture_bounds
            size = ((bounds['max_x'] - bounds['min_x']) * scale, (bounds['max_z'] - bounds['min_z']) * scale)
        self.canvas.set_document(document, size)
        self._refresh_actions()

    def _change_variant(self):
        map_id = self.map_combo.currentData()
        variant_id = self.variant_combo.currentData()
        if self.document and self.document.layout_id != variant_id:
            if self.room.mode == 'guest':
                with QSignalBlocker(self.variant_combo):
                    self.variant_combo.setCurrentIndex(self.variant_combo.findData(self.document.layout_id))
                return
            self.timeline.stop()
            if self.room.mode == 'idle' and not (self.document.path or self.document.can_undo or self.document.can_redo):
                self._set_document(self._blank_document())
            else:
                self.document.set_layout(variant_id)
            self._refresh_actions()
        variant = next((row for row in self._layouts.get(map_id, ()) if row['id'] == variant_id), {})
        evidence = variant.get('evidence', {})
        points = variant.get('points', [])
        bounds = evidence.get('texture_bounds')
        registered = (self._texture_hash is not None and evidence.get('matches_catalog_texture') is True
                      and self._texture_hash == evidence.get('minimap_sha256') and self._texture_bounds == bounds)
        self.canvas.set_points(points if registered else [])
        self.perspective.update()
        self.table.clearSelection()
        self.table.setRowCount(len(points))
        km = distance_km_per_unit(variant.get('build'))
        for row_index, point in enumerate(points):
            x, z, radius = (point.get(key) for key in ('x', 'z', 'radius'))
            scoring = point.get('scoring') or {}
            interval = scoring.get('interval_seconds')
            dimensions = '未核验'
            if _number(radius):
                dimensions = (f'{_display(radius * km)} / {_display(2 * radius * km)} km' if km else
                              f'{_display(radius)} / {_display(2 * radius)}')
            award = scoring.get('points_per_tick')
            transmitted = scoring.get('evidence_kind') == 'transmitted_hold_mission'
            fields = [
                str(point.get('name') or '未命名'), _grid_cell(bounds, x, z),
                f'{_display(x)}, {_display(z)}', dimensions, f'{award:+g} 分' if _number(award) else '未核验',
                f'{"" if transmitted else "约 "}{_display(interval)} 秒' if _number(interval) else '未核验',
            ]
            for column, value in enumerate(fields):
                cell = QTableWidgetItem(value)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if column >= 4 and scoring.get('evidence_kind') == 'observed_isolated_ownership':
                    cell.setToolTip(f"单点占领期间的队伍分数实测 · {scoring['battle_count']} 场")
                elif column >= 4 and transmitted:
                    cell.setToolTip('录像下发的据点计分规则')
                elif column == 3 and _number(radius) and km:
                    cell.setToolTip(f'{_display(radius)} / {_display(2 * radius)} 场景单位')
                else:
                    cell.setToolTip(value)
                self.table.setItem(row_index, column, cell)
        self.table.setVisible(bool(points))
        if points:
            self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height()
                                      + min(4, len(points)) * self.table.verticalHeader().defaultSectionSize()
                                      + 2 * self.table.frameWidth())
        if not variant:
            self.source.setText(self._layout_error or '此地图暂无已核验的据点布局。')
            self.source.setToolTip('')
            return
        note = evidence.get('note') or evidence.get('geometry_source') or '录像据点记录'
        suffix = '' if registered else ' · 当前底图尚未核验配准，仅列出点位'
        count = evidence.get('battle_count')
        sample = f' · {count} 场' if type(count) is int and count > 0 else ''
        if pack := evidence.get('map_pack_samples'):
            sample = f' · 地图包录像 {len(pack)} 份'
        self.source.setText(f'据点来源：{note.rstrip("。")}{sample} · 中心为场景坐标{suffix}')
        self.source.setToolTip(f"{variant.get('scenario', '')}\n{evidence.get('geometry_source', '')}"
                               f"\n{evidence.get('replay_sha256', '')}".strip())

    def _error(self, message):
        box = QMessageBox(QMessageBox.Icon.Warning, '战术绘制', str(message),
                          QMessageBox.StandardButton.Ok, self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def _place(self, tool, u, v, **size):
        if self.document is None or not self._can_edit() or self.canvas.preview_seconds is not None:
            return
        try:
            if tool == 'ship':
                identifier = self.document.add_ship(u, v, self.ship_class.currentData(),
                                                    self.ship_name.currentText(), self.canvas.team,
                                                    **self.canvas.placement_style('ship'))
            elif tool in ANNOTATION_KINDS:
                identifier = self._place_annotation(tool, u, v, **size)
                if identifier is None:
                    return
            else:
                return
        except ValueError as exc:
            self._error(exc)
            return
        self.canvas.select_object(identifier)

    def _place_annotation(self, tool, u, v, **size):
        document, generation = self.document, self.document.generation
        field = self.tool_rail.text_input
        value = field.text().strip()
        if tool == 'text' and not value:
            value, accepted = QInputDialog.getMultiLineText(self, '地图标注', '输入标注文字')
            if not accepted or not value.strip() or not self._valid_edit(document, generation):
                return None
        if tool == 'text':
            identifier = document.add_text(u, v, value)
        else:
            identifier = document.add_box(u, v, text=value, **size, **self.canvas.placement_style('box'))
        field.clear()
        self._choose_tool('select')
        return identifier

    def _edit_annotation_text(self, identifier):
        if not self._selection_available() or not self._can_edit():
            return
        document, generation = self.document, self.document.generation
        item = document.get(identifier)
        if not item or item['kind'] not in ANNOTATION_KINDS:
            return
        value, accepted = QInputDialog.getMultiLineText(
            self, '地图标注', f'标注文字（最多 {ANNOTATION_TEXT_LENGTH} 字）', item['text'])
        if not accepted or not self._valid_edit(document, generation):
            return
        try:
            if document.update(identifier, text=value):
                self._refresh_actions()
        except ValueError as exc:
            self._error(exc)

    def _add_path(self, points):
        if self.document is None or not self._can_edit() or self.canvas.preview_seconds is not None:
            return
        try:
            identifier = self.document.add_path(points, self.canvas.team, **self.canvas.placement_style('path'))
        except ValueError as exc:
            self._error(exc)
            return
        self.canvas.path_points.clear()
        self.canvas.select_object(identifier)

    def add_range(self, ship_id, radius_km):
        if self.document is None or not self.canvas.map_size_km or not self._can_edit():
            return None
        try:
            identifier = self.document.add_range(ship_id, radius_km)
        except ValueError as exc:
            self._error(exc)
            return None
        self.canvas.select_object(identifier)
        return identifier

    def _radius_dialog(self, item, *, insert=False):
        if not self.document or not self._can_edit():
            return
        document, generation = self.document, self.document.generation
        start = 10.0 if insert else item['radius_km']
        value, ok = QInputDialog.getDouble(self, '设置半径', '半径（公里）', start, .01, 1000, 2)
        if ok and self._valid_edit(document, generation):
            if insert:
                self.add_range(item['id'], value)
            else:
                self.document.update(item['id'], radius_km=value)
                self._refresh_actions()

    def _object_menu(self, identifier, position):
        item = self.document.get(identifier) if self.document else None
        if not item or self.canvas.preview_seconds is not None or not self._can_edit():
            return
        menu = QMenu(self)
        if len(self.canvas.selected_ids) > 1:
            menu.addAction('复制所选', self._copy_selection)
            menu.addAction('创建所选副本', self._duplicate_selection)
            menu.addAction('删除所选', self._delete_selected)
            menu.aboutToHide.connect(menu.deleteLater)
            menu.popup(position)
            return
        if item['kind'] == 'ship':
            menu.addAction('修改舰名…', lambda: self._rename_ship(item))
            menu.addAction('设置舰艏方向…', lambda: self._ship_heading_dialog(item))
            menu.addAction('设置航行动画…', lambda: self._edit_ship_animation(item))
            if self.document.get_ship_animation(identifier):
                menu.addAction('清除动画', lambda: self._clear_animation(item))
            add = menu.addAction('添加距离圈…', lambda: self._radius_dialog(item, insert=True))
            add.setEnabled(self.canvas.map_size_km is not None)
            for ring in self.document.items:
                if ring['kind'] == 'range' and ring['ship_id'] == identifier:
                    submenu = menu.addMenu(f"距离圈 · {ring['radius_km']:g} km")
                    submenu.addAction('修改半径…', lambda _checked=False, r=ring: self._radius_dialog(r))
                    submenu.addAction('删除此圈', lambda _checked=False, i=ring['id']: self._delete(i))
            menu.addSeparator()
        elif item['kind'] in ('range', 'smoke'):
            menu.addAction('修改半径…', lambda: self._radius_dialog(item))
            if item['kind'] == 'smoke':
                menu.addAction('设置烟幕时间…', lambda: self._edit_smoke_animation(item))
                if self.document.get_smoke_animation(identifier):
                    menu.addAction('清除动画', lambda: self._clear_animation(item))
        elif item['kind'] in ANNOTATION_KINDS:
            menu.addAction('修改标注文字…', lambda: self._edit_annotation_text(identifier))
        menu.addAction('删除图元', lambda: self._delete(identifier))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(position)

    def _ship_heading_dialog(self, item):
        document = self.document
        if document is None or not self._can_edit():
            return
        generation = document.generation
        heading, accepted = QInputDialog.getDouble(
            self, '舰艏方向', '顺时针角度（北 0°，东 90°）', item['heading'], 0., 360., 2)
        if accepted and self._valid_edit(document, generation):
            document.update(item['id'], heading=heading)
            self.canvas.update()
            self._refresh_actions()

    def _edit_ship_animation(self, item):
        if not self.document or not self._can_edit() or not self.document.get(item['id']):
            return
        paths = [obj for obj in self.document.items if obj['kind'] == 'path']
        if not paths:
            self._error('请先用“箭头”绘制航线，再为这艘舰船设置航行动画。')
            return
        dialog = ShipAnimationDialog(self.document, item, paths, self)
        if dialog.exec():
            self._refresh_actions()
        dialog.deleteLater()

    def _edit_smoke_animation(self, item):
        if not self.document or not self._can_edit() or not self.document.get(item['id']):
            return
        dialog = SmokeAnimationDialog(self.document, item, self)
        if dialog.exec():
            self._refresh_actions()
        dialog.deleteLater()

    def _clear_animation(self, item):
        if not self.document or not self._can_edit():
            return
        if item['kind'] == 'ship':
            self.document.clear_ship_animation(item['id'])
        else:
            self.document.clear_smoke_animation(item['id'])
        self._refresh_actions()

    def _rename_ship(self, item):
        if not self.document or not self._can_edit():
            return
        document, generation = self.document, self.document.generation
        name, accepted = QInputDialog.getText(self, '修改舰名', '舰船名称（可留空）', text=item['name'])
        if accepted and self._valid_edit(document, generation):
            try:
                self.document.update(item['id'], name=name)
            except ValueError as exc:
                self._error(exc)
            self._refresh_actions()

    def _delete(self, identifier):
        if self.document and self._can_edit() and self.canvas.preview_seconds is None:
            self.document.remove(identifier)
            self.canvas.select_objects(self.canvas.selected_ids)
            self._refresh_actions()

    def _delete_selected(self):
        if self._selection_available() and self._can_edit() and self.canvas.selected_ids:
            self.canvas.cancel_gesture()
            if self._selection_available() and self._can_edit() and self.document.remove_items(self.canvas.selected_ids):
                self.canvas.select_objects(())
                self.canvas.setFocus(Qt.FocusReason.OtherFocusReason)

    def _history(self, action):
        if (not self.document or not self._can_edit() or self.canvas.preview_seconds is not None
                or self.map_views.currentWidget() is self.perspective):
            return
        self.canvas.setFocus(Qt.FocusReason.OtherFocusReason)
        if self.canvas.path_points:
            if action == 'undo':
                self.canvas.path_points.pop()
                self._refresh_actions()
            return
        self.canvas.cancel_gesture()
        changed = self.document.undo() if action == 'undo' else self.document.redo()
        if changed:
            if self.variant_combo.currentData() != self.document.layout_id:
                self.variant_combo.setCurrentIndex(self.variant_combo.findData(self.document.layout_id))
            self.canvas.select_objects(self.canvas.selected_ids)
            self._refresh_actions()

    def confirm_discard(self):
        if self.room.mode == 'guest':
            # Window close must offer to save the offline board left behind a guest session.
            original = self._local_board.document if self._local_board is not None else self.document
            if original is None or not original.dirty:
                return True
            choices = QMessageBox.StandardButton
            answer = QMessageBox.question(self, '本地战术板尚未保存', '保存加入房间前的本地战术板吗？',
                                          choices.Save | choices.Discard | choices.Cancel, choices.Save)
            if answer == choices.Save:
                target = original.path or self._choose_target(
                    '保存本地战术板', original.map_id + '.wowsboard', '战术板 (*.wowsboard)', 'wowsboard')
                if target:
                    try:
                        original.save(target)
                        return True
                    except (ValueError, OSError) as exc:
                        self._error(exc)
                return False
            return answer == choices.Discard
        if self.document is None or not (self.document.dirty or len(self.canvas.path_points) >= 2):
            return True
        choices = QMessageBox.StandardButton
        answer = QMessageBox.question(self, '战术板尚未保存', '保存当前战术板的更改吗？',
                                      choices.Save | choices.Discard | choices.Cancel, choices.Save)
        if answer == choices.Save:
            return self.save_board()
        return answer == choices.Discard

    def new_board(self):
        if self.room.mode != 'idle' or not self.canvas.registered or not self.confirm_discard():
            return False
        self._set_document(self._blank_document())
        self.canvas.set_tool('select')
        return True

    def _choose_target(self, title, default, name_filter, suffix):
        dialog = QFileDialog(self, title)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter(name_filter)
        dialog.setDefaultSuffix(suffix)
        dialog.selectFile(str(default))
        selected = dialog.selectedFiles() if dialog.exec() else []
        dialog.deleteLater()
        if selected:
            path = Path(selected[0])
            return path if path.suffix else path.with_suffix('.' + suffix)
        return None

    def _choose_save(self):
        if self.document is None:
            return None
        default = self.document.path or (self.document.map_id + '.wowsboard')
        return self._choose_target('保存战术板', default, '战术板 (*.wowsboard)', 'wowsboard')

    def _save_as(self):
        if not self.save_button.isEnabled():
            return False
        document = self.document
        path = self._choose_save()
        if path and document is self.document:
            return self.save_board(path)
        return False

    def save_board(self, path=None):
        if self.document is None or (self.room.mode == 'guest' and self._local_board is None):
            return False
        document = self.document
        path = path or document.path or self._choose_save()
        if not path or document is not self.document or not self.canvas.finish_path():
            return False
        try:
            self.document.save(path)
        except (ValueError, OSError) as exc:
            self._error(exc)
            return False
        self._refresh_actions()
        return True

    def _open_dialog(self):
        if self.room.mode != 'idle':
            return
        value, _ = QFileDialog.getOpenFileName(self, '打开战术板', '', '战术板 (*.wowsboard);;所有文件 (*)')
        if value:
            self.open_board(value)

    def open_board(self, path):
        if self.room.mode != 'idle' or self.catalog is None or not self.confirm_discard():
            return False
        try:
            document = TacticalBoardDocument.load(path)
            layers = self._verified_layers(document)
        except (ValueError, OSError) as exc:
            self._error(exc)
            return False
        self._select_board_map(document.map_id)
        self._show_map(document.map_id, layers=layers, document=document)
        return True

    def _verified_layers(self, document):
        entry = (next((m for m in self.catalog.maps if m.map_id == document.map_id), None)
                 if self.catalog else None)
        if entry is None or not entry.has_art or document.client_version != self.catalog.client_version:
            raise ValueError('此战术板所需的地图或客户端版本不可用')
        if document.layout_id is not None and not any(row['id'] == document.layout_id
                                                     for row in self._layouts.get(document.map_id, ())):
            raise ValueError('此战术板所需的据点布局不可用')
        layers = self._read_layers(document.map_id)
        bounds = dict(zip(('min_x', 'max_x', 'min_z', 'max_z'), entry.bounds))
        if document.minimap_sha256 != layers[2] or document.world_bounds != bounds:
            raise ValueError('战术板记录的底图或坐标边界与当前资料不一致')
        if not distance_km_per_unit(document.client_version) and any(
                item['kind'] in ('range', 'smoke') for item in document.items):
            raise ValueError('此战术板的距离单位尚未核验')
        return layers

    def _export_dialog(self):
        self.timeline.pause()
        perspective = self.map_views.currentWidget() is self.perspective
        title = '导出立体预览' if perspective else '导出完整战术图'
        suffix = '-立体预览.png' if perspective else '.png'
        value = self._choose_target(title, str(self._active_map) + suffix, 'PNG 图片 (*.png)', 'png')
        if value:
            self.export_png(value)

    def export_png(self, path):
        if not self.canvas.finish_path():
            return False
        try:
            image = (self.perspective.export_image() if self.map_views.currentWidget() is self.perspective
                     else self.canvas.export_image())
            output = QSaveFile(str(path))
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())
            if not image.save(output, 'PNG'):
                output.cancelWriting()
                raise OSError('无法写入 PNG 图像')
            if not output.commit():
                raise OSError(output.errorString())
        except (ValueError, OSError) as exc:
            self._error(exc)
            return False
        return True

    def _select_capture_point(self):
        self.canvas.select_point(self.table.currentRow() if self.table.selectedItems() else -1)
        self.perspective.update()

    def _toggle_perspective(self, active):
        self._prefer_perspective = self._switch_perspective(active)

    def _switch_perspective(self, active):
        if active and not self.canvas.finish_path():
            active = False
        error = ''
        if active and self._perspective_map != self._active_map:
            try:
                terrain = load_board_terrain(self._active_map)
                if terrain is None:
                    raise ValueError('此场景缺少可预览的原图')
            except (OSError, ValueError) as exc:
                error = str(exc)
                active = False
            else:
                self._perspective_map = self._active_map
                self.perspective.set_terrain(terrain)
        with QSignalBlocker(self.perspective_button):
            self.perspective_button.setChecked(active)
        self.map_views.setCurrentWidget(self.perspective if active else self.canvas)
        self.perspective_button.setText('返回平面图' if active else '立体预览')
        self.export_button.setText('导出预览 PNG' if active else '导出 PNG')
        self.fit_button.setText('复位视角' if active else '适应窗口')
        self._tool_changed(self.canvas.tool)
        self._zoom_changed()
        self._refresh_actions()
        if error:
            self.tool_hint.setText(error)
        return active

    def _zoom_view(self, factor):
        self.map_views.currentWidget().zoom_by(factor)

    def _fit_view(self):
        if self.map_views.currentWidget() is self.perspective:
            self.perspective.reset_camera()
        else:
            self.canvas.fit()

    def _zoom_changed(self):
        perspective = self.map_views.currentWidget() is self.perspective
        zoom = self.perspective.zoom if perspective else self.canvas.zoom
        self.zoom_readout.setText(f'{zoom:.0%}')
        has_art = self.perspective.terrain is not None if perspective else self.canvas.land is not None
        self.zoom_out.setEnabled(has_art and zoom > (.65001 if perspective else 1.00001))
        self.zoom_in.setEnabled(has_art and zoom < (3. if perspective else self.canvas.max_zoom))
        self.fit_button.setEnabled(has_art and (perspective or zoom > 1.00001))
