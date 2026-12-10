"""Отслеживание бездействия пользователя.

На Windows используется системный GetLastInputInfo (мышь + клавиатура),
поэтому Капри засыпает, даже если пользователь не трогал именно её.
На других ОС — fallback на время последнего взаимодействия с приложением.

Пробуждение определяется по падению системного idle ниже порога: если
пользователь вернулся, счётчик уменьшится, даже если короткое движение
мыши пришлось между опросами.

Простой идёт по трём ступеням. Бодрствуя, Капри ждёт половину порога сна
и тогда ложится (``drowsy``); на полном пороге засыпает (``idled``). Когда
пользователь возвращается, она просыпается (``active``), а если успела
только лечь — просто садится (``rested``).
"""
from __future__ import annotations

import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from events.window_metadata import get_system_idle_seconds

# Доля порога сна, после которой Капри ложится.
DROWSY_FRACTION = 0.5

AWAKE, DROWSY, ASLEEP = 0, 1, 2


class IdleTracker(QObject):
    drowsy = pyqtSignal(float)  # долго ждёт: пора лечь
    idled = pyqtSignal(float)
    active = pyqtSignal(float)
    rested = pyqtSignal(float)  # вернулся раньше, чем заснула: пора сесть

    def __init__(self, threshold: float = 180.0, poll: float = 5.0, parent=None):
        super().__init__(parent)
        self.threshold = max(10.0, float(threshold))
        self.poll = max(1.0, float(poll))
        self._last_activity = time.time()
        self._level = AWAKE
        self._primed = False
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.poll * 1000))
        self._timer.timeout.connect(self._tick)

    @property
    def drowsy_after(self) -> float:
        return self.threshold * DROWSY_FRACTION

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
        if self._level == ASLEEP:
            # Системный idle обновится только к следующему тику, а разбудить
            # Капри кликом нужно сразу.
            self._level = DROWSY
            self.active.emit(0.0)

    def _level_for(self, idle: float) -> int:
        if idle >= self.threshold:
            return ASLEEP
        return DROWSY if idle >= self.drowsy_after else AWAKE

    def _tick(self) -> None:
        idle = get_system_idle_seconds()
        if idle is None:
            idle = time.time() - self._last_activity
        level = self._level_for(idle)

        if not self._primed:
            # Первый замер не должен мгновенно усыплять Капри при запуске:
            # просто запоминаем, была ли система уже в простое.
            self._primed = True
            self._level = level
            return

        if level > self._level:
            if level == ASLEEP:
                # Перескочили обе ступени за один замер — ложиться уже незачем.
                self.idled.emit(idle)
            elif level == DROWSY:
                self.drowsy.emit(idle)
        elif level < self._level:
            # idle ниже порога бывает и после обычной активности, и после
            # повышения порога в настройках — в обоих случаях пора вставать.
            if self._level == ASLEEP:
                self.active.emit(idle)
            elif level == AWAKE:
                # Успела только лечь: будить нечего, достаточно сесть.
                self.rested.emit(idle)
        self._level = level
