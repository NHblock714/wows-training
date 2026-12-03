"""Interactive settlement distributions for the selected battle participant."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..ordinary_replay import number
from . import academy_palette as tone
from .account_exhibit import InteractiveDonut
from .layered_panel import LayeredPanel


SEGMENT_COLORS = ('#2284B4', '#775CA8', '#23928D', '#C18035', '#BD527C', '#8397AC')
CARD_MIN_WIDTH = 300


def _label(text='', *, name=''):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(True)
    if name:
        item.setObjectName(name)
    return item


def _positive_segments(card):
    segments = [row for row in card['segments'] if number(row.get('value')) and row['value'] > 0]
    if len(segments) <= len(SEGMENT_COLORS):
        return segments
    ordered = sorted(segments, key=lambda row: row['value'], reverse=True)
    visible = len(SEGMENT_COLORS) - 1
    remainder = ordered[visible:]
    return [*ordered[:visible], {'label': '其他', 'value': sum(row['value'] for row in remainder),
                               'details': remainder}]


class SettlementCard(LayeredPanel):
    def __init__(self, data, parent=None):
        is_team = data['id'].startswith('team_')
        super().__init__(parent, accent='#23829A' if is_team else tone.BLUE, cut=14)
        self.setMinimumWidth(CARD_MIN_WIDTH)
        self.setAccessibleName(data['title'])
        self.segments = _positive_segments(data)
        self.total = sum(row['value'] for row in self.segments)
        self.unit = data.get('unit', '')
        share = data.get('share')
        self.team_share_amount = data.get('numerator') if is_team else None
        self.selected = None
        self.hovered = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 11, 17, 14)
        layout.setSpacing(4)
        colors = dict(enumerate(SEGMENT_COLORS))
        if is_team:
            colors = {i: '#2284B4' if row['label'] == '本舰' else '#93ABBC' for i, row in enumerate(self.segments)}
        self.chart = InteractiveDonut('settlement', self, heading=data['title'], unit=self.unit,
            compact=True, total_caption='合计', colors=colors,
            center_summary=(f'{share:.1%}', '本舰占比') if number(share) else None)
        self.chart.setFixedHeight(165)
        self.chart.set_distribution([(i, row['label'].replace(' · ', ' / '), row['value']) for i, row in enumerate(self.segments)])
        self.chart.activated.connect(self._select)
        self.chart.hoverChanged.connect(self._hover_segment)
        layout.addWidget(self.chart)
        self.readout = _label()
        self.readout.setStyleSheet(f'color:{tone.INK};font-family:"Microsoft YaHei UI";font-size:13px;font-weight:600;')
        self.readout.setMinimumHeight(27)
        layout.addWidget(self.readout)
        self.details = _label()
        self.details.setStyleSheet(f'color:{tone.MUTED};font-family:"Microsoft YaHei UI";font-size:12px;')
        self.details.hide()
        layout.addWidget(self.details)
        layout.addStretch(1)
        self._update_readout()

    def _hover_segment(self, index):
        self.hovered = index if isinstance(index, int) else None
        self._update_readout()

    def _select(self, index):
        self.selected = index
        self.chart.select(index)
        self._update_readout()

    def _update_readout(self):
        index = self.hovered if self.hovered is not None else self.selected
        row = self.segments[index] if index is not None else None
        if row:
            value = row['value']
            self.readout.setText(f"{row['label']} · {value:,.0f}{self.unit} · {value/self.total:.1%}")
        elif self.team_share_amount is not None:
            self.readout.setText(f'本舰 {self.team_share_amount:,.0f}{self.unit} / 全队 {self.total:,.0f}{self.unit}')
        else:
            self.readout.setText(f'合计 {self.total:,.0f}{self.unit}')
        selected = self.segments[self.selected] if self.selected is not None else {}
        entries = selected.get('details') or []
        lines = [f"{selected['label']} · 明细"] if entries else []
        lines.extend(f"{entry['label']}  {entry['value']:,.0f}{self.unit}" for entry in entries)
        self.details.setText('\n'.join(lines))
        self.details.setVisible(bool(entries))


class BattleSettlementWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName('战斗结算数据分布')
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(CARD_MIN_WIDTH)
        self.cards = []
        self.columns = 0
        self.source = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        self.title = _label('战斗结算图表', name='sectionTitle')
        layout.addWidget(self.title)
        self.empty = _label('这份录像暂无该舰可绘制的结算分布。', name='subtitle')
        layout.addWidget(self.empty)
        self.grid = QGridLayout()
        self.grid.setSpacing(9)
        layout.addLayout(self.grid)

    def set_data(self, settlement):
        rows = (settlement or {}).get('cards') or []
        source = (settlement or {}).get('entity_id'), rows
        if self.source == source:
            return
        self.source = source
        self._clear_grid()
        for card in self.cards:
            card.hide()
            card.deleteLater()
        self.cards = [SettlementCard(data, self) for data in rows if _positive_segments(data)]
        self.columns = 0
        self.empty.setVisible(not self.cards)
        self._reflow()

    def _clear_grid(self):
        while self.grid.count():
            self.grid.takeAt(0)

    def _reflow(self):
        columns = max(1, min(3, len(self.cards), (self.width() + 9) // (CARD_MIN_WIDTH + 9)))
        if self.columns == columns:
            return
        self.columns = columns
        self._clear_grid()
        for index in range(3):
            self.grid.setColumnStretch(index, int(index < columns))
        for i, card in enumerate(self.cards):
            row, column = divmod(i, columns)
            self.grid.addWidget(card, row, column)
            card.show()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reflow()
