"""Paint application buttons as shaped material plates while Qt keeps their labels."""
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainterPath, QPalette, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QStyle, QStyleOption

from .ui_materials import ui_material


@dataclass(frozen=True)
class ButtonStock:
    texture: str
    face: tuple[str, str]
    active: tuple[str, str]
    edge: str
    metal: str
    ink: str
    lit_ink: str = '#F7FAF1'


_STOCKS = {
    'harbor': ButtonStock('brushed-nickel', ('#F0F3EE', '#BAD4D7'), ('#1D6773', '#103847'),
                          '#718E91', '#ADF0DD', '#183D47'),
    'archive': ButtonStock('folio-paper', ('#FAEED1', '#DCC49A'), ('#43574A', '#2A423A'),
                           '#938469', '#E7CA88', '#2D3C35'),
    'analysis': ButtonStock('brushed-nickel', ('#F0F8FA', '#B6D1DC'), ('#236381', '#153C53'),
                            '#779CAC', '#9EE5F4', '#1E4055'),
    'operations': ButtonStock('folio-paper', ('#F4EFD8', '#CACEAC'), ('#4B6149', '#263F3E'),
                              '#839780', '#CADEAD', '#243F37'),
    'tactical': ButtonStock('brushed-nickel', ('#EAF4F3', '#BED4D5'), ('#2C676B', '#173E49'),
                            '#6B999B', '#ACF0D9', '#20444F'),
    'dialog': ButtonStock('folio-paper', ('#FBF6E7', '#E3D6B7'), ('#3C605C', '#264441'),
                          '#9A9A7F', '#E6CF98', '#2C4140'),
}
_PRIMARY_NAMES = frozenset(('primary', 'homeImport', 'radarSave', 'queryUseAccount', 'replayPlayButton'))
_CONFIRM_ROLES = frozenset((QDialogButtonBox.ButtonRole.AcceptRole, QDialogButtonBox.ButtonRole.ApplyRole,
                            QDialogButtonBox.ButtonRole.YesRole))


def uses_material_button(button):
    widget = button
    while widget is not None:
        if widget.objectName() == 'sidebar':
            return False
        widget = widget.parentWidget()
    return True


def _stock(button):
    widget = button.parentWidget()
    while widget is not None:
        if isinstance(widget, QDialog):
            return _STOCKS['dialog']
        key = widget.property('buttonStock')
        if key in _STOCKS:
            return _STOCKS[key]
        widget = widget.parentWidget()
    return _STOCKS['harbor']


def _color_between(left, right, amount):
    l, r = QColor(left), QColor(right)
    return QColor.fromRgbF(l.redF() + (r.redF()-l.redF()) * amount,
                           l.greenF() + (r.greenF()-l.greenF()) * amount,
                           l.blueF() + (r.blueF()-l.blueF()) * amount)


def paint_material_button(painter, button, box, hover, pressure, selected, pointer, use_texture=True):
    """Paint the trimmed face and return the path plus the appropriate label ink."""
    name = button.objectName()
    stock = _stock(button)
    parent = button.parentWidget()
    primary = name in _PRIMARY_NAMES or (
        isinstance(parent, QDialogButtonBox) and parent.buttonRole(button) in _CONFIRM_ROLES
    )
    on = 1. if primary else max(0., min(1., selected))
    enabled = button.isEnabled()
    compact = box.width() < 51
    cut = max(1., min(10., box.height()*.23, box.width()*.22))
    # Unequal clipped corners read as a metal bezel even on a 28px icon key.
    face = QPainterPath()
    face.addPolygon(QPolygonF([
        box.topLeft() + QPointF(2, 0), box.topRight() - QPointF(cut, 0),
        box.topRight() + QPointF(0, cut), box.bottomRight() - QPointF(0, 2),
        box.bottomRight() - QPointF(2, 0), box.bottomLeft() + QPointF(cut*.63, 0),
        box.bottomLeft() - QPointF(0, cut*.63), box.topLeft() + QPointF(0, 2),
    ]))
    face.closeSubpath()
    if box.width() < 8 or box.height() < 8:
        return face, stock.ink
    top, bottom = (_color_between(a, b, on) for a, b in zip(stock.face, stock.active))
    if not enabled:
        top = _color_between(top.name(), '#A9BDBB', .54)
        bottom = _color_between(bottom.name(), '#9CB1AF', .54)
    surface = QLinearGradient(box.topLeft(), box.bottomLeft())
    surface.setColorAt(0, top)
    surface.setColorAt(.55, _color_between(top.name(), bottom.name(), .37))
    surface.setColorAt(1, bottom)
    painter.save()
    painter.translate(.85, 1.45 - .8*pressure)
    painter.fillPath(face, QColor(15, 35, 42, 65 if enabled else 33))
    painter.restore()
    painter.fillPath(face, surface)
    painter.save()
    painter.setClipPath(face)
    if use_texture:
        tile = ui_material('vintage-folio' if on >= .5 else stock.texture)
        if not tile.isNull():
            width, height = min(tile.width(), box.width()*2.8), min(tile.height(), box.height()*2.8)
            src = QRectF((tile.width()-width)*.62, (tile.height()-height)*.78, width, height)
            painter.setOpacity(.39 if enabled else .18)
            painter.drawImage(box, tile, src)
            painter.setOpacity(1.)
        if not compact:
            # The folded corner and ink rule sit inside the bevel, outside Qt's label.
            corner = box.topRight()
            crease = QPainterPath(corner - QPointF(cut+4, 0))
            crease.lineTo(corner)
            crease.lineTo(corner + QPointF(0, cut+4))
            crease.closeSubpath()
            painter.fillPath(crease, QColor(65, 49, 28, 64 if enabled else 26))
            painter.setPen(QPen(QColor(252, 231, 184, 145 if enabled else 62), .8))
            painter.drawLine(corner-QPointF(cut+4, 0), corner+QPointF(0, cut+4))
            painter.setPen(QPen(QColor(39, 51, 45, 75 if enabled else 36), .7))
            painter.drawLine(box.bottomLeft()+QPointF(cut, -2.5), box.bottomRight()-QPointF(5, 2.5))
    if hover and enabled:
        glow = QRadialGradient(pointer, max(19., box.width()*.68))
        glow.setColorAt(0, QColor(233, 255, 246, round(64*hover)))
        glow.setColorAt(1, QColor(233, 255, 246, 0))
        painter.fillPath(face, glow)
    if pressure > 0:
        painter.fillPath(face, QColor(4, 23, 31, round(67*min(1., pressure))))
    # The leading metal rail, rather than a full tint, denotes visual selection.
    if enabled and (on > .01 or name in ('homeImport', 'replayPlayButton')):
        rail = QColor(stock.metal)
        rail.setAlpha(round(102 + 95*on))
        painter.fillRect(QRectF(box.left()+2, box.top()+4, 2., max(1., box.height()-8.)), rail)
    shine = QColor('#FAFFEC' if on >= .5 else '#FFFFFF')
    shine.setAlpha(round((112 if enabled else 54) + hover*45))
    painter.setPen(QPen(shine, .8))
    painter.drawLine(box.topLeft()+QPointF(4, 1), box.topRight()-QPointF(cut+3, -1))
    if not compact and enabled:
        bolt = QColor(stock.metal if on >= .5 else stock.edge)
        bolt.setAlpha(165)
        painter.setPen(QPen(bolt, .9))
        tip = box.bottomRight()-QPointF(6, 3)
        painter.drawLine(tip-QPointF(7, 0), tip)
        painter.drawLine(tip, tip+QPointF(2, -2))
    painter.restore()
    rim = QColor(stock.metal if hover > .45 and on >= .5 else stock.edge)
    rim.setAlpha(232 if enabled else 133)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(rim, 1.))
    painter.drawPath(face)
    return face, (stock.lit_ink if on >= .5 else stock.ink) if enabled else (
        '#A8C1C3' if on >= .5 else '#516A71'
    )


def paint_button_label(painter, button, option, style, ink, tool):
    """Qt handles mnemonic, icon and label spacing; control menus retain their arrow."""
    color = QColor(ink)
    option.palette.setColor(QPalette.ColorRole.ButtonText, color)
    option.palette.setColor(QPalette.ColorRole.WindowText, color)
    option.palette.setColor(QPalette.ColorRole.Text, color)
    if tool:
        geometry = button.style()
        original = option.rect
        option.rect = geometry.subControlRect(QStyle.ComplexControl.CC_ToolButton, option,
                                              QStyle.SubControl.SC_ToolButton, button)
        has_menu = bool(button.menu())
        split = option.subControls & QStyle.SubControl.SC_ToolButtonMenu
        if has_menu and not split:
            indicator = geometry.pixelMetric(QStyle.PixelMetric.PM_MenuButtonIndicator, option, button)
            if option.direction == Qt.LayoutDirection.RightToLeft:
                option.rect.adjust(indicator, 0, 0, 0)
            else:
                option.rect.adjust(0, 0, -indicator, 0)
        style.drawControl(QStyle.ControlElement.CE_ToolButtonLabel, option, painter, button)
        option.rect = original
        if has_menu:
            if split:
                area = QRectF(geometry.subControlRect(QStyle.ComplexControl.CC_ToolButton, option,
                                                      QStyle.SubControl.SC_ToolButtonMenu, button))
            else:
                area = QRectF(original)
                if option.direction == Qt.LayoutDirection.RightToLeft:
                    area.setWidth(indicator)
                else:
                    area.setLeft(area.right()-indicator)
            arrow = QStyleOption()
            arrow.state, arrow.palette = option.state, option.palette
            center = area.center()
            arrow.rect = QRectF(center.x()-3, center.y()-3, 6, 6).toAlignedRect()
            style.drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorArrowDown, arrow, painter, button)
    else:
        style.drawControl(QStyle.ControlElement.CE_PushButtonLabel, option, painter, button)
