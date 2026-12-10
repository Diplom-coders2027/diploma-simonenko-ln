"""Отслеживание бездействия пользователя (QTimer в GUI-потоке).

Использует системный GetLastInputInfo на Windows (через window_metadata),
на других платформах — fallback на время последнего взаимодействия с
приложением.
"""
from __future__ import annotations

import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from events.window_metadata import get_system_idle_seconds


class IdleTracker(QObject):
    idled = pyqtSignal(float)
    active = pyqtSignal(float)

    def __init__(
        self,
        callback,
        threshold: float = 180.0,
        poll: float = 5.0,
        parent=None,
    ):
        super().__init__(parent)
        self.callback = callback
        self.threshold = max(10.0, float(threshold))
        self.poll = max(1.0, float(poll))
        self._running = False
        self._last_activity = 0.0
        self._was_idle = False
        self._primed = False
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.poll * 1000))
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._running = True
        # На не-Windows системный idle недоступен, поэтому отсчёт ведём
        # от запуска, а не от нуля эпохи (иначе мгновенно сработает sleep).
        self._last_activity = time.time()
        self._primed = False
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._running = False
        self._timer.stop()

    def notify_activity(self) -> None:
        self._last_activity = time.time()

    def _tick(self) -> None:
        if not self._running:
            return
        idle = get_system_idle_seconds()
        if idle is None:
            idle = time.time() - self._last_activity

        if not self._primed:
            self._primed = True
            self._last_activity = time.time() - idle
            self._was_idle = idle >= self.threshold
            return

        if idle >= self.threshold:
            if not self._was_idle:
                self._was_idle = True
                self.idled.emit(idle)
                if self.callback is not None:
                    self.callback(idle)
        elif self._was_idle:
            self._was_idle = False
            self.active.emit(idle)
