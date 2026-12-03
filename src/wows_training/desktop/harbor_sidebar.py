"""Coastal artwork with uniform contrast behind the desktop navigation."""
from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPen, QTransform
from PySide6.QtWidgets import QFrame

from .naval_assets import default_naval_assets
from .ui_materials import ui_material


class HarborSidebar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('sidebar')
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setProperty('backgroundEffect', True)
        self._background_enabled = True
        cloth = ui_material('ink-cloth')
        nickel = ui_material('brushed-nickel')
        self._cloth = QBrush(cloth) if not cloth.isNull() else QBrush()
        self._cloth.setTransform(QTransform.fromScale(.56, .56))
        self._nickel = QBrush(nickel) if not nickel.isNull() else QBrush()
        self._nickel.setTransform(QTransform.fromScale(.4, .4))
        try:
            self._art = default_naval_assets().background('harbor-sidebar')
        except (OSError, ValueError):
            self._art = None

    def set_background_enabled(self, enabled):
        enabled = bool(enabled)
        if self._background_enabled != enabled:
            self._background_enabled = enabled
            self.update()

    def _source_rect(self, target):
        image = self._art
        scale = max(target.width()/image.width(), target.height()/image.height())
        width, height = target.width()/scale, target.height()/scale
        # Favor the left crop so the right window jamb stays out of the menu.
        left = .20 * (image.width()-width)
        return QRectF(left, (image.height()-height)*.45, width, height)

    def paintEvent(self, _event):
        area = QRectF(self.rect())
        if area.isEmpty():
            return
        painter = QPainter(self)
        try:
            painter.fillRect(area, QColor('#223244'))
            if self._background_enabled:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.save()
                if self._art is not None:
                    painter.setOpacity(.62)
                    painter.drawImage(area, self._art, self._source_rect(area))
                painter.setOpacity(.24)
                painter.fillRect(area, self._cloth)
                painter.restore()
                self._paint_frame(painter, area)
        finally:
            painter.end()

    def _paint_frame(self, painter, area):
        height = area.height()
        right = area.right()
        shade = QLinearGradient(0, 0, right*.5, height)
        for stop, color in ((0, '#66243042'), (.30, '#172c3b52'), (.62, '#35202c41'), (1, '#a319293b')):
            shade.setColorAt(stop, QColor(color))
        painter.fillRect(area, shade)
        # Bound edge of the navigation cover with a single stitched seam.
        painter.fillRect(QRectF(right-7, 0, 7, height), QColor('#202e3c'))
        painter.save()
        painter.setOpacity(.54)
        painter.fillRect(QRectF(right-4, 0, 3, height), self._nickel)
        painter.restore()
        stitch = QPen(QColor(226, 213, 180, 88), 1)
        stitch.setDashPattern([3., 5.])
        painter.setPen(stitch)
        painter.drawLine(QLineF(right-8.5, 3, right-8.5, height-3))
        seam = QLinearGradient(0, 0, 0, height)
        seam.setColorAt(0, QColor('#ebd2a2'))
        seam.setColorAt(.24, QColor('#7c786c'))
        seam.setColorAt(.60, QColor('#adaea1'))
        seam.setColorAt(1, QColor('#d0ab6e'))
        painter.fillRect(QRectF(right-5, 0, 1, height), seam)
