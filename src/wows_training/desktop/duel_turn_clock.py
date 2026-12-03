"""Host-side turn timing. A reaction pauses the active player's clock."""
from PySide6.QtCore import QObject, QTimer, Qt


class DuelTurnClock(QObject):
    def __init__(self, expired, parent):
        super().__init__(parent)
        self._expired = expired
        self._timer = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._timeout)
        self._turn = self._phase = None
        self._remaining = {}

    def pause(self):
        if self._timer.isActive():
            self._remaining[self._phase] = max(0, self._timer.remainingTime())
            self._timer.stop()

    def sync(self, game, *, running=True):
        if game is None or not game.config.turn_seconds or game.phase not in ('main', 'reaction'):
            self.pause()
            self._turn = self._phase = None
            return
        turn = (game, game.active, game.turn_number)
        duration = 1000 * game.config.turn_seconds
        if self._turn != turn:
            self.pause()
            self._turn, self._phase = turn, None
            self._remaining = {'main': duration}
        if game.phase != self._phase:
            self.pause()
            self._phase = game.phase
            if self._phase == 'reaction':
                self._remaining['reaction'] = min(duration, 20_000)
        if not running:
            self.pause()
        elif not self._timer.isActive():
            self._timer.start(max(1, self._remaining[self._phase]))

    def annotate(self, view):
        if not view['config']['turn_seconds']:
            return view
        return dict(view, turn_remaining_ms=max(0, self._timer.remainingTime()) if self._timer.isActive() else None)

    def _timeout(self):
        if self._turn is not None:
            self._remaining[self._phase] = 0
            self._expired(self._turn[0])
