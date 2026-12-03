"""A compact report attachment drawn from the selected trend evidence."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

from ..replay_battle_state import valid_clock
from . import academy_palette as tone
from .presentation_fonts import chinese_sans_families


_METRICS = (
    ('score_diff', '比分差 / 分', '#8B5A16', Qt.PenStyle.DotLine),
    ('hp_pct_diff', '剩余血量比例差 / 百分点', '#087DA9', Qt.PenStyle.SolidLine),
    ('hp_diff', '实际总血量差 / HP', '#B33580', Qt.PenStyle.DashLine),
)


def trend_evidence_chart(details, clock_domain):
    points = details.get('samples') or []
    labels = details.get('team_labels') or []
    if not points or len(labels) != 2 or not any(
            row.get(metric) is not None for row in points for metric, *_ in _METRICS):
        return None
    image = QImage(1020, 480, QImage.Format.Format_RGB32)
    image.fill(QColor(tone.CANVAS))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    families = chinese_sans_families()

    def face(size, bold=False):
        font = QFont()
        font.setFamilies(families)
        font.setPixelSize(size)
        font.setBold(bold)
        painter.setFont(font)

    def write(x, y, text, ink=tone.INK):
        painter.setPen(QColor(ink))
        painter.drawText(QPointF(x, y), text)

    start, end = points[0]['clock'], points[-1]['clock']
    width = 859
    left = 119
    span = end - start

    def x_for(clock):
        return left + width * (clock - start) / span if span else left + width / 2

    turns = sorted({turn['clock'] for turn in details.get('turns', ()) if valid_clock(turn['clock'])})
    try:
        face(25, True)
        write(26, 41, '战局走势')
        face(15)
        write(163, 40, f'{labels[0]}减{labels[1]} · 虚线为转折候选', tone.MUTED)
        for index, (metric, label, ink, style) in enumerate(_METRICS):
            area = QRectF(left, 83 + 111 * index, width, 76)
            bottom, middle = area.bottom(), area.center().y()
            painter.fillRect(area, QColor(tone.PAPER))
            painter.setPen(QPen(QColor(tone.LINE), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(area)
            painter.drawLine(QPointF(left, middle), QPointF(area.right(), middle))
            painter.setPen(QPen(QColor('#A598B8'), 1, Qt.PenStyle.DashLine))
            for clock in turns:
                if start <= clock <= end:
                    painter.drawLine(QPointF(x_for(clock), area.top()), QPointF(x_for(clock), bottom))
            face(15, True)
            write(left, area.top() - 8, label, ink)
            values = [item[metric] for item in points if item.get(metric) is not None]
            if not values:
                painter.setPen(QColor(tone.MUTED))
                painter.drawText(area, Qt.AlignmentFlag.AlignCenter, '该项无双方可比较读数')
                continue
            extent = max(1, math.ceil(max(map(abs, values))))
            face(13)
            for offset, label in ((4, f'+{extent:,}'), (area.height() / 2 + 5, '0'),
                                  (area.height(), f'−{extent:,}')):
                painter.setPen(QColor(tone.MUTED))
                painter.drawText(QRectF(24, area.top() + offset - 15, 84, 18),
                                 Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)
            anchor = None
            painter.setPen(QPen(QColor(ink), 2.2, style))
            painter.setBrush(QColor(ink))
            for item in points:
                value = item.get(metric)
                if value is None:
                    anchor = None
                    continue
                point = QPointF(x_for(item['clock']), middle - value / extent * (area.height() / 2 - 3))
                if anchor is not None and metric not in item.get('gap_metrics', ()):
                    painter.drawLine(anchor, point)
                painter.drawEllipse(point, 2.1, 2.1)
                anchor = point
        face(13)
        ticks = [start + span * i / 4 for i in range(5)] if span >= 4 else [start]
        for clock in ticks:
            minutes, seconds = divmod(int(clock), 60)
            painter.setPen(QColor(tone.MUTED))
            painter.drawText(QRectF(x_for(clock) - 29, 389, 58, 25), Qt.AlignmentFlag.AlignCenter,
                             f'{minutes:02}:{seconds:02}')
        face(14)
        axis = '比赛时间' if clock_domain == 'battle_elapsed_seconds' else '录像时间'
        write(26, 448, f'{axis} · 采样读数连接用于定位，缺资料处断线。', tone.MUTED)
    finally:
        painter.end()
    return image
