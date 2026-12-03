"""A paper-and-glass plotting surface shared by the analysis timelines."""
from functools import lru_cache

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPen

from . import academy_palette as tone
from .layered_panel import paint_layered_panel
from .ui_materials import ui_material

PRIMARY_SERIES = '#087DA9'
SECONDARY_SERIES = '#B33580'


@lru_cache(maxsize=1)
def _ledger_brush():
    image = ui_material('chart-linen')
    if not image.isNull():
        return QBrush(image.scaledToWidth(512, Qt.TransformationMode.SmoothTransformation))
    return None


def paint_ledger_stock(painter, area, enabled):
    """Tile in widget coordinates so scrolling and partial repaints keep the grain stationary."""
    painter.fillRect(area, QColor(tone.PAPER))
    stock = _ledger_brush() if enabled else None
    if stock is not None:
        painter.save()
        painter.setOpacity(.16)
        painter.fillRect(area, stock)
        painter.restore()


def paint_analysis_surface(painter, bounds):
    painter.fillRect(QRectF(bounds),QColor(tone.CANVAS))
    box=QRectF(bounds).adjusted(1,1,-3,-3)
    paint_layered_panel(painter,box,accent=tone.PINK,cut=14)
    painter.fillRect(QRectF(box.left()+16,box.top()+1,29,3),QColor(tone.BLUE))
    painter.fillRect(QRectF(box.left()+48,box.top()+1,8,3),QColor(tone.PINK))


def paint_readout_surface(painter, bounds):
    painter.save()
    painter.setBrush(QColor(tone.READOUT_SURFACE))
    painter.setPen(QPen(QColor(tone.READOUT_BORDER),1))
    painter.drawRoundedRect(bounds,tone.READOUT_RADIUS,tone.READOUT_RADIUS)
    painter.restore()
