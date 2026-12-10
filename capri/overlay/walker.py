"""Ходьба Капри по кромке: окно двигается плавно, аниматор показывает ``walk``.

Отделён от CapriWindow, чтобы движение можно было проверять пошагово
(``step``) без event loop.
"""
from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, QPoint, QPointF, QTimer

if TYPE_CHECKING:
    from overlay.window import CapriWindow

TICK_MS = 30
# Скорость — в «размерах Капри» в секунду: при 240 px это 240 px/с.
SPEED_PER_SIZE = 1.0
# Пузырь реплики переносим не чаще, чем раз в 100 мс.
BUBBLE_INTERVAL = 0.1
# Кадры walk, на которые ступня касается кромки: цикл из 12 кадров — два шага.
STEP_FRAMES = frozenset({0, 6})


def is_footstep(clip: str, index: int) -> bool:
    """Звучит ли шаг на этом кадре."""
    return clip == "walk" and index in STEP_FRAMES


class EdgeWalker(QObject):
    """Владеет движением окна, пока Капри идёт по кромке.

    ``retarget`` получает две точки: ``target`` — где стоять в позе ходьбы,
    ``seat`` — где сидеть. По высоте они различаются только у верхнего края
    экрана: идущая Капри выше, и бедро опускается ниже, чтобы не срезать голову.
    Высота меняется в один момент со сменой позы, сама ходьба — строго
    горизонтальная.
    """

    def __init__(self, window: "CapriWindow") -> None:
        super().__init__(window)
        self._window = window
        self._pos = QPointF()
        self._target = QPoint()
        self._seat = QPoint()
        self._walking = False
        self._last_bubble_at = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.step)

    @property
    def is_walking(self) -> bool:
        return self._walking

    def retarget(self, target: QPoint, seat: QPoint) -> None:
        """Новая цель; если Капри ещё не идёт — стартует."""
        self._target = QPoint(target)
        self._seat = QPoint(seat)
        if self._walking:
            return
        self._walking = True
        self._pos = QPointF(self._window.x(), target.y())
        self._window.move(self._pos.toPoint())
        self._window.play("walk")
        self._timer.start()

    def cancel(self) -> None:
        """Остановиться там, где стоит (перетаскивание, уход с кромки)."""
        self._timer.stop()
        self._walking = False

    def finish_now(self) -> None:
        """Мгновенно оказаться на месте посадки (сон посреди ходьбы)."""
        if not self._walking:
            return
        self.cancel()
        self._window.move(self._seat)
        self._window._place_bubble()
        # Клип walk зациклен: позу после остановки восстанавливает вызывающий контекст.
        self._window.play(self._window._context_clip(), restart=False)

    def step(self) -> bool:
        """Один шаг движения. Возвращает True, пока Капри идёт."""
        if not self._walking:
            return False
        length = max(1.0, SPEED_PER_SIZE * self._window.state.size * TICK_MS / 1000.0)
        dx = self._target.x() - self._pos.x()
        dy = self._target.y() - self._pos.y()
        distance = math.hypot(dx, dy)
        if distance <= length:
            self._arrive()
            return False
        scale = length / distance
        self._pos += QPointF(dx * scale, dy * scale)
        self._window.move(QPoint(round(self._pos.x()), round(self._pos.y())))
        now = time.monotonic()
        if now - self._last_bubble_at >= BUBBLE_INTERVAL:
            self._last_bubble_at = now
            self._window._place_bubble()
        return True

    def _arrive(self) -> None:
        self._timer.stop()
        self._walking = False
        self._window.move(self._seat)
        self._window._place_bubble()
        self._window.play("perch", restart=False)
