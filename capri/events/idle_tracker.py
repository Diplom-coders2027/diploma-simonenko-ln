"""Отслеживание бездействия пользователя.

На Windows используется системный GetLastInputInfo (мышь + клавиатура),
поэтому Капри засыпает, даже если пользователь не трогал именно её.
На других ОС — fallback на время последнего взаимодействия с приложением.

Пробуждение определяется не только по «idle <= 2 c»: опрос раз в 10 секунд
мог пропустить короткое движение мыши, и тогда она спала бы вечно.
Сравниваем текущий idle с предыдущим — если он резко упал, была активность.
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
        self._last_idle = 0.0
        self._primed = False
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.poll * 1000))
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()

    def notify_activity(self) -> None:
        self._last_activity = time.time()
        self._last_idle = 0.0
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
            self._last_idle = idle
            self._was_idle = idle >= self.threshold
            return

        activity_happened = idle + 1.0 < self._last_idle
        self._last_idle = idle

        if idle >= self.threshold:
            if not self._was_idle:
                self._was_idle = True
                self.idled.emit(idle)
        elif self._was_idle and (activity_happened or idle <= 2.0):
            self._was_idle = False
            self.active.emit(idle)
