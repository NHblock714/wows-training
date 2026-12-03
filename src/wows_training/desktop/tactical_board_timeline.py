"""Playback transport for a tactical board, with public times in seconds."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from math import ceil, isfinite

from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, QRectF, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QSlider, QToolButton

from . import academy_palette as colors


_STYLE = """
QFrame#tacticalBoardTimeline {
    background:#F3F9FF; border:1px solid #B4CDDE; border-radius:5px;
}
QToolButton {
    color:#234F6A; background:#E8F1F8; border:1px solid #B6CADA;
    border-radius:3px; padding:0 5px; text-align:center; font-weight:600;
}
QToolButton#tacticalTimelinePlay { background:#1C5277; border-color:#1C5277; color:white; }
QToolButton:hover { background:#D3E8F7; border-color:#70A8C8; }
QToolButton#tacticalTimelinePlay:hover { background:#22658E; }
QToolButton:focus, QToolButton#tacticalTimelinePlay:focus { border:2px solid #1683BF; }
QToolButton:disabled, QToolButton#tacticalTimelinePlay:disabled {
    background:#E8EEF2; color:#768B9B; border-color:#C9D6DE;
}
QLabel#tacticalTimelineClock {
    color:#21465E; font-family:Consolas,monospace; font-size:12px; background:transparent;
}
"""


def _clock(seconds):
    milliseconds = int(seconds * 1000)
    minutes, rest = divmod(milliseconds, 60000)
    return f'{minutes:02d}:{rest // 1000:02d}.{rest % 1000 // 100}'


def _transport_icon(action):
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.scale(3., 3.)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor('#234F6A' if action == 'stop' else colors.PAPER))
    if action == 'play':
        painter.drawPolygon(QPolygonF([QPointF(4, 2), QPointF(14, 8), QPointF(4, 14)]))
    elif action == 'pause':
        painter.drawRoundedRect(QRectF(3, 2, 4, 12), .6, .6)
        painter.drawRoundedRect(QRectF(9, 2, 4, 12), .6, .6)
    else:
        painter.drawRoundedRect(QRectF(3, 3, 10, 10), .8, .8)
    painter.end()
    return QIcon(pixmap)


class _TimeRail(QSlider):
    """A keyboard-operable slider whose cue diamonds share its time scale."""

    seek_requested = Signal(float)
    toggle_requested = Signal()
    _margin = 7

    def __init__(self, parent):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.position_s = self.duration_s = 0.
        self.markers = ()
        self._cue_path = None
        self.setRange(0, 0)
        self.setSingleStep(1000)
        self.setPageStep(10000)
        self.setMinimumWidth(54)
        self.setFixedHeight(30)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('推演时间轴（毫秒）')
        help_text = '拖动定位；方向键移动 1 秒，Shift 加方向键跳到相邻标记，空格播放或暂停。'
        self.setAccessibleDescription(help_text)
        self.setToolTip(help_text)
        self.valueChanged.connect(lambda value: self.seek_requested.emit(min(self.duration_s, value / 1000)))

    def _span(self):
        return max(1, self.width() - 2 * self._margin)

    def _x(self, seconds):
        return self._margin + (self._span() * seconds / self.duration_s if self.duration_s else 0)

    def set_cues(self, ticks, duration):
        self.duration_s = duration
        self.markers = tuple(sorted({key for key in ticks if 0 <= key <= duration}))
        self._cue_path = None
        self.update()

    def resizeEvent(self, event):
        self._cue_path = None
        super().resizeEvent(event)

    def _cue_diamonds(self, y):
        if self._cue_path is None:
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.WindingFill)
            for x in sorted({round(self._x(cue)) for cue in self.markers}):
                path.moveTo(x, y - 11)
                path.lineTo(x + 3, y - 8)
                path.lineTo(x, y - 5)
                path.lineTo(x - 3, y - 8)
                path.closeSubpath()
            self._cue_path = path
        return self._cue_path

    def _seek_at(self, point):
        seconds = max(0., min(1., (point.x() - self._margin) / self._span())) * self.duration_s
        if point.y() <= self.height() / 2 - 3 and self.markers:
            i = bisect_left(self.markers, seconds)
            near = min(self.markers[max(0, i - 1):i + 1], key=lambda key: abs(seconds - key))
            if abs(point.x() - self._x(near)) <= 5:
                seconds = near
        self.seek_requested.emit(seconds)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.setSliderDown(True)
            self._seek_at(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self._seek_at(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.isSliderDown() and event.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            if not event.isAutoRepeat():
                self.toggle_requested.emit()
            event.accept()
            return
        if event.modifiers() == Qt.KeyboardModifier.ShiftModifier:
            if event.key() == Qt.Key.Key_Left:
                i = bisect_left(self.markers, self.position_s)
                self.seek_requested.emit(self.markers[i - 1] if i else 0)
                return
            if event.key() == Qt.Key.Key_Right:
                i = bisect_right(self.markers, self.position_s)
                self.seek_requested.emit(self.markers[i] if i < len(self.markers) else self.duration_s)
                return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() / 2 + 1
        if self.hasFocus():
            painter.setPen(QPen(QColor('#478ABE'), 1, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 3, 3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#C2D2DF'))
        painter.drawRoundedRect(QRectF(self._margin, y - 2, self._span(), 4), 2, 2)
        for index in range(5):
            x = self._margin + index * self._span() / 4
            painter.fillRect(QRectF(x - .5, y + 4, 1, 3), QColor('#9DB2C1'))
        if not self.isEnabled():
            return
        painter.setBrush(QColor('#2572A1'))
        x = self._x(self.position_s)
        painter.drawRoundedRect(QRectF(self._margin, y - 2, x - self._margin, 4), 2, 2)
        painter.setBrush(QColor('#25857F'))
        painter.drawPath(self._cue_diamonds(y))
        painter.setPen(QPen(QColor('#155A83'), 1.5))
        painter.setBrush(QColor(colors.PAPER))
        painter.drawEllipse(QPointF(x, y), 5, 5)


class TacticalBoardTimeline(QFrame):
    """Seek and play an authored time span without retaining the board document."""

    position_changed = Signal(float)
    playing_changed = Signal(bool)
    stopped = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._origin_s = 0.
        self._elapsed = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setObjectName('tacticalBoardTimeline')
        self.setAccessibleName('战术推演播放控制')
        self.setStyleSheet(_STYLE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(7, 2, 8, 2)
        row.setSpacing(6)
        self.play_button = QToolButton(self)
        self.play_button.setObjectName('tacticalTimelinePlay')
        self.play_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.play_button.setFixedHeight(25)
        self.play_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.play_button.setIconSize(QSize(13, 13))
        self._play_icon = _transport_icon('play')
        self._pause_icon = _transport_icon('pause')
        self.play_button.clicked.connect(self._toggle)
        self.stop_button = QToolButton(self)
        self.stop_button.setIcon(_transport_icon('stop'))
        self.stop_button.setIconSize(QSize(14, 14))
        self.stop_button.setFixedSize(29, 25)
        self.stop_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.stop_button.setAccessibleName('停止推演并返回编辑')
        self.stop_button.setToolTip('停止推演并返回编辑')
        self.stop_button.clicked.connect(self.stop)
        self.slider = _TimeRail(self)
        self.slider.seek_requested.connect(self._scrub)
        self.slider.toggle_requested.connect(self._toggle)
        self.time_label = QLabel(self)
        self.time_label.setObjectName('tacticalTimelineClock')
        self.time_label.setAccessibleName('当前时间及总时长')
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.play_button)
        row.addWidget(self.stop_button)
        row.addWidget(self.slider, 1)
        row.addWidget(self.time_label)
        self._set_play_text()
        self.set_timeline(0)

    @property
    def position_s(self):
        return self.slider.position_s

    @property
    def duration_s(self):
        return self.slider.duration_s

    @property
    def is_playing(self):
        return self._timer.isActive()

    def set_timeline(self, duration_s, markers=()):
        if not isfinite(duration_s) or not 0 <= duration_s <= 2147483.647:
            raise ValueError('推演时长超出时间轴范围')
        self.slider.set_cues(markers, float(duration_s))
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, ceil(duration_s * 1000))
        for control in (self.play_button, self.stop_button, self.slider):
            control.setEnabled(duration_s > 0)
        self._set_position(min(self.position_s, duration_s))
        if self.is_playing and self.position_s >= duration_s:
            self._halt()

    def _set_position(self, seconds, *, explicit=False):
        changed = seconds != self.position_s
        self.slider.position_s = seconds
        with QSignalBlocker(self.slider):
            value = self.slider.maximum() if seconds == self.duration_s else int(seconds * 1000)
            self.slider.setValue(value)
        label = f'{_clock(seconds)} / {_clock(self.duration_s)}'
        if label != self.time_label.text():
            self.time_label.setText(label)
        if changed or explicit:
            self.position_changed.emit(self.position_s)

    def seek(self, seconds):
        if not isfinite(seconds):
            raise ValueError('时间必须是有限数值')
        target = max(0., min(seconds, self.duration_s))
        if self.is_playing:
            self._origin_s = target
            self._elapsed.start()
        self._set_position(target, explicit=True)
        if self.is_playing and target >= self.duration_s:
            self._halt()

    def _scrub(self, seconds):
        self._halt()
        self.seek(seconds)

    def _set_play_text(self):
        name = '暂停' if self.is_playing else '播放'
        self.play_button.setText(name)
        self.play_button.setIcon(self._pause_icon if self.is_playing else self._play_icon)
        self.play_button.setAccessibleName(name + '战术推演')
        self.play_button.setToolTip(name + '战术推演')

    def _toggle(self):
        if self.is_playing:
            self.pause()
        else:
            self.play()

    def play(self):
        if self.is_playing or not self.isEnabled() or not self.isVisible() or not self.duration_s:
            return
        if self.position_s >= self.duration_s:
            self._set_position(0)
        self._origin_s = self.position_s
        self._elapsed.start()
        self._timer.start()
        self._set_play_text()
        self.playing_changed.emit(True)

    def _tick(self):
        if self.is_playing:
            seconds = min(self.duration_s, self._origin_s + self._elapsed.elapsed() / 1000)
            self._set_position(seconds)
            if seconds >= self.duration_s:
                self._halt()

    def _halt(self):
        if self.is_playing:
            self._timer.stop()
            self._set_play_text()
            self.playing_changed.emit(False)

    def pause(self):
        self._tick()
        self._halt()

    def stop(self):
        self._halt()
        self._set_position(0)
        self.stopped.emit()

    def hideEvent(self, event):
        self.pause()
        super().hideEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self.pause()
        super().changeEvent(event)
