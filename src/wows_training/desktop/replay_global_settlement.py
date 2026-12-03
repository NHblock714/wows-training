"""Side-by-side fleet results for the battle review roster tab."""
from html import escape

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from ..ordinary_replay import number
from . import academy_palette as tone
from .layered_panel import LayeredPanel


# The compact table headings leave room for real player names on a laptop.
COLUMNS = (
    ('player', '玩家 / 军团', '玩家'), ('ship', '舰船', '舰船'),
    ('damage', '输出', '输出伤害'), ('spotting_damage', '侦察', '侦察伤害'),
    ('kills', '击沉', '击沉舰船'), ('aircraft_kills', '击落', '击落飞机'),
    ('base_xp', '基础经验', '基础经验'),
)
MISSING = '—'


class _TeamTable(QTableWidget):
    """Keep numeric cells legible while giving remaining space to the names."""

    def __init__(self, parent=None):
        super().__init__(0, len(COLUMNS), parent)
        self.widths = []
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setHorizontalHeaderLabels([title for _, title, _ in COLUMNS])
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.horizontalHeader().setMinimumSectionSize(26)
        self.horizontalHeader().setSectionsClickable(True)
        self.horizontalHeader().setHighlightSections(False)
        for index, (_, _, title) in enumerate(COLUMNS):
            self.horizontalHeaderItem(index).setToolTip(f'按{title}排序')

    def fit_contents(self):
        # Keep the seven columns readable without budgeting a native sorting arrow in every header.
        heading = self.horizontalHeader().fontMetrics()
        self.widths = [heading.horizontalAdvance(title) + 14 for _, title, _ in COLUMNS]
        self.widths[0] = max(94, self.widths[0])
        self.widths[1] = max(64, self.widths[1])
        font = self.font()
        font.setBold(True)
        figures = QFontMetrics(font)
        for column in range(2, len(COLUMNS)):
            for row in range(self.rowCount()):
                text = self.item(row, column).text()
                self.widths[column] = max(self.widths[column], figures.horizontalAdvance(text) + 14)
        self._fit_viewport()

    def _fit_viewport(self):
        if not self.widths:
            return
        widths = self.widths.copy()
        extra = max(0, self.viewport().width() - sum(widths))
        widths[0] += extra * 3 // 5
        widths[1] += extra - extra * 3 // 5
        for column, width in enumerate(widths):
            self.setColumnWidth(column, width)
        height = self.horizontalHeader().height() + self.verticalHeader().length() + 2 * self.frameWidth()
        if self.viewport().width() < sum(widths):
            height += self.horizontalScrollBar().sizeHint().height()
        self.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_viewport()


class _TeamCard(LayeredPanel):
    player_activated = Signal(int)

    def __init__(self, title, players, index, parent):
        accent = {'我方': '#14629A', '敌方': '#9B4862', '队伍 0': '#14629A',
                  '队伍 1': '#9B4862'}.get(title, tone.MUTED)
        super().__init__(parent, accent=accent, cut=12)
        self.players = players
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)
        self.setAccessibleName(f'{title}结算')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 16, 15)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(8)
        heading = QLabel(title)
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setStyleSheet(f'color:{accent}; font-size:17px; font-weight:700;')
        header.addWidget(heading)
        count = QLabel(f'{len(players)} 艘')
        count.setStyleSheet(f'color:{tone.MUTED}; font-size:12px;')
        header.addWidget(count)
        header.addStretch()
        layout.addLayout(header)
        self.table = _TeamTable(self)
        self.table.setObjectName(f'globalSettlementTeamTable{index}')
        self.table.setAccessibleName(f'{title}玩家结算表')
        self.table.setAccessibleDescription('双击或按回车查看所选玩家的战斗概览。')
        self.table.setStyleSheet(f'''
            QTableWidget {{ background:{tone.PAPER}; alternate-background-color:#F4F8FC;
                            color:{tone.INK}; border:1px solid {tone.LINE}; }}
            QTableWidget:focus {{ border-color:{tone.BLUE}; }}
            QTableWidget::item {{ padding:2px 4px; border-bottom:1px solid #DDE7F0; }}
            QTableWidget::item:selected {{ background:#D4E8FA; color:{tone.INK}; }}
            QHeaderView::section {{ background:#E9F1F8; color:#35506A; padding:4px 3px;
                                   border:0; border-bottom:2px solid {accent}; font-size:12px; }}
        ''')
        layout.addWidget(self.table)
        self.table.cellActivated.connect(self._activate_player)

    def _activate_player(self, row, _column):
        item = self.table.item(row, 0)
        index = item.data(Qt.ItemDataRole.UserRole) if item else None
        if isinstance(index, int):
            self.player_activated.emit(index)

    def rank(self, column, descending):
        key = COLUMNS[column][0]
        selected = self.table.currentItem()
        selected_index = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        if column < 2:
            def value(row):
                return (row.get(key) or '').casefold() or None
        else:
            def value(row):
                return row[key] if number(row.get(key)) else None
        known = [p for p in self.players if value(p) is not None]
        missing = [p for p in self.players if value(p) is None]
        ordered = sorted(known, key=value, reverse=descending) + missing
        self.table.setRowCount(len(ordered))
        for row, player in enumerate(ordered):
            name = player.get('player') or MISSING
            clan = player.get('clan')
            identity = f'{name}\n[{clan}]' if clan else name
            self.table.setRowHeight(row, 43 if clan else 33)
            for col, (field, _, _) in enumerate(COLUMNS):
                if col == 0:
                    text = identity
                elif col == 1:
                    text = player.get('ship') or MISSING
                else:
                    amount = player.get(field)
                    if isinstance(amount, float) and amount.is_integer():
                        amount = int(amount)
                    text = f'{amount:,}' if number(amount) else MISSING
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, player.get('participant_index'))
                item.setToolTip('<qt>' + escape(text).replace('\n', '<br>') + '</qt>')
                if col >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if text == MISSING:
                    item.setForeground(QColor(tone.MUTED))
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, '未记录')
                elif col == column:
                    item.setForeground(QColor('#124F80'))
                    font = self.table.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(row, col, item)
            if selected_index is not None and selected_index == player.get('participant_index'):
                self.table.setCurrentCell(row, 0)
        order = Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder
        self.table.horizontalHeader().setSortIndicator(column, order)
        self.table.fit_contents()


class GlobalSettlementWidget(QWidget):
    player_activated = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName('全员战斗结算')
        self.cards = []
        self.columns = 0
        self.descending = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 6)
        layout.setSpacing(7)
        bar = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName('subtitle')
        self.status.setWordWrap(True)
        bar.addWidget(self.status, 1)
        label = QLabel('排序')
        bar.addWidget(label)
        self.metric_choice = QComboBox()
        self.metric_choice.setObjectName('globalSettlementMetric')
        self.metric_choice.setAccessibleName('双方结算排序指标')
        label.setBuddy(self.metric_choice)
        for field, _, title in COLUMNS:
            self.metric_choice.addItem(title, field)
        self.metric_choice.setCurrentIndex(self.metric_choice.findData('base_xp'))
        self.metric_choice.currentIndexChanged.connect(self._choose_metric)
        bar.addWidget(self.metric_choice)
        self.direction = QPushButton()
        self.direction.clicked.connect(self._toggle_direction)
        bar.addWidget(self.direction)
        layout.addLayout(bar)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.content = QWidget()
        self.grid = QGridLayout(self.content)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.content)
        self.scroll.viewport().installEventFilter(self)
        layout.addWidget(self.scroll, 1)
        self.set_data(None)

    def set_data(self, settlement):
        for card in self.cards:
            self.grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.cards.clear()
        self.columns = 0
        for index, team in enumerate((settlement or {}).get('teams', [])):
            card = _TeamCard(team['title'], team['players'], index, self)
            card.player_activated.connect(self.player_activated)
            card.table.horizontalHeader().sectionClicked.connect(self._header_clicked)
            self.cards.append(card)
        status = (settlement or {}).get('status')
        if not self.cards:
            self.status.setText('暂无参战阵容。')
        elif status == 'unavailable':
            self.status.setText('仅有参战阵容，录像未提供赛后结算。')
        elif status == 'partial':
            self.status.setText('部分结算可用，— 表示未记录。')
        else:
            self.status.setText('全员赛后结算')
        self.metric_choice.setEnabled(bool(self.cards))
        self.direction.setEnabled(bool(self.cards))
        self._rank()
        self.scroll.verticalScrollBar().setValue(0)

    def _header_clicked(self, column):
        if column == self.metric_choice.currentIndex():
            self._toggle_direction()
        else:
            self.metric_choice.setCurrentIndex(column)

    def _choose_metric(self, column):
        self.descending = column >= 2
        self._rank()

    def _toggle_direction(self):
        self.descending = not self.descending
        self._rank()

    def _rank(self):
        self.direction.setText('降序' if self.descending else '升序')
        self.direction.setAccessibleName(f'当前{self.direction.text()}，切换排序方向')
        for card in self.cards:
            card.rank(self.metric_choice.currentIndex(), self.descending)
        self._reflow()

    def _reflow(self):
        card_width = max((sum(card.table.widths) + 36 for card in self.cards), default=0)
        columns = 2 if len(self.cards) >= 2 and self.scroll.viewport().width() >= 2 * card_width + 8 else 1
        if columns == self.columns:
            return
        self.columns = columns
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, int(columns == 2))
        for i, card in enumerate(self.cards):
            self.grid.removeWidget(card)
            row, column = divmod(i, columns)
            self.grid.addWidget(card, row, column, Qt.AlignmentFlag.AlignTop)
            card.show()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and watched is self.scroll.viewport():
            self._reflow()
        return super().eventFilter(watched, event)
