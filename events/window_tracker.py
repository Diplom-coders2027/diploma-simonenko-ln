"""Отслеживание активного окна (polling в GUI-потоке).

Опрос идёт через ``QTimer`` в главном потоке, поэтому колбэк может безопасно
трогать виджеты. Отдельный ``threading.Thread`` здесь не нужен.
"""
from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QObject, QTimer

from events.window_metadata import get_active_window_metadata


class WindowTracker(QObject):
    def __init__(
        self,
        callback: Callable[[dict], None],
        interval: float = 2.0,
        parent=None,
    ):
        super().__init__(parent)
        self.callback = callback
        self.interval = max(0.5, float(interval))
        self._running = False
        self._last_title = None
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.interval * 1000))
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._running = True
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._running = False
        self._timer.stop()

    def _tick(self) -> None:
        if not self._running:
            return
        try:
            meta = get_active_window_metadata()
            title = meta.get("Заголовок", "")
            if title != self._last_title:
                self._last_title = title
                self.callback(meta)
        except Exception:
            pass
