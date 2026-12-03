"""Route native Qt control activations to tactile desktop audio."""
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QAbstractButton, QDialogButtonBox, QTabBar
from shiboken6 import isValid


_CONFIRM_ROLES = {
    QDialogButtonBox.ButtonRole.AcceptRole, QDialogButtonBox.ButtonRole.ApplyRole,
    QDialogButtonBox.ButtonRole.YesRole, QDialogButtonBox.ButtonRole.DestructiveRole,
}
_CANCEL_ROLES = {QDialogButtonBox.ButtonRole.RejectRole, QDialogButtonBox.ButtonRole.NoRole}
_TAB_KEYS = {Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
             Qt.Key.Key_Home, Qt.Key.Key_End}


class NativeClickFeedback(QObject):
    def __init__(self, window, sound):
        super().__init__(window)
        self.window = window
        self.sound = sound
        QApplication.instance().installEventFilter(self)

    def _owns(self, widget):
        while widget is not None:
            if widget.inherits('QWebEngineView'):
                return False
            if widget is self.window:
                return True
            widget = widget.parentWidget()
        return False

    @staticmethod
    def _cue(button):
        box = button.parentWidget()
        if isinstance(box, QDialogButtonBox):
            role = box.buttonRole(button)
            if role in _CONFIRM_ROLES:
                return 'confirm'
            if role in _CANCEL_ROLES:
                return 'cancel'
        return 'navigate'

    def _button_activated(self, button):
        if isValid(button) and not button.property('explicitSoundPreview'):
            self.sound.play(self._cue(button))

    def _tab_activated(self, bar, index):
        if isValid(bar) and index >= 0 and bar.isTabEnabled(index):
            self.sound.play('navigate')

    def _tab_key_finished(self, bar, previous):
        if isValid(bar) and bar.currentIndex() != previous:
            self._tab_activated(bar, bar.currentIndex())

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Show and isinstance(watched, (QAbstractButton, QTabBar)):
            if self._owns(watched) and not watched.property('_nativeClickFeedback'):
                watched.setProperty('_nativeClickFeedback', True)
                if isinstance(watched, QAbstractButton):
                    watched.clicked.connect(lambda _checked=False, button=watched: self._button_activated(button))
                else:
                    watched.tabBarClicked.connect(lambda index, bar=watched: self._tab_activated(bar, index))
        elif (event.type() == QEvent.Type.KeyPress and isinstance(watched, QTabBar)
              and event.key() in _TAB_KEYS and watched.property('_nativeClickFeedback') and self._owns(watched)):
            previous = watched.currentIndex()
            QTimer.singleShot(0, self, lambda bar=watched: self._tab_key_finished(bar, previous))
        return False
