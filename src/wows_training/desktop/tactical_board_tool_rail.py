"""Drawing tools and selection actions beside the tactical map."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from .layered_panel import LayeredPanel


_GLYPHS = {
    'select': '<path d="M5 3.5 19 12l-7 1.2-3.6 6.4z"/>',
    'marquee': '<rect x="3.5" y="4.5" width="17" height="15" rx="1" stroke-dasharray="3 3"/>',
    'ship': '<path d="m12 2.5 5.6 6.7-.8 10.2-4.8 2-4.8-2-.8-10.2z M12 7v4 M10 14h4"/>',
    'path': '<path d="m5 17 5-8 4.5 5 5-9 M15 5h5v5"/><circle cx="4.5" cy="18" r="2"/>',
    'freehand': '<path d="M3.5 16.5c.3-3.6 2.6-5.3 4.6-5.3 2.8 0 2.6 5.2 5.7 5.2 '
                '2.5 0 4.1-2.3 4.4-4.8 M15.9 8.7l3.8-5.1 2 1.5-3.8 5.1-2.5.9z"/>',
    'smoke': '<path d="M6.2 16.5a3.7 3.7 0 0 1-.2-7.4 5.7 5.7 0 0 1 10.9-1.2 '
             '4.4 4.4 0 0 1 .3 8.6z M6.5 20h7 M16 20h1.5"/>',
    'text': '<path d="M5 6h14 M12 6v13 M9 19h6 M5 6v3 M19 6v3"/>',
    'box': '<rect x="4" y="5" width="16" height="14" rx="1"/>',
    'ping': '<circle cx="12" cy="12" r="5"/><path d="M12 2.5V5 M12 19v2.5 M2.5 12H5 '
            'M19 12h2.5 M12 12h.01"/>',
    'undo': '<path d="M9 5 4 10l5 5 M4 10h10a5 5 0 0 1 5 5v4"/>',
    'redo': '<path d="m15 5 5 5-5 5 M20 10H10a5 5 0 0 0-5 5v4"/>',
    'copy': '<rect x="8.5" y="8" width="11" height="12" rx="1.3"/><path d="M15 5V3.5H4.5v12H6"/>',
    'paste': '<path d="M8 5H5v15h14V5h-3 M8.5 11h7 M8.5 15h5"/>'
             '<rect x="8" y="3" width="8" height="4" rx="1.3"/>',
    'duplicate': '<rect x="8" y="8" width="12" height="12" rx="1.3"/>'
                 '<path d="M15 5V3.5H4v12h1 M10.8 14h6.4 M14 10.8v6.4"/>',
    'delete': '<path d="M4 6.5h16 M9 6V3.5h6V6 M6.3 7l.8 13h9.8l.8-13 M10 10v7 M14 10v7"/>',
    'scale_down': '<path d="M4.5 8V4.5H8 M16 4.5h3.5V8 M19.5 16v3.5H16 M8 19.5H4.5V16 M9 12h6"/>',
    'scale_up': '<path d="M4.5 8V4.5H8 M16 4.5h3.5V8 M19.5 16v3.5H16 M8 19.5H4.5V16 '
                'M9 12h6 M12 9v6"/>',
    'rotate_left': '<path d="M7 4 4 9l5 2 M4 9a7.5 7.5 0 1 1 2.9 9"/>',
    'rotate_right': '<path d="m17 4 3 5-5 2 M20 9a7.5 7.5 0 1 0-2.9 9"/>',
}

_STYLE = """
QLabel#railTitle { color:#193B58; font-size:15px; font-weight:700; }
QLabel#railGroup, QLabel#railSelection, QLabel#railOptionLabel { color:#486078; font-size:11px; }
QLabel#railGroup { font-weight:600; }
QScrollArea#railScroll, QWidget#railContents, QWidget#railViewport {
    border:0; background:transparent;
}
QDoubleSpinBox, QComboBox { padding:3px 4px; }
QDoubleSpinBox QLineEdit, QComboBox QLineEdit { border:0; padding:0; background:transparent; }
QLineEdit#railTextInput {
    border:1px solid #A7C3D6; border-radius:3px; color:#193B58;
    background:#F9FCFF; padding:4px 6px;
}
QLineEdit#railTextInput:focus { border-color:#2477B3; background:#FFFFFF; }
QToolButton[railButton="true"] {
    color:#234860; background:#F4F9FD; border:1px solid #B7CCDC;
    border-radius:3px; padding:1px; font-size:12px; text-align:center;
}
QToolButton[railButton="true"]:hover { color:#143E62; background:#E2F2FC; border-color:#6298BB; }
QToolButton[railButton="true"]:checked { color:white; background:#214F73; border-color:#214F73; }
QToolButton[railButton="true"]:checked:hover { color:white; background:#276088; border-color:#214F73; }
QToolButton[railButton="true"]:pressed { background:#BEDBEA; border-color:#375E7F; }
QToolButton[railButton="true"]:checked:pressed { background:#153D5E; }
QToolButton[railButton="true"]:focus { border:2px solid #1263D3; padding:0; }
QToolButton[railButton="true"]:checked:focus { border-color:#44DBF3; }
QToolButton[railButton="true"]:disabled { color:#617789; background:#EDF2F5; border-color:#CAD7DF; }
"""


def _tool_icon(key):
    icon = QIcon()
    for mode, state, ink in (
        (QIcon.Mode.Normal, QIcon.State.Off, '#28516E'),
        (QIcon.Mode.Normal, QIcon.State.On, '#FFFFFF'),
        (QIcon.Mode.Disabled, QIcon.State.Off, '#728998'),
        (QIcon.Mode.Disabled, QIcon.State.On, '#728998'),
    ):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
               f'fill="none" stroke="{ink}" stroke-width="1.8" stroke-linecap="round" '
               f'stroke-linejoin="round">{_GLYPHS[key]}</svg>')
        pixmap = QPixmap(72, 72)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        QSvgRenderer(QByteArray(svg.encode('ascii'))).render(painter)
        painter.end()
        icon.addPixmap(pixmap, mode, state)
    return icon


def _outline_swatch(color):
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#254D68'))
        painter.drawRoundedRect(1, 1, 22, 22, 3, 3)
        painter.setPen(QPen(QColor(color), 2.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(6, 7, 12, 10, 2, 2)
    return QIcon(pixmap)


class TacticalBoardToolRail(LayeredPanel):
    def __init__(self, parent=None):
        super().__init__(parent, cut=8)
        self.setObjectName('tacticalBoardToolRail')
        self.setAccessibleName('战术绘图工具栏')
        self.setFixedWidth(178)
        self.setStyleSheet(_STYLE)
        shell = QVBoxLayout(self)
        shell.setContentsMargins(12, 10, 12, 11)
        shell.setSpacing(8)
        title = QLabel('绘图工具', self)
        title.setObjectName('railTitle')
        shell.addWidget(title)

        scroll = QScrollArea(self)
        scroll.setObjectName('railScroll')
        scroll.viewport().setObjectName('railViewport')
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        contents = QWidget()
        contents.setObjectName('railContents')
        contents.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(contents)
        layout.setContentsMargins(0, 0, 0, 1)
        layout.setSpacing(5)
        scroll.setWidget(contents)
        shell.addWidget(scroll, 1)

        self.undo_button = self._button('undo', '撤销', '撤销上一步修改 · Ctrl+Z')
        self.redo_button = self._button('redo', '重做', '重做已撤销的修改 · Ctrl+Y / Ctrl+Shift+Z')
        history = QHBoxLayout()
        history.setSpacing(4)
        history.addWidget(self.undo_button, 1)
        history.addWidget(self.redo_button, 1)
        layout.addLayout(history)
        self.undo_button.setEnabled(False)
        self.redo_button.setEnabled(False)
        layout.addSpacing(2)

        self.tool_buttons = {}
        self.tool_group = QButtonGroup(self)
        for entries in (
            (('select', '选择', '选择或移动图元 · V'), ('marquee', '框选', '拖出矩形选择多个图元 · M'),
             ('ping', '指示', '在地图点按提示位置 · Alt+单击')),
            (('ship', '舰船', '在地图上放置舰船'), ('path', '箭头', '逐点绘制航线箭头'),
             ('freehand', '画笔', '按住左键在地图上自由绘制 · F')),
            (('smoke', '烟幕', '按住拖动连续布设烟幕 · B'),
             ('text', '文字', '输入文字后点击地图放置标注'), ('box', '区域框', '在地图上绘制区域框')),
        ):
            row = QHBoxLayout()
            row.setSpacing(4)
            for key, label, tip in entries:
                button = self._button(key, label, tip)
                button.setCheckable(True)
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                button.setMinimumHeight(47)
                self.tool_group.addButton(button)
                self.tool_buttons[key] = button
                row.addWidget(button, 1)
            layout.addLayout(row)
        self.tool_buttons['select'].setChecked(True)
        self.tool_buttons['freehand'].setAccessibleName('自由画笔')

        self.text_input = QLineEdit(self)
        self.text_input.setObjectName('railTextInput')
        self.text_input.setAccessibleName('地图标注文字')
        self.text_input.setPlaceholderText('输入标注文字')
        self.text_input.setMaxLength(256)
        self.text_input.setMinimumHeight(29)
        self.text_input.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.text_input)
        self.set_text_visible(False)
        self.options_layout = QVBoxLayout()
        self.options_layout.setSpacing(4)
        layout.addLayout(self.options_layout)
        self._add_style_options(layout)

        layout.addSpacing(5)
        heading = QHBoxLayout()
        edit_label = QLabel('对象操作')
        edit_label.setObjectName('railGroup')
        heading.addWidget(edit_label)
        heading.addStretch(1)
        self.selection_label = QLabel()
        self.selection_label.setObjectName('railSelection')
        heading.addWidget(self.selection_label)
        self.set_selection_count(0)
        layout.addLayout(heading)
        self.copy_button = self._button('copy', '复制', '复制选中图元 · Ctrl+C')
        self.paste_button = self._button('paste', '粘贴', '粘贴图元 · Ctrl+V')
        self.duplicate_button = self._button('duplicate', '副本', '创建选中图元的副本 · Ctrl+D')
        self.delete_button = self._button('delete', '删除', '删除选中图元 · Delete')
        edits = QGridLayout()
        edits.setSpacing(4)
        for i, button in enumerate((self.copy_button, self.paste_button, self.duplicate_button, self.delete_button)):
            edits.addWidget(button, i // 2, i % 2)
        layout.addLayout(edits)

        layout.addSpacing(5)
        transform_label = QLabel('变形')
        transform_label.setObjectName('railGroup')
        layout.addWidget(transform_label)
        self.scale_down_button = self._button('scale_down', '缩小', '缩小选中的图标或标注')
        self.scale_up_button = self._button('scale_up', '放大', '放大选中的图标或标注')
        self.rotate_left_button = self._button('rotate_left', '左转', '逆时针旋转选中的图标或标注')
        self.rotate_right_button = self._button('rotate_right', '右转', '顺时针旋转选中的图标或标注')
        transforms = QGridLayout()
        transforms.setSpacing(4)
        for i, button in enumerate(self._transform_buttons()):
            transforms.addWidget(button, i // 2, i % 2)
        layout.addLayout(transforms)
        self.set_transform_enabled(False)
        layout.addStretch(1)

    def _button(self, key, label, tip):
        button = QToolButton(self)
        button.setObjectName(f'tacticalTool_{key}')
        button.setProperty('railButton', True)
        button.setText(label)
        button.setToolTip(tip)
        button.setAccessibleName(label)
        button.setAccessibleDescription(tip)
        button.setIcon(_tool_icon(key))
        button.setIconSize(QSize(18, 18))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        button.setMinimumHeight(29)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return button

    def _option_combo(self, name, label, items, mixed):
        combo = QComboBox(self)
        combo.setObjectName(name)
        combo.setAccessibleName(label)
        combo.setToolTip(label)
        combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        combo.setMinimumHeight(27)
        combo.setPlaceholderText(mixed)
        for text, data in items:
            combo.addItem(text, data)
        combo.setCurrentIndex(0)
        return combo

    def _add_style_options(self, layout):
        self._line_options = QWidget(self)
        lines = QVBoxLayout(self._line_options)
        lines.setContentsMargins(0, 2, 0, 1)
        lines.setSpacing(4)
        line_title = QLabel('线条样式', self._line_options)
        line_title.setObjectName('railGroup')
        lines.addWidget(line_title)

        self.line_style_combo = self._option_combo('tacticalLineStyle', '线型',
                                                   (('实线', 'solid'), ('虚线', 'dashed')), '混合')
        self.line_shape_combo = self._option_combo('tacticalLineShape', '路径形状',
                                                   (('折线', 'angular'), ('曲线', 'smooth')), '混合')
        line_type = QHBoxLayout()
        line_type.setSpacing(4)
        line_type.addWidget(self.line_style_combo, 1)
        line_type.addWidget(self.line_shape_combo, 1)
        lines.addLayout(line_type)

        self._line_size_option = QWidget(self._line_options)
        self.line_width_spin = QDoubleSpinBox(self._line_size_option)
        self.line_width_spin.setObjectName('tacticalLineWidth')
        self.line_width_spin.setAccessibleName('线宽')
        self.line_width_spin.setRange(1, 12)
        self.line_width_spin.setDecimals(1)
        self.line_width_spin.setSingleStep(.5)
        self.line_width_spin.setKeyboardTracking(False)
        self.line_width_spin.setValue(3)
        self.line_width_spin.setSuffix(' px')
        self.line_width_spin.setMinimumHeight(27)
        self.line_width_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        width_label = QLabel('线宽', self._line_size_option)
        width_label.setObjectName('railOptionLabel')
        width_label.setBuddy(self.line_width_spin)
        line_size = QHBoxLayout(self._line_size_option)
        line_size.setContentsMargins(0, 0, 0, 0)
        line_size.setSpacing(6)
        line_size.addWidget(width_label)
        line_size.addWidget(self.line_width_spin, 1)
        lines.addWidget(self._line_size_option)
        layout.addWidget(self._line_options)

        self._outline_options = QWidget(self)
        outline = QVBoxLayout(self._outline_options)
        outline.setContentsMargins(0, 2, 0, 1)
        outline.setSpacing(4)
        outline_title = QLabel('舰船描边', self._outline_options)
        outline_title.setObjectName('railGroup')
        outline.addWidget(outline_title)
        self.ship_outline_combo = self._option_combo('tacticalShipOutline', '舰船描边',
                                                     (('跟随阵营', None),), '多种描边')
        self.ship_outline_combo.setIconSize(QSize(15, 15))
        for label, key, color in (('红色', 'red', '#FF5050'), ('绿色', 'green', '#50FF50'),
                                  ('白色', 'white', '#F5FCFF')):
            self.ship_outline_combo.addItem(_outline_swatch(color), label, key)
        outline.addWidget(self.ship_outline_combo)
        layout.addWidget(self._outline_options)
        self.set_line_options_visible(False)
        self.set_ship_outline_visible(False)

    def set_selection_count(self, n):
        self.selection_label.setText(f'已选 {n}' if n else '')
        self.selection_label.setVisible(n > 0)

    def _transform_buttons(self):
        return self.scale_down_button, self.scale_up_button, self.rotate_left_button, self.rotate_right_button

    def set_transform_enabled(self, enabled):
        for button in self._transform_buttons():
            button.setEnabled(enabled)

    def set_text_visible(self, visible):
        self.text_input.setVisible(visible)

    def set_line_options_visible(self, visible, *, geometry=True):
        self.line_shape_combo.setVisible(visible and geometry)
        self._line_size_option.setVisible(visible and geometry)
        self._line_options.setVisible(visible)

    def set_ship_outline_visible(self, visible):
        self._outline_options.setVisible(visible)
