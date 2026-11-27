"""Общая логика случайных реплик и событий.

Никакого ИИ: интервал выбирается случайно, категория — по весам.
Планировщик живёт в GUI-потоке и использует ``QTimer``, поэтому может
безопасно спрашивать состояние окна (видимо, спит, идёт перетаскивание).

Отдельный базовый класс нужен, чтобы «болтовня» и «события» не дублировали
одну и ту же машинерию: таймер, пауза, проверка «можно говорить».
"""
from __future__ import annotations

import random
from typing import Any, Callable, Optional, Sequence, Tuple

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

# Иногда делаем длинную паузу, чтобы ритм не выглядел механическим.
LONG_PAUSE_CHANCE = 0.15


def next_delay(min_seconds: float, max_seconds: float, rng=random) -> float:
    """Случайная пауза в секундах; изредка — заметно длиннее."""
    if max_seconds < min_seconds:
        min_seconds, max_seconds = max_seconds, min_seconds
    delay = float(rng.uniform(min_seconds, max_seconds))
    if rng.random() < LONG_PAUSE_CHANCE:
        delay *= float(rng.uniform(1.5, 2.5))
    return delay


def weighted_pick(items: Sequence[Tuple[Any, float]], rng=random) -> Optional[Any]:
    """Выбирает элемент по весам. Нулевые и отрицательные веса игнорируются."""
    candidates = [(item, float(weight)) for item, weight in items if float(weight) > 0]
    if not candidates:
        return None
    total = sum(weight for _, weight in candidates)
    roll = float(rng.uniform(0.0, total))
    upto = 0.0
    for item, weight in candidates:
        upto += weight
        if roll <= upto:
            return item
    return candidates[-1][0]


class RandomScheduler(QObject):
    """Базовый планировщик: случайный интервал + проверка контекста."""

    enabled_changed = pyqtSignal(bool)

    def __init__(
        self,
        window,
        state,
        min_interval: float,
        max_interval: float,
        enabled_attr: str,
        rng=random,
        quiet_check: Optional[Callable[[], bool]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.window = window
        self.state = state
        self.min_interval = float(min_interval)
        self.max_interval = float(max_interval)
        self.enabled_attr = enabled_attr
        self._rng = rng
        self._quiet_check = quiet_check
        self._enabled = bool(getattr(state, enabled_attr, True))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def start(self) -> None:
        if self._enabled:
            self._schedule()

    def stop(self) -> None:
        self._timer.stop()

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        setattr(self.state, self.enabled_attr, enabled)
        if enabled:
            self._schedule()
        else:
            self._timer.stop()
        self.enabled_changed.emit(enabled)

    def _schedule(self) -> None:
        if not self._enabled:
            return
        delay = next_delay(self.min_interval, self.max_interval, self._rng)
        self._timer.start(max(1000, int(delay * 1000)))

    def _can_speak(self) -> bool:
        if not self._enabled:
            return False
        can_speak = getattr(self.window, "can_chatter", None)
        if callable(can_speak) and not can_speak():
            return False
        if self._quiet_check is not None:
            try:
                if self._quiet_check():
                    return False
            except Exception:
                # Ошибка проверки не должна ломать таймер: просто говорим.
                pass
        return True

    def _tick(self) -> None:
        try:
            if self._can_speak():
                self._fire()
        finally:
            self._schedule()

    def _fire(self) -> None:
        raise NotImplementedError
