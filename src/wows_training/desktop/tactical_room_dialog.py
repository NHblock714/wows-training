"""Room setup and host controls for the tactical board."""
from __future__ import annotations

import secrets

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QStackedWidget,
    QTabBar, QVBoxLayout, QWidget,
)

from .instruction_label import InstructionLabel
from .tactical_relay_transport import DEFAULT_TACTICAL_RELAY_URL

_ROOM_STYLE = """
QDialog#tacticalRoom { background: #EDF4FA; }
QFrame#roomHeader { background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
    stop:0 #DCECF8, stop:1 #EDF5FD); border: 1px solid #B4CEDF;
    border-left: 4px solid #438BAD; border-radius: 5px; }
QLabel#roomTitle { color: #193E5B; font-size: 20px; font-weight: 700; background: transparent; }
QLabel#roomSubtitle { color: #415F75; background: transparent; }
QLabel#roomPin { color: #163F61; font: bold 20px Consolas, monospace; }
QLabel#roomNotice { color: #87491A; background: #FFF3DF; border-radius: 4px; padding: 6px; }
QPushButton#roomPrimary { color: #123D61; background: #CCE4F7; padding: 5px 15px;
    border: 1px solid #6597BC; border-radius: 4px; font-weight: 600; }
QPushButton#roomPrimary:hover { background: #B9DAF3; }
QPushButton#roomPrimary:disabled { background: #D6E2EB; color: #647989; border-color: #B7CAD8; }
QListWidget { background: #FFFFFF; border: 1px solid #BDCDDE; border-radius: 4px; }
QListWidget::item { padding: 6px 8px; }
QListWidget::item:selected { color: #123D5B; background: #D5EAF8; }
"""

_ROLES = {'host': '房主', 'viewer': '只读', 'editor': '可编辑'}


class TacticalRoomDialog(QDialog):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel, self.room = panel, panel.room
        self.setObjectName('tacticalRoom')
        self.setWindowTitle('战术室')
        self.setStyleSheet(_ROOM_STYLE)
        self.resize(490, 405)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(10)
        header = QFrame()
        header.setObjectName('roomHeader')
        head = QVBoxLayout(header)
        head.setContentsMargins(14, 10, 14, 10)
        title = QLabel('战术室')
        title.setObjectName('roomTitle')
        head.addWidget(title)
        self.subtitle = InstructionLabel(terms=('完整邀请', '房间号', '房间密码', '同一中继服务器', '同一局域网', '只读', '编辑权限'))
        self.subtitle.setObjectName('roomSubtitle')
        self.subtitle.setWordWrap(True)
        head.addWidget(self.subtitle)
        layout.addWidget(header)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        setup = QWidget()
        self.pages.addWidget(setup)
        setup_layout = QVBoxLayout(setup)
        setup_layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabBar()
        self.tabs.setExpanding(True)
        self.tabs.addTab('加入房间')
        self.tabs.addTab('创建房间')
        setup_layout.addWidget(self.tabs)
        form = QFormLayout()
        setup_layout.addLayout(form)
        self.network = QComboBox()
        self.network.addItem('中央中继', 'relay')
        self.network.addItem('局域网', 'lan')
        form.addRow('连接方式', self.network)
        self.nickname = QLineEdit()
        self.nickname.setMaxLength(24)
        self.nickname.setPlaceholderText('成员列表中显示的名称')
        self.nickname.setText(f'指挥员{secrets.randbelow(10000):04d}')
        form.addRow('我的昵称', self.nickname)
        self.target = QLineEdit()
        self.target.setMaxLength(2048)
        form.addRow('房间号或邀请地址', self.target)
        self.setup_form = form
        self.relay_url = QLineEdit(DEFAULT_TACTICAL_RELAY_URL)
        self.relay_url.setMaxLength(1024)
        self.relay_url.setPlaceholderText('ws:// 或 wss:// 服务器地址')
        form.addRow('中继服务器', self.relay_url)
        self.password = QLineEdit()
        self.password.setMaxLength(128)
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow('房间密码', self.password)
        self.submit = QPushButton()
        self.submit.setObjectName('roomPrimary')
        setup_layout.addWidget(self.submit, 0, Qt.AlignmentFlag.AlignRight)
        setup_layout.addStretch()
        self.tabs.currentChanged.connect(self._setup_changed)
        self.network.currentIndexChanged.connect(self._setup_changed)
        for field in (self.nickname, self.target, self.password, self.relay_url):
            field.textChanged.connect(self._setup_changed)
            field.returnPressed.connect(self._start)
        self.submit.clicked.connect(self._start)

        session = QWidget()
        self.pages.addWidget(session)
        session_layout = QVBoxLayout(session)
        session_layout.setContentsMargins(0, 0, 0, 0)
        identity = QHBoxLayout()
        self.pin_label = QLabel('房间号')
        identity.addWidget(self.pin_label)
        self.pin = QLabel()
        self.pin.setObjectName('roomPin')
        self.pin.setTextFormat(Qt.TextFormat.PlainText)
        self.pin.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        identity.addWidget(self.pin, 1)
        self.copy = QPushButton('复制邀请地址')
        self.copy.clicked.connect(self._copy_invite)
        identity.addWidget(self.copy)
        session_layout.addLayout(identity)
        self.member_title = QLabel('房间成员')
        session_layout.addWidget(self.member_title)
        self.member_list = QListWidget()
        self.member_list.setAccessibleName('房间成员及权限')
        session_layout.addWidget(self.member_list, 1)
        self.follow = QCheckBox('跟随房主的地图视角和推演时间')
        self.follow.setChecked(panel._follow_host)
        self.follow.toggled.connect(panel.set_follow_host)
        session_layout.addWidget(self.follow)
        actions = QHBoxLayout()
        self.permission = QPushButton('授予编辑')
        self.permission.clicked.connect(self._set_role)
        self.remove = QPushButton('移出房间')
        self.remove.clicked.connect(self._kick)
        actions.addWidget(self.permission)
        actions.addWidget(self.remove)
        actions.addStretch()
        self.reconnect_button = QPushButton('重新连接')
        self.reconnect_button.clicked.connect(self.room.reconnect)
        actions.addWidget(self.reconnect_button)
        self.leave_button = QPushButton()
        self.leave_button.clicked.connect(self._leave)
        actions.addWidget(self.leave_button)
        self.return_button = QPushButton('返回战术板')
        self.return_button.setObjectName('roomPrimary')
        self.return_button.clicked.connect(self.hide)
        actions.addWidget(self.return_button)
        session_layout.addLayout(actions)
        self.member_list.currentItemChanged.connect(self._member_changed)
        self.feedback = QLabel()
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setObjectName('roomNotice')
        self.feedback.setWordWrap(True)
        self.feedback.hide()
        layout.addWidget(self.feedback)
        self.room.changed.connect(self.refresh)
        self.room.notice.connect(self.show_notice)
        self.refresh()

    def _setup_changed(self):
        host = self.tabs.currentIndex() == 1
        target = self.target.text().strip().casefold() if not host else ''
        relay_invite = target.startswith(('wows-relay://', 'wows-relay+ws://'))
        lan_invite = target.startswith('wows-lan://')
        invite = relay_invite or lan_invite
        if invite:
            with QSignalBlocker(self.network):
                self.network.setCurrentIndex(self.network.findData('relay' if relay_invite else 'lan'))
        self.network.setEnabled(not invite)
        relay = self.network.currentData() == 'relay'
        self.setup_form.setRowVisible(self.target, not host)
        self.target.setPlaceholderText('输入房间号，或粘贴完整邀请地址')
        self.setup_form.setRowVisible(self.relay_url, relay and not invite)
        has_target = invite or bool(target and '://' not in target)
        has_server = not relay or relay_invite or self.relay_url.text().strip()
        self.submit.setText('创建并共享当前战术板' if host else '加入房间')
        self.submit.setEnabled(bool(self.nickname.text().strip() and self.password.text()
                                    and has_server and (self.panel.document is not None if host else has_target))
                               and not self.room.busy)
        if self.room.mode == 'idle':
            if target and not has_target:
                hint = '邀请地址格式无法识别。请粘贴当前版本战术室复制的完整邀请，或输入房间号。'
            elif relay:
                if host:
                    hint = '设置房间密码。房间创建后，把房间号或完整邀请发给成员。'
                elif relay_invite:
                    hint = '将连接邀请中指定的中继服务器。输入房间密码即可加入。'
                else:
                    hint = '用房间号加入时，请与房主使用同一中继服务器。也可以粘贴完整邀请。'
            else:
                hint = ('同一局域网内的成员以只读身份加入，房主可以授予编辑权限。'
                        if host else '与房主连接同一局域网，输入房间号或完整邀请以及房间密码。')
            self.subtitle.setText(hint)

    def _start(self):
        if self.room.mode != 'idle' or not self.submit.isEnabled():
            return
        self.feedback.hide()
        if not self.panel.canvas.finish_path():
            return
        name, password = self.nickname.text().strip(), self.password.text()
        # Full invitations carry their own server address.
        options = {} if self.relay_url.isHidden() else {'relay_url': self.relay_url.text().strip()}
        if self.tabs.currentIndex() == 1:
            if self.panel.document:
                board = self.panel.document.snapshot()
                self.room.start_host(board, name, password, **options)
        else:
            self.room.join(self.target.text().strip(), name, password, **options)

    def refresh(self):
        active = self.room.mode != 'idle'
        self.pages.setCurrentIndex(int(active))
        if not active:
            self._setup_changed()
            return
        host = self.room.mode == 'host'
        self.follow.setVisible(not host)
        self.follow.setEnabled(self.room.connected)
        if self.room.connected:
            self.password.clear()
        network = '中央中继' if self.room.network == 'relay' else '局域网'
        if self.room.connected:
            status = '已连接'
        elif self.room.busy:
            status = '正在创建房间…' if host else '正在加入房间…'
        else:
            status = '连接已中断'
        self.subtitle.setText(f'{network} · {status}　我的权限　{_ROLES.get(self.room.role, "只读")}')
        self.pin.setText(self.room.room_code if self.room.connected and self.room.room_code else '—')
        self.copy.setEnabled(self.room.connected and not self.room.busy and bool(self.room.invite))
        leave_label = '关闭房间' if host else '离开房间'
        if self.room.busy:
            leave_label = '取消创建' if host else '取消加入'
        self.leave_button.setText(leave_label)
        self.reconnect_button.setVisible(not host and not self.room.connected and not self.room.busy)
        selected = self.member_list.currentItem()
        selected_id = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self.member_list.clear()
        self.member_title.setText(f'房间成员（{len(self.room.members)}）')
        for member in self.room.members:
            state = '' if member.get('online', True) else ' · 离线'
            item = QListWidgetItem(f"{member['name']}　·　{_ROLES.get(member['role'], '只读')}{state}")
            item.setData(Qt.ItemDataRole.UserRole, member['id'])
            self.member_list.addItem(item)
            if member['id'] == selected_id:
                self.member_list.setCurrentItem(item)
        for widget in (self.permission, self.remove):
            widget.setVisible(host)
        self._member_changed()

    def _selected_member(self):
        item = self.member_list.currentItem()
        if item and self.room.mode == 'host' and self.room.connected:
            key = item.data(Qt.ItemDataRole.UserRole)
            return next((m for m in self.room.members if m['id'] == key and m['role'] != 'host'), None)
        return None

    def _member_changed(self):
        member = self._selected_member()
        self.permission.setEnabled(bool(member))
        self.remove.setEnabled(bool(member))
        self.permission.setText('收回编辑' if member and member['role'] == 'editor' else '授予编辑')

    def _set_role(self):
        member = self._selected_member()
        if member:
            self.room.set_role(member['id'], 'viewer' if member['role'] == 'editor' else 'editor')

    def _kick(self):
        member = self._selected_member()
        if member:
            self.room.kick(member['id'])

    def _leave(self):
        if self.room.mode == 'host' and len(self.room.members) > 1:
            if QMessageBox.question(self, '关闭房间', '关闭后，所有成员将断开连接。现在关闭房间吗？',
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        self.feedback.hide()
        self.room.leave()

    def _copy_invite(self):
        if self.room.connected and not self.room.busy and self.room.invite:
            QApplication.clipboard().setText(self.room.invite)
            self.show_notice('邀请地址已复制。请将房间密码另行告知成员。')

    def show_notice(self, text):
        self.feedback.setText(text)
        self.feedback.setVisible(bool(text))
