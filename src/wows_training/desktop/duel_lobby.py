"""Native invitation and seat controls for the card table."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFormLayout, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QMessageBox, QScrollArea, QSizePolicy, QStackedWidget, QTabBar, QVBoxLayout, QWidget,
)

from ..duel_match import DEFAULT_MATCH, HP_OPTIONS, MAX_HONOR_COUNT, MAX_SHIP_COUNT, SCORE_OPTIONS, SERIES_OPTIONS, TURN_OPTIONS
from .tactical_relay_transport import DEFAULT_TACTICAL_RELAY_URL
from .duel_room import DEFAULT_ROOM_RULESET, ROOM_RULESETS
from .motion import motion_enabled, subscribe_motion


MATCH_FIELDS = (
    ('best_of', '赛制', SERIES_OPTIONS, lambda n: 'BO1 · 单局' if n == 1 else f'BO{n} · 先胜 {n//2+1} 局'),
    ('ship_count', '参战舰船', range(6, MAX_SHIP_COUNT + 1), lambda n: f'{n} 种'),
    ('honor_count', '成就牌位', range(MAX_HONOR_COUNT + 1), lambda n: f'{n} 张'),
    ('hp_percent', '舰船与旗舰耐久', HP_OPTIONS, lambda n: f'{n}%'),
    ('turn_seconds', '回合限时', TURN_OPTIONS, lambda n: f'{n} 秒' if n else '不限时'),
    ('score_target', '海图胜利分数', SCORE_OPTIONS, lambda n: f'{n:,} 分'),
)
SHIP_CLASSES = {'DD':'驱逐舰','CA':'巡洋舰','BB':'战列舰','CV':'航空母舰','SS':'潜艇'}

class _RoomPages(QStackedWidget):
    # A tall setup form should not set the minimum height of a short live roster.
    def sizeHint(self):
        page = self.currentWidget()
        return page.sizeHint() if page is not None else super().sizeHint()

    def minimumSizeHint(self):
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else super().minimumSizeHint()


class DuelLobby(QDialog):
    pick_deck = Signal()

    def __init__(self, room, parent=None):
        super().__init__(parent)
        self.room = room
        self.setWindowTitle('舰历对决 · 好友房')
        self.setWindowIcon(QIcon(str(Path(__file__).with_name('duel_web') / 'folio_art' / 'division-crest.webp')))
        self.setMinimumWidth(410)
        self.setObjectName('duelLobby')
        self.setProperty('duelSurface', True)
        self._page_identity = None
        self._last_status = room.status
        self._closing_sheet = None
        art = (Path(__file__).with_name('duel_web') / 'folio_art').as_posix()
        self.setStyleSheet("""
            QDialog#duelLobby {background:#e4d8ba;color:#263a32;}
            QFrame#duelLobbyBanner {background:#243c32;border-image:url("@art/operations-cloth.webp") 1 stretch;
                border:1px solid #8b8060;border-radius:4px;}
            QDialog#duelLobby QLabel,QDialog#duelLobby QPushButton,QDialog#duelLobby QLineEdit,QDialog#duelLobby QComboBox {
                font-family:"Microsoft YaHei UI","Microsoft YaHei";font-size:13px;}
            QDialog#duelLobby QLabel#duelLobbyTitle {color:#fff2cf;font-family:"Ma Shan Zheng","Microsoft YaHei UI";font-size:23px;font-weight:700;background:transparent;}
            QDialog#duelLobby QLabel#duelRoomNumber {color:#f5e8b9;font:700 15px Consolas,monospace;padding:4px 9px;
                background-color:#23362c;border:1px solid #a69062;border-radius:3px;}
            QLabel#duelLobbyNotice {color:#642b21;background:#f0d0b6;padding:6px 9px;border-radius:3px;}
            QFrame#duelMatchSettings {background:#ede4cd;border-image:url("@art/dossier-leaf.webp") 1 stretch;
                border:1px solid #ac9975;border-radius:3px;}
            QLabel#duelMatchReadout {background:#e9dfc8;color:#34463a;padding:6px 8px;border:1px solid #ac9c7d;}
            QDialog#duelLobby QLineEdit,QDialog#duelLobby QComboBox {color:#273a31;background:#faf4e4;
                border:1px solid #9a8e70;border-radius:3px;padding:4px 6px;}
            QDialog#duelLobby QLineEdit:focus,QDialog#duelLobby QComboBox:focus {border-color:#426351;}
            QDialog#duelLobby QComboBox::drop-down {background:#d9c9a6;color:#334b39;width:19px;
                border:0;border-left:1px solid #a59676;}
            QDialog#duelLobby QComboBox::down-arrow {image:url("@art/list-arrow.png");width:9px;height:6px;}
            QDialog#duelLobby QComboBox QAbstractItemView {background:#f2e7ca;color:#283a31;
                border:1px solid #958469;selection-background-color:#46614d;selection-color:#fff2cf;}
            QDialog#duelLobby QTabBar::tab {border-image:none;border:1px solid #ad9d79;background:#d9caab;color:#3a4436;padding:5px 12px;}
            QDialog#duelLobby QTabBar::tab:selected {background:#3d5847;color:#fff4d6;border-bottom:2px solid #bda167;}
            QPushButton#duelPrimary {border-image:none;background:#355443;color:#fff4d6;font-weight:700;
                border:1px solid #796d4b;border-radius:4px;padding:6px 18px;}
            QPushButton#duelPrimary:hover {background:#426852;}
            QPushButton#duelPrimary:pressed {background:#263c31;}
            QPushButton#duelPrimary:disabled {background:#d1c8b1;color:#696557;border-color:#b9ad92;}
            QFrame[station="true"] {border:1px solid #8d8163;border-radius:5px;background:#eadfbf;
                border-image:url("@art/dossier-leaf.webp") 8 stretch;}
            QLabel#stationLabel {color:#f3e8c8;background:#43594b;border-radius:2px;padding:1px 6px;font-weight:bold;}
            QLabel#stationLabel[side="1"] {background:#745047;}
            QLabel#stationStatus {color:#4c5746;background:transparent;font-weight:600;}
            QDialog#duelLobby QLabel#stationName {color:#283c32;background:transparent;font-size:16px;font-weight:bold;}
            QLabel#observerManifest {padding:8px 10px;color:#f7efcf;border-image:url("@art/operations-cloth.webp") 5 stretch;
                background:#324b3d;border:1px solid #807d59;border-radius:3px;}
            QLabel#roomSectionTitle {font-weight:bold;color:#334b40;background:transparent;}
            QDialog#duelLobby QWidget#roomRegister {border:7px solid #a29374;
                border-image:url("@art/ledger-white.webp") 16 stretch;background:#e5deca;}
            QScrollArea#roomSheet {background:transparent;border:0;}
            QDialog#duelLobby QPushButton[roomTool="true"] {color:#f1e9d3;background:#394940;border-image:none;
                border:1px solid #8e8768;border-radius:4px;padding:5px 8px;font-weight:600;}
            QDialog#duelLobby QPushButton[roomTool="true"]:hover {color:#fff3c9;background:#43584b;border-color:#bfa56d;}
            QDialog#duelLobby QPushButton[roomTool="true"]:focus {border-color:#bb933e;}
            QDialog#duelLobby QPushButton[roomTool="true"]:disabled {color:#797c6e;background:#d5cfbb;border-color:#bcb393;}
            """.replace('@art', art))
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        banner = QFrame(self)
        banner.setObjectName('duelLobbyBanner')
        heading = QHBoxLayout(banner)
        title = QLabel('好友对决', banner)
        title.setObjectName('duelLobbyTitle')
        heading.addWidget(title)
        heading.addStretch(1)
        self.code = QLabel(banner)
        self.code.setObjectName('duelRoomNumber')
        self.code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.code.setAccessibleName('房间号')
        self.code.setToolTip('房间号')
        heading.addWidget(self.code)
        layout.addWidget(banner)
        self.pages = _RoomPages(self)
        self._page_ink = QGraphicsOpacityEffect(self.pages)
        self._page_ink.setOpacity(1)
        self.pages.setGraphicsEffect(self._page_ink)
        self._page_turn = QPropertyAnimation(self._page_ink, b'opacity', self)
        self._page_turn.setEasingCurve(QEasingCurve.Type.OutCubic)
        subscribe_motion(self, self._motion_changed)
        layout.addWidget(self.pages)
        setup = QWidget(self.pages)
        form_layout = QVBoxLayout(setup)
        form_layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabBar(setup)
        self.tabs.addTab('创建房间')
        self.tabs.addTab('加入房间')
        form_layout.addWidget(self.tabs)
        self.form = QFormLayout()
        form_layout.addLayout(self.form)
        self.entry_role = QComboBox(setup)
        self.entry_role.addItem('参赛席', False)
        self.entry_role.addItem('观战席', True)
        self.entry_role.setAccessibleName('入房身份')
        self.form.addRow('入房身份', self.entry_role)
        self.rules = QComboBox(setup)
        self.rules.setAccessibleName('好友对局规则')
        for value, label in ROOM_RULESETS.items():
            self.rules.addItem(label, value)
        self.rules.setCurrentIndex(self.rules.findData(DEFAULT_ROOM_RULESET))
        self.form.addRow('对局规则', self.rules)
        self.settings = QFrame(setup)
        self.settings.setObjectName('duelMatchSettings')
        settings_form = QFormLayout(self.settings)
        self.match_fields = {}
        for key, label, choices, display in MATCH_FIELDS:
            field = QComboBox(self.settings)
            field.setAccessibleName(label)
            for choice in choices:
                field.addItem(display(choice), choice)
            field.setCurrentIndex(field.findData(getattr(DEFAULT_MATCH, key)))
            settings_form.addRow(label, field)
            self.match_fields[key] = field
        self.class_fields = {}
        class_grid = QHBoxLayout()
        for key, label in SHIP_CLASSES.items():
            group = QVBoxLayout()
            group.addWidget(QLabel(label,self.settings))
            field = QComboBox(self.settings)
            field.setAccessibleName(label+'上限')
            field.addItem('不限', None)
            for number in range(MAX_SHIP_COUNT + 1):
                field.addItem('禁用' if number == 0 else str(number), number)
            group.addWidget(field)
            class_grid.addLayout(group)
            self.class_fields[key] = field
        settings_form.addRow('每方舰种上限', class_grid)
        self.cap_warning=QLabel(self.settings)
        self.cap_warning.setWordWrap(True)
        settings_form.addRow(self.cap_warning)
        self.form.addRow(self.settings)
        self.target = QLineEdit(setup)
        self.target.setPlaceholderText('20 位房间号或完整邀请')
        self.target.setMaxLength(1100)
        self.name = QLineEdit(setup)
        self.name.setPlaceholderText('房间内显示的昵称')
        self.name.setMaxLength(24)
        self.password = QLineEdit(setup)
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setMaxLength(128)
        self.password.setPlaceholderText('双方使用同一房间密码')
        self.server = QLineEdit(DEFAULT_TACTICAL_RELAY_URL, setup)
        self.form.addRow('房间', self.target)
        self.form.addRow('昵称', self.name)
        self.form.addRow('密码', self.password)
        self.form.addRow('中继', self.server)
        self.submit = QPushButton(setup)
        self.submit.setObjectName('duelPrimary')
        self.submit.clicked.connect(self._submit)
        form_layout.addWidget(self.submit)
        self.pages.addWidget(setup)
        session = QWidget(self.pages)
        session.setObjectName('roomRegister')
        current = QVBoxLayout(session)
        current.setContentsMargins(12, 12, 12, 12)
        self.status = QLabel(session)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.seat_names = []
        self.seat_states = []
        stations = QHBoxLayout()
        for index, side in enumerate(('甲方', '乙方')):
            card = QFrame(session)
            card.setProperty('station', True)
            fields = QVBoxLayout(card)
            fields.setContentsMargins(10, 6, 10, 7)
            fields.setSpacing(3)
            label = QLabel(side + '参赛席', card)
            label.setObjectName('stationLabel')
            label.setProperty('side', str(index))
            captain = QLabel(card)
            captain.setObjectName('stationName')
            captain.setTextFormat(Qt.TextFormat.PlainText)
            captain.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            captain.setWordWrap(True)
            flag = QLabel(card)
            flag.setObjectName('stationStatus')
            fields.addWidget(label,0,Qt.AlignmentFlag.AlignLeft)
            fields.addWidget(captain)
            fields.addWidget(flag)
            self.seat_names.append(captain)
            self.seat_states.append(flag)
            stations.addWidget(card, 1)
        self.audience_heading = QLabel(session)
        self.audience_heading.setObjectName('roomSectionTitle')
        self.audience = QLabel(session)
        self.audience.setObjectName('observerManifest')
        self.audience.setTextFormat(Qt.TextFormat.PlainText)
        self.audience.setWordWrap(True)
        self.match_readout = QLabel(session)
        self.match_readout.setObjectName('duelMatchReadout')
        self.match_readout.setWordWrap(True)
        self.match_readout.setTextFormat(Qt.TextFormat.PlainText)
        current.addWidget(self.status)
        current.addLayout(stations)
        current.addWidget(self.audience_heading)
        current.addWidget(self.audience)
        current.addWidget(self.match_readout)
        participation = QHBoxLayout()
        self.enroll = QPushButton('申请参赛',session)
        self.enroll.clicked.connect(lambda:self.room.set_participation(True))
        self.stand_down = QPushButton('转入观战席',session)
        self.stand_down.clicked.connect(self._stand_down)
        self.review = QPushButton('上一轮战报',session)
        self.review.clicked.connect(self._review)
        for button in (self.enroll,self.stand_down,self.review):
            button.setProperty('roomTool',True)
            participation.addWidget(button)
        current.addLayout(participation)
        self.pick = QPushButton('按房规编成舰队',session)
        self.pick.setObjectName('duelPrimary')
        self.pick.clicked.connect(self._pick)
        current.addWidget(self.pick)
        self.return_table = QPushButton('返回牌桌',session)
        self.return_table.setObjectName('duelPrimary')
        self.return_table.clicked.connect(self.accept)
        current.addWidget(self.return_table)
        actions = QHBoxLayout()
        self.copy_code = QPushButton('复制房间号', session)
        self.copy_code.clicked.connect(lambda: self._copy(self.room.room_code))
        self.copy_invite = QPushButton('复制邀请', session)
        self.copy_invite.clicked.connect(lambda: self._copy(self.room.invite))
        self.leave_button = QPushButton(session)
        self.leave_button.clicked.connect(self._leave)
        for button in (self.copy_code,self.copy_invite,self.leave_button):
            button.setProperty('roomTool',True)
        actions.addWidget(self.copy_code)
        actions.addWidget(self.copy_invite)
        actions.addStretch(1)
        actions.addWidget(self.leave_button)
        current.addStretch(1)
        current.addLayout(actions)
        session_scroll = QScrollArea(self.pages)
        session_scroll.setObjectName('roomSheet')
        session_scroll.setWidgetResizable(True)
        session_scroll.setMinimumHeight(250)
        session_scroll.setWidget(session)
        self.pages.addWidget(session_scroll)
        self.feedback = QLabel(self)
        self.feedback.setObjectName('duelLobbyNotice')
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        self.feedback.hide()
        self.tabs.currentChanged.connect(self.refresh)
        self.rules.currentIndexChanged.connect(self.refresh)
        self.match_fields['ship_count'].currentIndexChanged.connect(self.refresh)
        for field in self.class_fields.values():
            field.currentIndexChanged.connect(self.refresh)
        for field in (self.target, self.name, self.password, self.server):
            field.textChanged.connect(self.refresh)
            field.returnPressed.connect(self._submit)
        room.changed.connect(self.refresh)
        room.notice.connect(self._notice)
        self.refresh()

    def _notice(self, reason):
        self.feedback.setText(reason)
        self.feedback.setVisible(bool(reason))

    def _copy(self, value):
        if value:
            QApplication.clipboard().setText(value)
            self._notice('已复制')

    def _submit(self):
        if self.room.role != 'idle' or not self.submit.isEnabled():
            return
        self.feedback.hide()
        if self.tabs.currentIndex() == 0:
            self.room.host(self.name.text(), self.password.text(), relay_url=self.server.text(),
                           spectate=bool(self.entry_role.currentData()),
                           ruleset=self.rules.currentData(),
                           config={**{key: field.currentData() for key, field in self.match_fields.items()},
                                   'class_limits':{key:field.currentData() for key,field in self.class_fields.items()
                                                   if field.currentData() is not None}})
        else:
            self.room.join(self.target.text(), self.name.text(), self.password.text(), relay_url=self.server.text(),
                           spectate=bool(self.entry_role.currentData()))

    def _confirm(self, title, consequence):
        box = QMessageBox(QMessageBox.Icon.Question,title,consequence,parent=self)
        cancel = box.addButton('取消',QMessageBox.ButtonRole.RejectRole)
        confirm = box.addButton(title,QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() is confirm

    def _stand_down(self):
        if self.room.status == 'playing':
            if self._confirm('弃赛并留房','本轮 BO 将中止，双方的参赛席会重新开放。'):
                self.room.withdraw_series()
        else:
            self.room.set_participation(False)

    def _leave(self):
        host = self.room.role == 'host'
        if host and not self._confirm('关闭房间','房内所有人都会断开连接。'):
            return
        if not host and self.room.status == 'playing' and self.room.seat in (0,1):
            if not self._confirm('离开房间','你正占用参赛席，离开会中断本轮对局。'):
                return
        self.room.leave()

    def _review(self):
        record = self.room.last_result
        if not record:
            return
        result = record['view']
        series = result['series']
        wins = series['wins']
        names = record['names']
        report = QDialog(self)
        report.setWindowTitle('本轮战报' if record['series_id']==self.room.series_id else '上一轮战报')
        paper = QVBoxLayout(report)
        title = QLabel(f"BO{series['best_of']}　·　第 {series['round']} 局",report)
        title.setObjectName('roomSectionTitle')
        paper.addWidget(title)
        score = QLabel(f"{names[0]}　{wins[0]} ∶ {wins[1]}　{names[1]}",report)
        score.setTextFormat(Qt.TextFormat.PlainText)
        score.setWordWrap(True)
        paper.addWidget(score)
        q = result.get('conquest') or {}
        values = q.get('score', [])
        if len(values)==2:
            paper.addWidget(QLabel(f"末局海图积分　{values[0]} ∶ {values[1]}",report))
        cause = QLabel(result.get('victory_reason') or '',report)
        cause.setTextFormat(Qt.TextFormat.PlainText)
        paper.addWidget(cause)
        close = QPushButton('返回房间',report)
        close.clicked.connect(report.accept)
        paper.addWidget(close)
        report.exec()

    def _pick(self):
        if self.room.can_prepare:
            self.hide()
            self.pick_deck.emit()

    def _motion_changed(self, enabled):
        if not enabled:
            self._page_turn.stop()
            self._page_ink.setOpacity(1)
            self._clear_closing_sheet()

    def _reveal(self):
        self._page_turn.stop()
        self._page_ink.setOpacity(1)
        if self.isVisible() and motion_enabled(self):
            self._page_turn.setDuration(165)
            self._page_turn.setStartValue(.55)
            self._page_turn.setEndValue(1.)
            self._page_turn.start()

    def _clear_closing_sheet(self):
        sheet, self._closing_sheet = self._closing_sheet, None
        if sheet is not None:
            sheet.hide()
            sheet.deleteLater()

    def showEvent(self, event):
        super().showEvent(event)
        self._clear_closing_sheet()
        self._reveal()

    def done(self, result):
        # The real dialog closes immediately. Only its noninteractive paper impression fades.
        owner = self.parentWidget()
        self._clear_closing_sheet()
        if self.isVisible() and owner and owner.isVisible() and motion_enabled(self):
            sheet = QLabel(owner)
            sheet.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            sheet.setPixmap(self.grab())
            sheet.resize(self.size())
            sheet.move(owner.mapFromGlobal(self.mapToGlobal(QPoint(0, 0))))
            ink = QGraphicsOpacityEffect(sheet)
            sheet.setGraphicsEffect(ink)
            fade = QPropertyAnimation(ink, b'opacity', sheet)
            fade.setDuration(130)
            fade.setStartValue(.8)
            fade.setEndValue(0.)
            fade.finished.connect(lambda: self._clear_closing_sheet() if self._closing_sheet is sheet else None)
            self._closing_sheet = sheet
            sheet.show()
            sheet.raise_()
            fade.start()
        super().done(result)

    def refresh(self, *_):
        room = self.room
        entered_game = room.status == 'playing' and self._last_status in ('waiting','preparing','connecting')
        self._last_status = room.status
        self.pages.setCurrentIndex(int(room.role != 'idle'))
        self.code.setVisible(bool(room.role!='idle' and room.room_code))
        identity = (self.pages.currentIndex(), self.tabs.currentIndex())
        if identity != self._page_identity:
            self._page_identity = identity
            self._reveal()
            self.pages.updateGeometry()
            if room.role != 'idle' and self.isVisible():
                self.resize(max(450,self.width()), 420)
        if room.role == 'idle':
            self.name.setReadOnly(bool(room.account_name))
            if room.account_name and self.name.text() != room.account_name:
                self.name.setText(room.account_name)
            host = self.tabs.currentIndex() == 0
            invite = not host and '://' in self.target.text()
            self.form.setRowVisible(self.settings, host)
            self.form.setRowVisible(self.rules, host)
            self.form.setRowVisible(self.target, not host)
            self.form.setRowVisible(self.server, not invite)
            needed=self.match_fields['ship_count'].currentData()
            capacity=sum(field.currentData() if field.currentData() is not None else needed
                         for field in self.class_fields.values())
            feasible=capacity>=needed
            self.cap_warning.setVisible(host and not feasible)
            if not feasible:
                self.cap_warning.setText(f'舰种上限合计为 {capacity}，每方需要 {needed} 艘。')
            self.submit.setText('发布规则并创建房间' if host else '加入房间查看规则')
            self.submit.setEnabled(bool(self.name.text().strip() and self.password.text()
                                        and (feasible if host else self.target.text().strip())
                                        and (invite or self.server.text().strip())))
            return
        if entered_game and self.isVisible():
            self.accept()
        if room.status in ('waiting', 'preparing', 'playing'):
            self.password.clear()
        labels = {'connecting': '正在连接中央中继…', 'waiting': '等待参赛者入座',
                  'preparing':'编成准备中', 'playing': '对局进行中',
                  'finished': '本轮已结束 · 下轮开放报名', 'reconnecting': room.message}
        message = labels.get(room.status, '')
        if room.status=='finished' and room.current_view:
            wins=room.current_view['series']['wins']
            message=f"本轮结束　甲方 {wins[0]} ∶ {wins[1]} 乙方　·　下轮开放报名"
        self.status.setText(message)
        self.code.setText(room.room_code if room.invite else '…')
        self.copy_code.setEnabled(bool(room.invite and room.room_code))
        self.copy_invite.setEnabled(bool(room.invite))
        members = room.members
        for i,(name,status) in enumerate(zip(self.seat_names,self.seat_states)):
            member = next((m for m in members if m['seat']==i), None)
            name.setText(member['name'] if member else '空席')
            name.setToolTip(name.text())
            flags=[]
            if member:
                if member['host']: flags.append('房主')
                if member['id']==room.member_id: flags.append('本机')
                flags.append('离线' if not member['online'] else '参赛中' if room.status=='playing' else
                             '本轮结束' if room.status=='finished' else '已准备' if member['ready'] else '待编成')
            status.setText(' · '.join(flags) if flags else '待报名')
        observers = [m for m in members if m['seat'] is None]
        self.audience_heading.setText(f'观战席　{len(observers)} 人')
        self.audience.setVisible(bool(observers))
        self.audience.setText('　 /　'.join(m['name']+('（房主）' if m['host'] else '')+
                                            (' · 本机' if m['id']==room.member_id else '')+
                                            (' · 离线' if not m['online'] else '') for m in observers))
        open_round = room.status in ('preparing','waiting','finished')
        free_seat = sum(m['seat'] in (0,1) for m in members)<2
        self.enroll.setVisible(open_round and (room.seat is None or room.status=='finished'))
        self.enroll.setEnabled((free_seat or room.status=='finished') and not room.pending)
        self.enroll.setText('报名下一轮' if room.status=='finished' else '申请参赛席' if free_seat else '参赛席已满')
        self.stand_down.setVisible(room.status=='finished' or room.seat in (0,1) and room.status in ('preparing','waiting','playing'))
        self.stand_down.setText('弃赛并留房' if room.status=='playing' else '留在观战席' if room.status=='finished' else '转入观战席')
        self.stand_down.setEnabled(not room.pending)
        self.review.setVisible(bool(room.last_result))
        self.review.setText('本轮战报' if room.status=='finished' else '上一轮战报')
        self.return_table.setVisible(room.current_view is not None and room.status in ('playing','finished'))
        self.return_table.setText('回看牌桌' if room.status=='finished' else '观看牌桌' if room.is_observer else '返回牌桌')
        self.pick.setVisible(room.can_prepare)
        config = room.config if room.role == 'host' or room.status != 'connecting' else None
        if config:
            caps=config.get('class_limits',{})
            limits=' · '.join(label+(' 禁用' if caps[key]==0 else f' ≤ {caps[key]}') for key,label in SHIP_CLASSES.items() if key in caps)
            rules=' · '.join(f'{label} {display(config[key])}' for key, label, _, display in MATCH_FIELDS)
            self.match_readout.setText(rules+'\n'+(limits or '舰种不限'))
        else:
            self.match_readout.setText('正在同步对局设置…')
        self.leave_button.setText('关闭房间' if room.role == 'host' else '离开房间')
