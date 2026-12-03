"""F1 WoWS PR colours for numeric readouts."""

from math import ceil

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFontMetrics, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ..career_rating import number
from . import academy_palette as tone
from .motion import motion_enabled, subscribe_motion
from .presentation_fonts import load_presentation_fonts
from .statistics_visuals import MetricCard


# F1 WoWS personal_rating.pr_color, in ascending PR order.
PR_BANDS = (
    (300, '#7A6F66'),
    (750, '#A8804E'),
    (1100, '#C7A82E'),
    (1350, '#7CCC42'),
    (1550, '#4F9F38'),
    (1750, '#2B8FB0'),
    (2100, '#9759BC'),
    (2450, '#DA00A6'),
    (float('inf'), '#FFD700'),
)
_RATING_ACCENT_ROLE = Qt.ItemDataRole.UserRole.value + 1


def rating_accent(pr):
    if not number(pr):
        return None
    return QColor(next(color for upper, color in PR_BANDS if pr < upper))


def rating_ink(accent):
    if accent is None:
        return QColor(tone.MUTED)
    # Deepen the original hue for readable text on white and selected pale blue.
    return QColor(round(10 + accent.red() * .40),
                  round(17 + accent.green() * .40),
                  round(28 + accent.blue() * .40))


def rating_halo(accent):
    if accent is None:
        return QColor(Qt.GlobalColor.transparent)
    color = QColor(accent)
    color.setAlpha(96)
    return color


def set_rating_halo(label, accent):
    effect = label.graphicsEffect()
    if accent is None:
        if isinstance(effect, QGraphicsDropShadowEffect):
            effect.setEnabled(False)
        return
    if not isinstance(effect, QGraphicsDropShadowEffect):
        effect = QGraphicsDropShadowEffect(label)
        effect.setOffset(0, 0)
        effect.setBlurRadius(7)
        label.setGraphicsEffect(effect)
    effect.setColor(rating_halo(accent))
    effect.setEnabled(True)


def style_rating_item(item, pr):
    item.setData(_RATING_ACCENT_ROLE, rating_accent(pr))


class _RatingNumberDelegate(QStyledItemDelegate):
    """Paint tier ink over the native cell surface, including selection."""

    def paint(self, painter, option, index):
        accent = index.data(_RATING_ACCENT_ROLE)
        if not isinstance(accent, QColor) or not accent.isValid():
            super().paint(painter, option, index)
            return

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        font = opt.font
        font.setBold(True)
        opt.font = font
        opt.fontMetrics = QFontMetrics(font)
        style = opt.widget.style() if opt.widget else QApplication.style()
        text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, opt, opt.widget) + 1
        text_rect.adjust(margin, 0, -margin, 0)
        metrics = QFontMetricsF(font)
        shown = metrics.elidedText(opt.text, opt.textElideMode, max(0, text_rect.width()))

        # Qt's selected-row stylesheet overrides item foreground; keep its
        # surface and focus painting, then draw only the numeric glyphs.
        opt.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        if not shown:
            return
        measured = QSize(ceil(metrics.horizontalAdvance(shown)), ceil(metrics.height()))
        origin = QStyle.alignedRect(opt.direction, opt.displayAlignment, measured, text_rect)
        glyphs = QPainterPath()
        glyphs.addText(QPointF(origin.x(), origin.y() + metrics.ascent()), font, shown)
        painter.save()
        painter.setClipRect(option.rect, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        halo = rating_halo(accent)
        for width, opacity in ((5., .16), (3., .27), (1.5, .36)):
            color = QColor(halo)
            color.setAlpha(round(halo.alpha() * opacity))
            pen = QPen(color, width)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.strokePath(glyphs, pen)
        painter.fillPath(glyphs, rating_ink(accent))
        painter.restore()


def install_rating_delegate(view, *columns):
    delegate = _RatingNumberDelegate(view)
    for column in columns:
        view.setItemDelegateForColumn(column, delegate)


class RatingMetricCard(MetricCard):
    """Use the account's PR hue for both values and count up the combined power."""

    def __init__(self, label, *, power=False):
        super().__init__(label)
        self._is_power = power
        self._amount = None
        self._rating_accent = None
        self._font_family = load_presentation_fonts()['grade' if power else 'tech']
        self._style_amount()
        self._counter = QVariantAnimation(self)
        self._counter.setDuration(850)
        self._counter.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._counter.valueChanged.connect(self._show_amount)

    def _show_amount(self, amount):
        self.set_value(f'{amount:,}' if amount is not None else '—')

    def _style_amount(self):
        accent = self._rating_accent
        ink = rating_ink(accent).name()
        sizes = 'font-size:36px;font-style:italic;' if self._is_power else 'font-size:29px;'
        self.value.setStyleSheet(f'font-family:"{self._font_family}";font-weight:700;color:{ink};{sizes}')
        set_rating_halo(self.value, accent)

    def _settle_counter(self):
        self._counter.stop()
        self._show_amount(self._amount)

    def _motion_changed(self, enabled):
        if not enabled:
            self._settle_counter()

    def set_rating(self, amount, pr):
        amount = int(round(amount)) if number(amount) else None
        accent = rating_accent(pr) if amount is not None else None
        old_amount = self._amount
        self._amount = amount
        if accent != self._rating_accent:
            self._rating_accent = accent
            self._style_amount()
        if amount != old_amount and amount is not None and self._is_power and self.isVisible() and motion_enabled(self):
            start = self._counter.currentValue() if self._counter.state() == QAbstractAnimation.State.Running else old_amount
            self._counter.stop()
            self._counter.setStartValue(start or 0)
            self._counter.setEndValue(amount)
            self._counter.start()
        elif amount != old_amount:
            self._settle_counter()

    def showEvent(self, event):
        super().showEvent(event)
        subscribe_motion(self, self._motion_changed)

    def hideEvent(self, event):
        self._settle_counter()
        super().hideEvent(event)


def _power_card_silhouette(box):
    left, top, right, bottom = box.left(), box.top(), box.right(), box.bottom()
    facet = min(22., box.width() * .16, box.height() * .28)
    path = QPainterPath()
    path.addPolygon(QPolygonF([
        QPointF(left + facet * .6, top), QPointF(right - 12, top), QPointF(right, top + 12),
        QPointF(right, bottom - facet), QPointF(right - facet, bottom), QPointF(left + 5, bottom),
        QPointF(left, bottom - 5), QPointF(left, top + facet * .6),
    ]))
    path.closeSubpath()
    return path


def _paint_power_instrument(painter, box, clear_left, progress):
    right = box.right() - 12
    if right - clear_left < 47:
        return

    height = min(60., box.height() - 12)
    field = QRectF(clear_left, box.center().y() - height / 2, right - clear_left, height)
    painter.save()
    painter.setClipRect(field, Qt.ClipOperation.IntersectClip)
    center = QPointF(field.right() - min(30., field.width() * .45), field.center().y())
    radius = min(23., field.width() * .35, height * .40)
    bounds = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
    tint = QColor(74, 127, 177, 94 + round(70 * progress))
    painter.setPen(QPen(tint, .85))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(bounds, 24 * 16, 128 * 16)
    painter.drawArc(bounds, 195 * 16, 133 * 16)
    painter.setPen(QPen(QColor(117, 127, 192, 72 + round(45 * progress)), 1.))
    painter.drawEllipse(bounds.adjusted(5, 5, -5, -5))
    painter.drawLine(QPointF(center.x() - radius - 5, center.y()), QPointF(center.x() + radius + 5, center.y()))
    diamond = QPolygonF([center + QPointF(0, -10), center + QPointF(10, 0),
                         center + QPointF(0, 10), center + QPointF(-10, 0)])
    painter.setPen(QPen(QColor(59, 122, 177, 135 + round(80 * progress)), 1.1))
    painter.setBrush(QColor(203, 230, 249, 170))
    painter.drawPolygon(diamond)
    painter.setBrush(QColor(101, 155, 203, 155 + round(70 * progress)))
    painter.drawEllipse(center, 2.2, 2.2)
    rail_right = bounds.left() - 8
    if rail_right > field.left():
        painter.setPen(QPen(tint, .8))
        for offset, length in ((-7, .72), (0, 1.), (7, .54)):
            start = rail_right - (rail_right - field.left()) * length
            painter.drawLine(QPointF(start, center.y() + offset), QPointF(rail_right, center.y() + offset))
    if progress:
        x = field.left() + field.width() * progress
        sweep = QLinearGradient(x - 18, 0, x + 18, 0)
        sweep.setColorAt(0, QColor(231, 250, 255, 0))
        sweep.setColorAt(.5, QColor(255, 255, 255, round(160 * progress)))
        sweep.setColorAt(1, QColor(231, 250, 255, 0))
        painter.fillRect(field, sweep)
    painter.restore()


def paint_battle_power_card(painter, bounds, *, text_right, progress=0., material=True):
    """Paint the shared instrument with its artwork beyond the visible text."""
    if bounds.width() < 32 or bounds.height() < 28:
        return
    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(bounds).adjusted(2, 2 - progress * 1.2, -6, -6 - progress * 1.2)
        face = _power_card_silhouette(box)
        painter.fillPath(_power_card_silhouette(box.translated(3, 4)), QColor(42, 86, 138, 34))
        painter.fillPath(_power_card_silhouette(box.translated(1.6, 2.4)), QColor(160, 179, 217))
        fill = QLinearGradient(box.topLeft(), box.bottomRight())
        fill.setColorAt(0, QColor('#F8FCFF'))
        fill.setColorAt(.55, QColor('#E8F5FF'))
        fill.setColorAt(1, QColor('#E9E8FA'))
        painter.fillPath(face, fill)
        painter.setPen(QPen(QColor(94, 149, 196, 208 + round(35 * progress)), 1 + progress * .6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(face)
        painter.setClipPath(face, Qt.ClipOperation.IntersectClip)
        painter.fillRect(QRectF(box.left(), box.top(), 4, box.height()), QColor('#438BC7'))
        painter.fillRect(QRectF(box.left() + 17, box.top() + 2, 39, 2), QColor('#1973C5'))
        painter.fillRect(QRectF(box.left() + 59, box.top() + 2, 11, 2), QColor('#B899D6'))
        painter.setPen(QPen(QColor(130, 197, 225, 130 + round(70 * progress)), .9))
        painter.drawLine(QPointF(box.left() + 9, box.bottom() - 4),
                         QPointF(box.right() - 23, box.bottom() - 4))
        if material:
            clear_left = max(bounds.left() + bounds.width() * .56, text_right + 15)
            _paint_power_instrument(painter, box, clear_left, progress)
    finally:
        painter.restore()


class BattlePowerCard(RatingMetricCard):
    """Wide frosted instrument for the primary battle-power readout."""

    def __init__(self, label):
        super().__init__(label, power=True)
        self.setObjectName('battlePowerCard')
        self.setMinimumHeight(88)
        self.layout().setContentsMargins(20, 9, 24, 12)
        self.layout().setSpacing(2)
        self.label.setContentsMargins(0, 0, 0, 0)
        self.label.setStyleSheet('color:#234E79;font-weight:600;')

    def _text_right(self):
        margins = self.layout().contentsMargins()
        value_metrics = QFontMetricsF(self.value.font())
        shown = self.value.text()
        target = f'{self._amount:,}' if self._amount is not None else shown
        ink_width = max(value_metrics.horizontalAdvance(shown), value_metrics.horizontalAdvance(target),
                        QFontMetricsF(self.label.font()).horizontalAdvance(self.label.text()))
        return margins.left() + ink_width

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            paint_battle_power_card(painter, self.rect(), text_right=self._text_right(),
                                    progress=self.hover_progress, material=self._background_enabled)
        finally:
            painter.end()
