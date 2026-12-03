"""Compact, room-scoped chat beside the tactical map."""
from __future__ import annotations

from PySide6.QtCore import QDateTime, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextOption
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QTextEdit, QToolButton, QVBoxLayout

from .layered_panel import LayeredPanel
from .presentation_fonts import chinese_sans_families


_MAX_MESSAGES = 120
_ROLE_LABELS = {'host': '房主', 'editor': '编辑', 'viewer': '观看'}
_ROLE_COLORS = {'host': '#156F9F', 'editor': '#645392', 'viewer': '#496981'}

_STYLE = """
QLabel#roomChatTitle { color:#193B58; font-size:15px; font-weight:700; }
QLabel#roomChatStatus { color:#49657A; font-size:11px; }
QTextEdit#roomChatLog {
    border:1px solid #CDDCE8; border-radius:4px; color:#264255;
    background-color:rgba(231, 243, 251, 157); selection-background-color:#2B76A7;
}
QLineEdit#roomChatComposer {
    border:1px solid #A7C3D6; border-radius:3px; color:#193B58;
    background:#F9FCFF; padding:4px 6px;
}
QLineEdit#roomChatComposer:focus { border-color:#2477B3; background:#FFFFFF; }
QLineEdit#roomChatComposer:disabled { border-color:#CAD7DF; color:#607687; background:#EDF2F5; }
QToolButton#roomChatSend {
    border:1px solid #214F73; border-radius:3px; color:#FFFFFF; background:#285B83;
    padding:3px 7px; font-weight:600; text-align:center;
}
QToolButton#roomChatSend:hover { color:#FFFFFF; background:#32729D; border-color:#25699A; }
QToolButton#roomChatSend:pressed { background:#1C4A6E; }
QToolButton#roomChatSend:focus { border-color:#42BAE5; }
QToolButton#roomChatSend:disabled { border-color:#CAD7DF; color:#607687; background:#EDF2F5; }
"""


class _ChatTranscript(QTextEdit):
    def at_end(self):
        scroll = self.verticalScrollBar()
        return scroll.maximum() - scroll.value() <= 4

    def resizeEvent(self, event):
        follow = self.at_end()
        super().resizeEvent(event)
        if follow:
            scroll = self.verticalScrollBar()
            scroll.setValue(scroll.maximum())


class TacticalRoomChat(LayeredPanel):
    send_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent, cut=8)
        self.setObjectName('tacticalRoomChat')
        self.setAccessibleName('战术室聊天')
        faces = ', '.join(f'"{name}"' for name in dict.fromkeys(('Microsoft YaHei UI', *chinese_sans_families())))
        self.setStyleSheet(_STYLE + f'''QTextEdit#roomChatLog, QLineEdit#roomChatComposer,
            QToolButton#roomChatSend {{ font-family:{faces}; font-size:12px; }}''')
        self.setFixedWidth(206)
        self._connected = False
        shell = QVBoxLayout(self)
        shell.setContentsMargins(12, 10, 14, 15)
        shell.setSpacing(6)

        title = QLabel('战术室聊天', self)
        title.setObjectName('roomChatTitle')
        shell.addWidget(title)
        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self._signal_light = QFrame(self)
        self._signal_light.setFixedSize(6, 6)
        self._status = QLabel(self)
        self._status.setObjectName('roomChatStatus')
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        status_row.addWidget(self._signal_light)
        status_row.addWidget(self._status, 1)
        shell.addLayout(status_row)

        self.transcript = _ChatTranscript(self)
        self.transcript.setObjectName('roomChatLog')
        self.transcript.setAccessibleName('战术室消息记录')
        self.transcript.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.transcript.setReadOnly(True)
        self.transcript.setAcceptRichText(False)
        self.transcript.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.transcript.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.transcript.document().setDocumentMargin(6)
        self.transcript.document().setMaximumBlockCount(_MAX_MESSAGES)
        self.transcript.setPlaceholderText('暂无消息')
        shell.addWidget(self.transcript, 1)

        compose = QHBoxLayout()
        compose.setSpacing(5)
        self.composer = QLineEdit(self)
        self.composer.setObjectName('roomChatComposer')
        self.composer.setAccessibleName('输入战术室消息')
        self.composer.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.composer.setMaxLength(300)
        self.composer.setMinimumHeight(28)
        self.send_button = QToolButton(self)
        self.send_button.setObjectName('roomChatSend')
        self.send_button.setText('发送')
        self.send_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.send_button.setFixedSize(45, 28)
        self.send_button.setToolTip('发送消息 · Enter')
        compose.addWidget(self.composer, 1)
        compose.addWidget(self.send_button)
        shell.addLayout(compose)

        self.composer.textChanged.connect(self._refresh_send)
        self.composer.returnPressed.connect(self._send)
        self.send_button.clicked.connect(self._send)
        self.set_room(False)

    def set_room(self, connected: bool, label: str = ''):
        self._connected = connected
        status = label or ('已连接战术室' if connected else '未加入战术室')
        self._status.setText(self._status.fontMetrics().elidedText(status, Qt.TextElideMode.ElideRight, 163))
        self._status.setToolTip(status)
        ink = '#238A87' if connected else '#8A9BAB'
        self._signal_light.setStyleSheet(f'background-color:{ink}; border-radius:3px;')
        self.composer.setPlaceholderText('输入消息' if connected else '聊天未连接')
        self.composer.setEnabled(connected)
        self._refresh_send()

    def _refresh_send(self):
        self.send_button.setEnabled(self._connected and bool(self.composer.text().strip()))

    def _send(self):
        value = self.composer.text().strip()
        if self._connected and value:
            self.send_requested.emit(value)

    def message_sent(self):
        self.composer.clear()
        self.composer.setFocus(Qt.FocusReason.OtherFocusReason)

    def clear(self):
        self.transcript.clear()
        self.composer.clear()

    def set_history(self, entries):
        self.transcript.setUpdatesEnabled(False)
        try:
            self.transcript.clear()
            for message in entries:
                self.append_message(message)
        finally:
            self.transcript.setUpdatesEnabled(True)

    def append_message(self, message: dict):
        scroll = self.transcript.verticalScrollBar()
        at_end = self.transcript.at_end()
        anchor = self.transcript.cursorForPosition(QPoint(5, 0)) if not at_end else None
        anchor_y = self.transcript.cursorRect(anchor).top() if anchor is not None else 0

        cursor = QTextCursor(self.transcript.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        block = QTextBlockFormat()
        block.setTopMargin(6)
        block.setBottomMargin(5)
        if self.transcript.document().isEmpty():
            cursor.setBlockFormat(block)
        else:
            cursor.insertBlock(block, QTextCharFormat())

        role = message['role']
        sender = QTextCharFormat()
        sender.setForeground(QColor(_ROLE_COLORS.get(role, '#496981')))
        sender.setFontWeight(QFont.Weight.DemiBold)
        cursor.insertText(str(message['name']), sender)

        time = QDateTime.fromSecsSinceEpoch(int(message['time'])).toString('HH:mm')
        meta = QTextCharFormat()
        meta.setForeground(QColor('#556F86'))
        cursor.insertText(f'  ·  {_ROLE_LABELS.get(role, "成员")}  {time}\u2028', meta)

        body = QTextCharFormat()
        body.setForeground(QColor('#233F55'))
        cursor.insertText('\u2028'.join(message['text'].splitlines()), body)

        if at_end:
            scroll.setValue(scroll.maximum())
        elif anchor is not None:
            scroll.setValue(scroll.value() + self.transcript.cursorRect(anchor).top() - anchor_y)
