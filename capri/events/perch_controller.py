"""Слежение за активным окном и посадка Капри на его верхнюю кромку.

Геометрия повторяет cross/Pet.cs:

* бедро (hip) садится на верхнюю видимую кромку окна;
* по ширине окна разрешены 21%..69% (PerchLeft..PerchRight);
* Капри разворачивается к центру экрана;
* если кромка слишком близко к верху экрана, окно прижимается так, чтобы
  голова осталась видимой (в C# такие кромки просто пропускаются);
* развёрнутые и полноэкранные окна пропускаются: видимой кромки у них нет,
  и Капри «висела» бы посреди контента.

Win32 отдаёт физические пиксели, Qt — логические, поэтому прямоугольник
переводится через геометрию конкретного QScreen.
"""
from __future__ import annotations

import time
from typing import Optional

from PyQt6.QtCore import QObject, QPoint, QRect, QTimer
from PyQt6.QtGui import QGuiApplication

from events.window_metadata import get_active_window_rect, get_taskbar_rects

PERCH_LEFT = 0.21
PERCH_RIGHT = 0.69
OWN_WINDOW_GRACE = 12.0
TASKBAR_REFRESH = 2.0
TASKBAR_SAY_GAP = 120.0


def physical_to_logical(rect: dict) -> Optional[tuple[QRect, QRect]]:
    """(окно в логических координатах, геометрия экрана) или None."""
    left = int(rect.get("left", 0))
    top = int(rect.get("top", 0))
    width = int(rect.get("width", 0))
    height = int(rect.get("height", 0))
    if width <= 0 or height <= 0:
        return None

    probe_x = left + width // 2
    probe_y = top + height // 2
    fallback = None
    for screen in QGuiApplication.screens():
        dpr = screen.devicePixelRatio() or 1.0
        geo = screen.geometry()
        phy = QRect(
            int(round(geo.x() * dpr)),
            int(round(geo.y() * dpr)),
            int(round(geo.width() * dpr)),
            int(round(geo.height() * dpr)),
        )
        logical = QRect(
            geo.x() + int(round((left - phy.x()) / dpr)),
            geo.y() + int(round((top - phy.y()) / dpr)),
            int(round(width / dpr)),
            int(round(height / dpr)),
        )
        if phy.contains(QPoint(probe_x, probe_y)):
            return logical, geo
        if fallback is None:
            fallback = (logical, geo)
    return fallback


def usable_taskbar(rect: QRect, screen: QRect) -> bool:
    """Годится ли панель задач как кромка для посадки.

    Только нижняя горизонтальная панель: у верхней и боковых кромка
    обращена не к рабочему столу, и Капри оказалась бы поверх самой панели.
    """
    if rect.width() <= 0 or rect.height() <= 0:
        return False
    if rect.width() < rect.height():
        return False
    # Автоскрытая панель уезжает за нижнюю границу экрана: садиться некуда.
    if rect.top() >= screen.bottom() - 8:
        return False
    return rect.center().y() > screen.center().y()


class PerchController(QObject):
    """Раз в 250 мс проверяет активное окно и двигает окно Капри."""

    def __init__(self, window, state, bus=None, interval_ms: int = 250, parent=None):
        super().__init__(parent)
        self.window = window
        self.state = state
        self.bus = bus
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)
        self._last_rect: Optional[QRect] = None
        self._last_screen: Optional[QRect] = None
        self._last_valid_at = 0.0
        self._last_hwnd: Optional[int] = None
        self._on_taskbar = False
        self._taskbar_cache: Optional[tuple[QRect, QRect]] = None
        self._taskbar_at = 0.0
        self._taskbar_said_at = 0.0

    def start(self) -> None:
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()

    def _forget_window(self) -> None:
        self._last_rect = None
        self._last_screen = None
        self._last_valid_at = 0.0

    def _taskbar_target(self, now: float) -> Optional[tuple[QRect, QRect]]:
        """Нижняя панель задач на экране Капри (или первая доступная)."""
        if now - self._taskbar_at < TASKBAR_REFRESH:
            return self._taskbar_cache
        self._taskbar_at = now
        self._taskbar_cache = None

        current = QGuiApplication.screenAt(self.window.frameGeometry().center())
        current_geo = current.geometry() if current is not None else None
        fallback = None
        for info in get_taskbar_rects():
            converted = physical_to_logical(info)
            if converted is None:
                continue
            rect, screen = converted
            if not usable_taskbar(rect, screen):
                continue
            if current_geo is not None and screen == current_geo:
                self._taskbar_cache = (rect, screen)
                return self._taskbar_cache
            if fallback is None:
                fallback = (rect, screen)
        self._taskbar_cache = fallback
        return self._taskbar_cache

    def _perch_taskbar(self, now: float) -> None:
        if not getattr(self.state, "taskbar_fallback", True):
            # Fallback выключен в настройках: лучше слезть, чем висеть над
            # контентом или занимать панель задач.
            if self.window.perched:
                self.window.detach_perch()
            self._on_taskbar = False
            self._forget_window()
            return

        target = self._taskbar_target(now)
        if target is None:
            # Панели нет: не оставляем Капри висеть над контентом.
            if self.window.perched:
                self.window.detach_perch()
            self._on_taskbar = False
            self._forget_window()
            return

        rect, screen_rect = target
        self._forget_window()
        first_time = not self._on_taskbar
        self._on_taskbar = True
        # Сидим у правого края панели задач: берём 85..99 % ширины вместо
        # стандартного 21..69 %, чтобы не перекрывать кнопку «Пуск».
        rect = QRect(
            int(rect.left() + rect.width() * 0.85),
            rect.top(),
            rect.width(),
            rect.height(),
        )
        self.window.perch_to(rect, screen_rect)
        if first_time and now - self._taskbar_said_at >= TASKBAR_SAY_GAP:
            self._taskbar_said_at = now
            if self.bus is not None:
                self.bus.emit("say", "perch_taskbar")

    def _tick(self) -> None:
        if not self.state.perch_enabled or self.window.dragging:
            return
        if not self.window.isVisible():
            return

        info = get_active_window_rect()
        now = time.monotonic()

        if info and info.get("fullscreen"):
            # Полноэкранные игры/видео: не мешаем и на панель не лезем.
            if self.window.perched:
                self.window.detach_perch()
            self._on_taskbar = False
            self._forget_window()
            return

        if info and info.get("own"):
            # Меню/клик по самой Капри: держим последнее окно, иначе она
            # спрыгнула бы при каждом клике по ней.
            if self._last_rect is not None and now - self._last_valid_at < OWN_WINDOW_GRACE:
                self._on_taskbar = False
                self.window.perch_to(self._last_rect, self._last_screen)
                return
            self._perch_taskbar(now)
            return

        if info and not info.get("maximized"):
            if info.get("width", 0) >= 220 and info.get("height", 0) >= 140:
                converted = physical_to_logical(info)
                if converted is not None:
                    rect, screen_rect = converted
                    if rect.width() >= 220 and rect.height() >= 140:
                        self._last_rect = rect
                        self._last_screen = screen_rect
                        self._last_valid_at = now
                        self._last_hwnd = info.get("hwnd")
                        self._on_taskbar = False
                        self.window.perch_to(rect, screen_rect)
                        return

        # Нет подходящего окна (рабочий стол, панель задач, maximized,
        # слишком маленькое окно) — садимся на панель задач.
        self._perch_taskbar(now)
