"""Полноэкранный глитч-оверлей: мешает пользователю при плохом настроении.

Окно прозрачно для мыши (WA_TransparentForMouseEvents), не крадёт фокус,
рисует случайные полосы/шум поверх всего экрана на 300-700 мс, затем
прячется. Запускается по таймеру, пока ``active`` == True.
"""
from __future__ import annotations

import random

from PyQt6.QtCore import QRect, QTimer, Qt
from PyQt6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QWidget

# Неоновые цвета для полос
_GLITCH_COLORS = [
    QColor(255, 42, 109, 100),   # neon pink
    QColor(0, 255, 196, 90),     # cyan
    QColor(120, 255, 0, 80),     # green
    QColor(255, 0, 60, 70),      # red
    QColor(255, 200, 0, 60),     # yellow
    QColor(0, 180, 255, 85),     # blue
]

# Интервал между вспышками (мс) при плохом настроении
_FLASH_MIN_MS = 25_000
_FLASH_MAX_MS = 70_000

# Длительность одной вспышки
_FLASH_DURATION_MIN = 250
_FLASH_DURATION_MAX = 650


class GlitchOverlay(QWidget):
    """Прозрачный оверлей с глитч-полосами."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

        self._active = False
        self._bars: list[tuple[QRect, QColor]] = []

        # Таймер: когда показать следующую вспышку
        self._schedule_timer = QTimer(self)
        self._schedule_timer.setSingleShot(True)
        self._schedule_timer.timeout.connect(self._flash)

        # Таймер: когда убрать текущую вспышку
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._hide_flash)

        self.hide()

    # --- публичный API -------------------------------------------------

    @property
    def active(self) -> bool:
        return self._active

    def set_active(self, on: bool) -> None:
        """Включить/выключить серию глитч-вспышек."""
        on = bool(on)
        if on == self._active:
            return
        self._active = on
        if on:
            self._schedule_next()
        else:
            self._schedule_timer.stop()
            self._hide_timer.stop()
            self.hide()

    # --- внутренние методы ---------------------------------------------

    def _schedule_next(self) -> None:
        if not self._active:
            return
        delay = random.randint(_FLASH_MIN_MS, _FLASH_MAX_MS)
        self._schedule_timer.start(delay)

    def _flash(self) -> None:
        if not self._active:
            return
        # Определяем размер экрана
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            self._schedule_next()
            return
        geo = screen.geometry()
        self.setGeometry(geo)

        # Генерируем случайные полосы
        self._bars = []
        bar_count = random.randint(4, 14)
        for _ in range(bar_count):
            h = random.randint(2, max(3, geo.height() // 12))
            y = random.randint(0, geo.height() - h)
            # Некоторые полосы на всю ширину, некоторые — частично
            if random.random() < 0.6:
                x = 0
                w = geo.width()
            else:
                w = random.randint(geo.width() // 4, geo.width())
                x = random.randint(0, geo.width() - w)
            color = random.choice(_GLITCH_COLORS)
            self._bars.append((QRect(x, y, w, h), color))

        self.show()
        self.raise_()
        self.update()

        duration = random.randint(_FLASH_DURATION_MIN, _FLASH_DURATION_MAX)
        self._hide_timer.start(duration)

    def _hide_flash(self) -> None:
        self.hide()
        self._bars.clear()
        self._schedule_next()

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._bars:
            return
        painter = QPainter(self)
        painter.setPen(QPen(Qt.PenStyle.NoPen))
        for rect, color in self._bars:
            painter.setBrush(QBrush(color))
            painter.drawRect(rect)
        painter.end()
