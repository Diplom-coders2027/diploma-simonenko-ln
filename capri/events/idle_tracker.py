"""Отслеживание бездействия пользователя.

На Windows используется системный GetLastInputInfo (мышь + клавиатура),
поэтому Капри засыпает, даже если пользователь не трогал именно её.
На других ОС — fallback на время последнего взаимодействия с приложением.

Пробуждение определяется по падению системного idle ниже порога: если
пользователь вернулся, счётчик уменьшится, даже если короткое движение
мыши пришлось между опросами.
"""
from __future__ import annotations

import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from events.window_metadata import get_system_idle_seconds


class IdleTracker(QObject):
    idled = pyqtSignal(float)
    active = pyqtSignal(float)

    def __init__(self, threshold: float = 180.0, poll: float = 5.0, parent=None):
        super().__init__(parent)
        self.threshold = max(10.0, float(threshold))
        self.poll = max(1.0, float(poll))
        self._last_activity = time.time()
        self._was_idle = False
        self._primed = False
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.poll * 1000))
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()

    def set_threshold(self, threshold: float) -> None:
        """Новый порог из настроек. Следующий тик сам разбудит или усыпит."""
        self.threshold = max(10.0, float(threshold))

    def notify_activity(self) -> None:
        self._last_activity = time.time()
        if self._was_idle:
            self._was_idle = False
            self.active.emit(0.0)

    def _tick(self) -> None:
        idle = get_system_idle_seconds()
        if idle is None:
            idle = time.time() - self._last_activity

        if not self._primed:
            # Первый замер не должен мгновенно усыплять Капри при запуске:
            # просто запоминаем, была ли система уже в простое.
            self._primed = True
            self._was_idle = idle >= self.threshold
            return

        if idle >= self.threshold:
            if not self._was_idle:
                self._was_idle = True
                self.idled.emit(idle)
        elif self._was_idle:
            # idle ниже порога бывает и после обычной активности, и после
            # повышения порога в настройках — в обоих случаях пора вставать.
            self._was_idle = False
            self.active.emit(idle)
