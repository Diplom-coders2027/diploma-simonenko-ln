"""Контроллер настроения Капри.

Настроение меняется от взаимодействий (pet, greet, dance, file_drop) и
затухает со временем. Пороги:
    good    70-100
    neutral 31-69
    bad     0-30

При плохом настроении включаются глитч-эффекты на экране и саботаж
файлового дропа.
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

if TYPE_CHECKING:
    from core.state import CapriState


# Сколько очков настроения теряется за тик (1 тик = DECAY_INTERVAL_MS)
_DECAY_NORMAL = 1       # обычная потеря
_DECAY_FAST = 2         # если давно не взаимодействовали (>10 мин)
_IDLE_FAST_SECONDS = 600  # 10 минут без взаимодействия -> быстрый декей

DECAY_INTERVAL_MS = 90_000  # ~1.5 минуты между тиками декея

# Пороги
GOOD_THRESHOLD = 70
BAD_THRESHOLD = 30


def mood_level(value: int) -> str:
    """Возвращает 'good', 'neutral' или 'bad' по числовому значению."""
    if value >= GOOD_THRESHOLD:
        return "good"
    if value <= BAD_THRESHOLD:
        return "bad"
    return "neutral"


class MoodController(QObject):
    """Управляет числовым настроением (state.mood 0-100).

    Сигналы:
        mood_changed(int)  — при любом изменении значения.
        level_changed(str) — при переходе между good/neutral/bad.
    """

    mood_changed = pyqtSignal(int)
    level_changed = pyqtSignal(str)

    def __init__(self, state: "CapriState", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._state = state
        self._prev_level = mood_level(state.mood)

        self._decay_timer = QTimer(self)
        self._decay_timer.setInterval(DECAY_INTERVAL_MS)
        self._decay_timer.timeout.connect(self._tick)

    # --- публичный API -------------------------------------------------

    @property
    def value(self) -> int:
        return self._state.mood

    @property
    def level(self) -> str:
        return mood_level(self._state.mood)

    def start(self) -> None:
        self._decay_timer.start()

    def stop(self) -> None:
        self._decay_timer.stop()

    def interact(self, delta: int) -> None:
        """Изменить настроение на *delta* (может быть отрицательным)."""
        old = self._state.mood
        self._state.mood = max(0, min(100, old + int(delta)))
        self._state.last_interaction = time.time()
        if self._state.mood != old:
            self._emit(old)

    # --- внутренние методы ---------------------------------------------

    def _tick(self) -> None:
        """Один тик затухания настроения."""
        old = self._state.mood
        if old <= 0:
            return

        elapsed = time.time() - (self._state.last_interaction or 0)
        decay = _DECAY_FAST if elapsed > _IDLE_FAST_SECONDS else _DECAY_NORMAL
        self._state.mood = max(0, old - decay)
        if self._state.mood != old:
            self._emit(old)

    def _emit(self, old_value: int) -> None:
        new_value = self._state.mood
        self.mood_changed.emit(new_value)
        new_level = mood_level(new_value)
        if new_level != self._prev_level:
            self._prev_level = new_level
            self.level_changed.emit(new_level)
