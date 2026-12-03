"""Interactive timelines for reviewing the observed course of a replay."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from math import ceil, floor, isfinite, log10

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..battle_review import clock_text
from . import academy_palette as tone
from .analysis_surface import PRIMARY_SERIES, SECONDARY_SERIES, paint_analysis_surface, paint_readout_surface
from .fleet_shell import navigation_icon
from .motion import motion_enabled, subscribe_motion


@dataclass(frozen=True)
class _Line:
    key: str
    label: str
    color: str
    style: Qt.PenStyle


_DAMAGE_LINES = (
    _Line('dealt', '输出', PRIMARY_SERIES, Qt.PenStyle.SolidLine),
    _Line('received', '承伤', SECONDARY_SERIES, Qt.PenStyle.DashLine),
)
_TEAM_HP = _Line('hp_gap', '血量差', PRIMARY_SERIES, Qt.PenStyle.SolidLine)
_TEAM_SCORE = _Line('score_diff', '比分差', '#8B5A16', Qt.PenStyle.DotLine)
_TEAM_LINES = (_TEAM_HP, _TEAM_SCORE)
_READABLE = "font-family:'Microsoft YaHei UI'; font-size:13px;"
_PLOT_DESCRIPTION = '悬停读数，单击回看小地图。方向键检查时间，回车定位。'


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _readout(value, *, signed=False, percent=False):
    if not _number(value):
        return '—'
    if percent:
        return f'{value:+.1f} 个百分点' if signed else f'{value:.1f}%'
    return f'{value:+,.0f}' if signed and value else f'{value:,.0f}'


def _axis_value(value):
    if abs(value) >= 10000:
        return f'{value / 1000:.0f}k'
    return f'{value:.0f}'


def _merge_team_health(row, opening_hp):
    for total_key, gap_key, source in (('hp', 'hp_diff', '实测'),
                                       ('estimated_hp', 'estimated_hp_diff', '估算')):
        totals = row.get(total_key) or (None, None)
        gap = row.get(gap_key)
        if not _number(gap) or not all(_number(value) for value in totals):
            continue
        maxima = row.get('max_hp') or opening_hp
        observed_ratios = (row.get('hp_pct') if total_key == 'hp' else None) or (None, None)
        ratios = []
        for hp, maximum, ratio in zip(totals, maxima, observed_ratios):
            if _number(ratio):
                ratios.append(ratio)
            else:
                ratios.append(100 * hp / maximum if _number(maximum) and maximum > 0 else None)
        ratio_gap = ratios[0] - ratios[1] if all(_number(value) for value in ratios) else None
        return dict(row, hp_gap=gap, hp_totals=totals, hp_ratios=ratios, hp_ratio_gap=ratio_gap, hp_basis=source)
    return row


def _ceiling(value):
    """Round the outer tick up without placing the line on the frame."""
    scale = 10 ** floor(log10(max(1, value)))
    return ceil(value / scale * 2) * scale / 2 or 1


def _caption(text='', *, bold=False, color=tone.INK):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setStyleSheet(_READABLE + f' color:{color};' + (' font-weight:600;' if bold else ''))
    return widget


def _popup_position(view, anchor, width, height):
    left = anchor.x()+12 if anchor.x()+12+width <= view.right() else anchor.x()-12-width
    top = anchor.y()+12 if anchor.y()+12+height <= view.bottom() else anchor.y()-12-height
    return QRectF(max(view.left(),min(left,view.right()-width)),
                  max(view.top(),min(top,view.bottom()-height)),width,height)


class _TimelinePlot(QWidget):
    inspected = Signal(object)
    seek = Signal(float)

    def __init__(self, lines, *, signed=False, parent=None):
        super().__init__(parent)
        self.lines = lines
        self.signed = signed
        self.rows = []
        self.clocks = []
        self.turns = []
        self.duration = 0
        self.scales = {}
        self.visible = {line.key: True for line in lines}
        self._trace_rect = None
        self._paths = {}
        self._hover_clock = self._pinned_clock = self._shown_clock = None
        self._pointer = None
        self._readout = None
        self._opacity = 0.
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(150)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._opacity_changed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(260 if signed else 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleDescription(_PLOT_DESCRIPTION)

    def showEvent(self, event):
        subscribe_motion(self, self._motion_changed)
        super().showEvent(event)

    def hideEvent(self, event):
        self._hover_clock = None
        self._pointer = None
        self._inspect(self._pinned_clock)
        self._motion_changed(False)
        super().hideEvent(event)

    def _motion_changed(self, enabled):
        if not enabled:
            self._animation.stop()
            self._opacity_changed(float(self._hover_clock is not None or self._pinned_clock is not None))

    def _opacity_changed(self, value):
        self._opacity = float(value)
        self.update()

    def set_rows(self, rows, duration, turns=()):
        self.duration = duration if _number(duration) and duration > 0 else 0
        self.rows = sorted((row for row in rows if _number(row.get('clock'))
                            and 0 <= row['clock'] <= self.duration), key=lambda row: row['clock'])
        self.clocks = [row['clock'] for row in self.rows]
        self.turns = [turn for turn in turns if _number(turn.get('clock')) and 0 <= turn['clock'] <= self.duration]
        self._animation.stop()
        self._opacity = 0.
        self._hover_clock = self._pinned_clock = self._shown_clock = None
        self._pointer = None
        self._readout = None
        self._trace_rect = None
        self._paths.clear()
        self.scales.clear()
        axis_scales = {}
        for line in self.lines:
            maximum = max((abs(row[line.key]) for row in self.rows if _number(row.get(line.key))), default=None)
            if maximum is not None:
                scale = _ceiling(maximum)
                self.scales[line.key] = scale
                axis = self._axis_key(line)
                axis_scales[axis] = max(axis_scales.get(axis, 0), scale)
        for line in self.lines:
            if line.key in self.scales:
                self.scales[line.key] = axis_scales[self._axis_key(line)]
        self.inspected.emit(None)
        self.setAccessibleDescription(_PLOT_DESCRIPTION)
        self.update()

    def show_series(self, key, visible):
        self.visible[key] = visible
        clock = self._hover_clock if self._hover_clock is not None else self._pinned_clock
        if clock is not None:
            self.inspected.emit((clock,self._row(clock)))
        self.update()

    def set_readout(self, title, rows, footnote=None):
        self._readout = title, rows, footnote
        data = [' '.join(filter(None,cells)) for cells,_ in rows]
        self.setAccessibleDescription('。'.join([title,*data,*([footnote] if footnote else [])]))

    def _axis_key(self, line):
        return line.key if self.signed else 'damage'

    def _axes(self, font):
        by_axis = {}
        for line in self.lines:
            if line.key in self.scales:
                by_axis.setdefault(self._axis_key(line), []).append(line)
        metrics = QFontMetricsF(font)
        axes = []
        for lines in by_axis.values():
            line = lines[0]
            scale = self.scales[line.key]
            width = max(metrics.horizontalAdvance(_axis_value(scale)),
                        metrics.horizontalAdvance(_axis_value(-scale)) if self.signed else 0)
            axes.append((lines,width+10))
        return axes

    def _font(self):
        font = QFont(self.font())
        font.setFamilies(['Microsoft YaHei UI','Segoe UI'])
        font.setPixelSize(12)
        font.setBold(False)
        return font

    def plot(self):
        axes = self._axes(self._font())
        left = 16 + max(24., axes[0][1] if axes else 0.)
        right = 42 + sum(width for _, width in axes[1:])
        top = 31 if self.turns else 21
        return QRectF(left, top, max(1., self.width()-left-right), max(1., self.height()-top-36))

    def _x(self, rect, clock):
        return rect.left() + rect.width()*clock/self.duration

    def _y(self, rect, key, value):
        scale = self.scales[key]
        return rect.center().y()-rect.height()*value/(2*scale) if self.signed else rect.bottom()-rect.height()*value/scale

    def _row(self, clock):
        index = bisect_right(self.clocks, clock)-1
        return self.rows[index] if index >= 0 else None

    def _inspect(self, clock):
        if clock is not None:
            self._shown_clock = clock
        else:
            self.setAccessibleDescription(_PLOT_DESCRIPTION)
        self.inspected.emit(None if clock is None else (clock, self._row(clock)))
        destination = float(clock is not None)
        if self._animation.endValue() == destination and self._animation.state() == QVariantAnimation.State.Running:
            self.update()
            return
        self._animation.stop()
        if motion_enabled(self) and self.isVisible() and abs(destination-self._opacity) > .01:
            self._animation.setStartValue(self._opacity)
            self._animation.setEndValue(destination)
            self._animation.start()
        else:
            self._opacity_changed(destination)

    def _clock_at(self, position):
        if not self.rows or not self.duration:
            return None
        rect = self.plot()
        # A compact marker rail above the graph allows a turning point to be selected precisely.
        if self.turns and rect.left() <= position.x() <= rect.right() and rect.top()-18 <= position.y() < rect.top():
            turn = min(self.turns, key=lambda item: abs(self._x(rect,item['clock'])-position.x()))
            return turn['clock'] if abs(self._x(rect,turn['clock'])-position.x()) <= 8 else None
        if rect.contains(position):
            return (position.x()-rect.left())/rect.width()*self.duration
        return None

    def mouseMoveEvent(self, event):
        clock = self._clock_at(event.position())
        self._pointer = event.position() if clock is not None else None
        if clock != self._hover_clock:
            self._hover_clock = clock
            cursor = Qt.CursorShape.CrossCursor if clock is not None else Qt.CursorShape.ArrowCursor
            self.setCursor(cursor)
            self._inspect(clock if clock is not None else self._pinned_clock)
        elif clock is not None:
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_clock = None
        self._pointer = None
        self._inspect(self._pinned_clock)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        clock = self._clock_at(event.position())
        if clock is not None and event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._pinned_clock = clock
            self._inspect(clock)
            self.seek.emit(clock)
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        selected = self._hover_clock if self._hover_clock is not None else self._pinned_clock
        if self.rows and key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
            clock = selected if selected is not None else self.clocks[0]
            if key == Qt.Key.Key_Home:
                index = 0
            elif key == Qt.Key.Key_End:
                index = len(self.clocks)-1
            elif key == Qt.Key.Key_Left:
                index = max(0,bisect_left(self.clocks,clock)-1)
            else:
                index = min(len(self.clocks)-1,bisect_right(self.clocks,clock))
            self._hover_clock = None
            self._pointer = None
            self._pinned_clock = self.clocks[index]
            self._inspect(self._pinned_clock)
        elif key in (Qt.Key.Key_Enter, Qt.Key.Key_Return) and selected is not None:
            self.seek.emit(selected)
        elif key == Qt.Key.Key_Escape and (self._pinned_clock is not None or self._hover_clock is not None):
            self._hover_clock = self._pinned_clock = None
            self._inspect(None)
        else:
            super().keyPressEvent(event)

    def _grid(self, painter, rect, axes):
        painter.fillRect(rect,QColor(240,248,254,125))
        for fraction in (0,.25,.5,.75,1):
            y = rect.bottom()-rect.height()*fraction
            zero = self.signed and fraction == .5
            painter.setPen(QPen(QColor('#829DB7' if zero else tone.LINE),1))
            painter.drawLine(QPointF(rect.left(),y),QPointF(rect.right(),y))
            if self.signed and fraction not in (0,.5,1):
                continue
            right = rect.right()+5
            for index, (lines, width) in enumerate(axes):
                line = lines[0]
                value = self.scales[line.key]*(2*fraction-1 if self.signed else fraction)
                left = rect.left()-5-width if not index else right
                visible = [series for series in lines if self.visible[series.key]]
                if visible:
                    color = visible[0].color if self.signed and len(visible) == 1 else tone.MUTED
                    painter.setPen(QColor(color))
                    align = Qt.AlignmentFlag.AlignLeft if index else Qt.AlignmentFlag.AlignRight
                    painter.drawText(QRectF(left,y-8,width,16),align|Qt.AlignmentFlag.AlignVCenter,_axis_value(value))
                if index:
                    right += width+2
        painter.setPen(QPen(QColor(tone.LINE),1))
        painter.drawRect(rect)

    def _time_axis(self, painter, rect):
        count = min(6, max(2,int(rect.width()/76)))
        for index in range(count+1):
            fraction = index/count
            x = rect.left()+rect.width()*fraction
            painter.setPen(QColor(tone.LINE))
            painter.drawLine(QPointF(x,rect.bottom()),QPointF(x,rect.bottom()+4))
            painter.setPen(QColor(tone.MUTED))
            painter.drawText(QRectF(x-34,rect.bottom()+8,68,18),Qt.AlignmentFlag.AlignCenter,
                             clock_text(self.duration*fraction))

    def _turn_markers(self, painter, rect):
        if not self.turns:
            return
        y = rect.top()-11
        painter.setPen(QPen(QColor('#9FBAD0'),1))
        painter.drawLine(QPointF(rect.left(),y),QPointF(rect.right(),y))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#345F81'))
        for turn in self.turns:
            x = self._x(rect,turn['clock'])
            painter.drawPolygon(QPolygonF([QPointF(x,y-4),QPointF(x+4,y),QPointF(x,y+4),QPointF(x-4,y)]))
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _trace_paths(self, rect):
        if self._trace_rect == rect:
            return self._paths
        self._trace_rect = QRectF(rect)
        self._paths = {}
        for line in self.lines:
            if line.key not in self.scales:
                continue
            path = QPainterPath()
            starts = QPolygonF()
            previous = None
            for row in self.rows:
                value = row.get(line.key)
                if not _number(value):
                    if previous is not None:
                        path.lineTo(previous)
                        previous = None
                    continue
                point = QPointF(self._x(rect,row['clock']),self._y(rect,line.key,value))
                if previous is None:
                    path.moveTo(point)
                    starts.append(point)
                elif point.y() != previous.y():
                    path.lineTo(point.x(),previous.y())
                    path.lineTo(point)
                previous = point
            if previous is not None:
                path.lineTo(previous)
            self._paths[line.key] = path,starts
        return self._paths

    def _traces(self, painter, rect):
        paths = self._trace_paths(rect)
        painter.save()
        painter.setClipRect(rect.adjusted(-1,-1,1,1))
        for line in self.lines:
            if not self.visible[line.key] or line.key not in paths:
                continue
            path, starts = paths[line.key]
            painter.setPen(QPen(QColor(line.color),2.2,line.style,Qt.PenCapStyle.RoundCap))
            painter.drawPoints(starts)
            painter.drawPath(path)
        painter.restore()

    def _cursor(self, painter, rect):
        if self._shown_clock is None or self._opacity <= 0:
            return
        x = self._x(rect,self._shown_clock)
        painter.save()
        painter.setOpacity(self._opacity)
        painter.setPen(QPen(QColor('#376B9C'),1,Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(x,rect.top()),QPointF(x,rect.bottom()))
        row = self._row(self._shown_clock) or {}
        for line in self.lines:
            value = row.get(line.key)
            if self.visible[line.key] and line.key in self.scales and _number(value):
                painter.setPen(QPen(QColor(tone.PAPER),1.5))
                painter.setBrush(QColor(line.color))
                painter.drawEllipse(QPointF(x,self._y(rect,line.key,value)),4.5,4.5)
        self._draw_readout(painter,self._pointer or QPointF(x,rect.top()),rect)
        painter.restore()

    def _draw_readout(self, painter, anchor, plot):
        if not self._readout:
            return
        view = QRectF(self.visibleRegion().boundingRect()).intersected(plot).adjusted(5,5,-5,-5)
        if view.isEmpty():
            return
        title, rows, footnote = self._readout
        padding, gap = 9, 12
        font = painter.font()
        font.setPixelSize(font.pixelSize()+1)
        metrics = QFontMetricsF(font)
        font.setBold(True)
        title_metrics = QFontMetricsF(font)
        line_height = ceil(metrics.height())+4
        line_limit = int((view.height()-2*padding)//line_height)
        if line_limit < 2:
            return
        if len(rows)+2 > line_limit:
            footnote = None
        rows = rows[:line_limit-1]
        column_count = max((len(cells) for cells,_ in rows),default=0)
        widths = [max(metrics.horizontalAdvance(cells[i]) for cells,_ in rows if i < len(cells))
                  for i in range(column_count)]
        gaps = gap*max(0,len(widths)-1)
        measured = max(sum(widths)+gaps,title_metrics.horizontalAdvance(title),
                       metrics.horizontalAdvance(footnote) if footnote else 0)
        width = min(view.width(),ceil(measured)+padding*2)
        if width <= 2*padding+gaps:
            return
        fit = min(1.,(width-2*padding-gaps)/max(1.,sum(widths)))
        height = line_height*(1+len(rows)+bool(footnote))+padding*2
        box = _popup_position(view,anchor,width,height)
        paint_readout_surface(painter,box)
        left = box.left()+padding
        y = box.top()+padding
        area = QRectF(left,y,width-padding*2,line_height)
        painter.setPen(QColor(tone.INK))
        painter.setFont(font)
        shown_title = title_metrics.elidedText(title,Qt.TextElideMode.ElideRight,area.width())
        painter.drawText(area,Qt.AlignmentFlag.AlignVCenter,shown_title)
        font.setBold(False)
        painter.setFont(font)
        for cells, color in rows:
            y += line_height
            x = left
            painter.setPen(QColor(color))
            for i, (text, nominal) in enumerate(zip(cells,widths)):
                room = nominal*fit
                cell = QRectF(x,y,room,line_height)
                align = Qt.AlignmentFlag.AlignRight if i else Qt.AlignmentFlag.AlignLeft
                painter.drawText(cell,align|Qt.AlignmentFlag.AlignVCenter,metrics.elidedText(text,Qt.TextElideMode.ElideRight,room))
                x += room+gap
        if footnote:
            area.moveTop(y+line_height)
            painter.setPen(QColor(tone.MUTED))
            painter.drawText(area,Qt.AlignmentFlag.AlignVCenter,metrics.elidedText(footnote,Qt.TextElideMode.ElideRight,area.width()))

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            paint_analysis_surface(painter,self.rect())
            rect = self.plot()
            font = self._font()
            painter.setFont(font)
            if not self.duration or not self.rows:
                painter.setPen(QColor(tone.MUTED))
                painter.drawText(rect,Qt.AlignmentFlag.AlignCenter,'暂无可绘制的时间记录')
                return
            self._grid(painter,rect,self._axes(font))
            self._time_axis(painter,rect)
            self._turn_markers(painter,rect)
            self._traces(painter,rect)
            if not any(self.visible[key] for key in self.scales):
                painter.setPen(QColor(tone.MUTED))
                message = '勾选曲线以显示' if self.scales else '暂无可配对的时间记录'
                painter.drawText(rect,Qt.AlignmentFlag.AlignCenter,message)
            self._cursor(painter,rect)
        finally:
            painter.end()


class _TimelinePane(QWidget):
    seek = Signal(float)

    def __init__(self, title, lines, *, signed=False, parent=None):
        super().__init__(parent)
        self.setAccessibleName(title)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(0,0,0,0)
        self.layout_box.setSpacing(7)
        title_label = _caption(title, bold=True)
        title_label.setStyleSheet(f"font-family:'Microsoft YaHei UI'; font-size:16px; font-weight:600; color:{tone.INK};")
        title_row = QHBoxLayout()
        if signed:
            icon = QLabel()
            graphic = navigation_icon(9,17).pixmap(17,17)
            with QPainter(graphic) as painter:
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                painter.fillRect(graphic.rect(),QColor(tone.BLUE))
            icon.setPixmap(graphic)
            title_row.addWidget(icon)
        title_row.addWidget(title_label,1)
        self.layout_box.addLayout(title_row)
        controls = QHBoxLayout()
        controls.setSpacing(12)
        self.plot_widget = _TimelinePlot(lines, signed=signed, parent=self)
        self.plot_widget.setAccessibleName(title+'时间轴')
        self.plot_widget.seek.connect(self.seek)
        self.toggles = {}
        for line in lines:
            checkbox = QCheckBox(line.label)
            checkbox.setChecked(True)
            checkbox.setAccessibleName('显示'+line.label)
            checkbox.setStyleSheet(f'QCheckBox {{ {_READABLE} color:{line.color}; }} QCheckBox:disabled {{ color:{tone.MUTED}; }}')
            checkbox.toggled.connect(lambda is_on, key=line.key: self.plot_widget.show_series(key,is_on))
            controls.addWidget(checkbox)
            self.toggles[line.key] = checkbox
        controls.addStretch(1)
        self.layout_box.addLayout(controls)
        self.layout_box.addWidget(self.plot_widget,1)

    def _load(self, rows, duration, turns=()):
        self.plot_widget.set_rows(rows,duration,turns)
        for key, checkbox in self.toggles.items():
            available = key in self.plot_widget.scales
            checkbox.setEnabled(available)
            hint = '显示或隐藏这条曲线'
            if not available:
                hint = '当前录像未同时记录双方的这一指标' if self.plot_widget.signed else '当前录像未观测到该舰的这一类伤害'
            checkbox.setToolTip(hint)
            checkbox.setAccessibleDescription(hint)

    def plot(self):
        """Plot rectangle relative to the whole component, useful for input probes."""
        return self.plot_widget.plot().translated(QPointF(self.plot_widget.pos()))


class DamageTimeline(_TimelinePane):
    """Cumulative observed damage for the selected captain."""

    def __init__(self, parent=None):
        super().__init__('累计观测伤害',_DAMAGE_LINES,parent=parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        self.plot_widget.setMaximumHeight(218)
        self._clock_caption = '录像时间'
        self.plot_widget.inspected.connect(self._update_readout)

    def set_events(self, events, entity, duration, clock_domain=None):
        changes = defaultdict(lambda: [0.,0.])
        available = [False,False]
        self._clock_caption = '比赛时间' if clock_domain == 'battle_elapsed_seconds' else '录像时间'
        if _number(duration) and duration > 0 and entity is not None:
            for row in events:
                clock, amount = row.get('clock'), row.get('amount')
                if not _number(clock) or not 0 <= clock <= duration or not _number(amount) or amount <= 0:
                    continue
                for index, key in enumerate(('actor','target')):
                    if row.get(key) == entity:
                        changes[clock][index] += amount
                        available[index] = True
        rows = []
        if changes:
            changes[0.]
            changes[duration]
            totals = [0.,0.]
            for clock, increments in sorted(changes.items()):
                for index, amount in enumerate(increments):
                    totals[index] += amount
                rows.append({'clock':clock,'dealt':totals[0] if available[0] else None,
                             'received':totals[1] if available[1] else None})
        self._load(rows,duration)

    def _update_readout(self, selection):
        if selection is None:
            return
        clock, row = selection
        readings = [((line.label,_readout((row or {}).get(line.key))),line.color) for line in _DAMAGE_LINES]
        self.plot_widget.set_readout(f'{self._clock_caption} {clock_text(clock)}',readings)


class TeamTrendWidget(_TimelinePane):
    """Team differences and a cursor-adjacent inspection panel."""

    def __init__(self, parent=None):
        super().__init__('战局走势',_TEAM_LINES,signed=True,parent=parent)
        self._clock_caption = '录像时间'
        self._teams = ('队伍 0','队伍 1')
        self.plot_widget.inspected.connect(self._update_readout)
        self.set_data(None)

    def set_data(self, trend):
        trend = trend or {}
        self._clock_caption = '比赛时间' if trend.get('clock_domain') == 'battle_elapsed_seconds' else '录像时间'
        self._teams = tuple(trend.get('team_labels') or ('队伍 0','队伍 1'))
        opening_hp = trend.get('opening_hp') or (None,None)
        rows = [_merge_team_health(row, opening_hp) for row in trend.get('samples') or ()]
        self._load(rows,trend.get('duration'),trend.get('turns') or ())

    def _update_readout(self, selection):
        if selection is None:
            return
        clock, row = selection
        row = row or {}
        readings = [(('',*self._teams,'差值'),tone.INK)]
        title = f'{self._clock_caption} {clock_text(clock)}'
        if self.plot_widget.visible[_TEAM_HP.key] and 'hp_basis' in row:
            if row['hp_basis'] == '实测':
                title += '（实测）'
            health = tuple(_readout(value) for value in row['hp_totals'])
            ratios = tuple(_readout(value,percent=True) for value in row['hp_ratios'])
            readings.append((('血量差',*health,_readout(row['hp_gap'],signed=True)),_TEAM_HP.color))
            readings.append((('血量比例',*ratios,_readout(row['hp_ratio_gap'],signed=True,percent=True)),_TEAM_HP.color))
        scores = tuple(_readout(value) for value in row.get('scores') or (None,None))
        readings.append((('团队比分',*scores,_readout(row.get('score_diff'),signed=True)),_TEAM_SCORE.color))
        turn = next((item for item in self.plot_widget.turns if abs(item['clock']-clock) < .6),None)
        self.plot_widget.set_readout(title,readings,(turn or {}).get('label'))
