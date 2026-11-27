"""Отслеживание активного окна.

Опрос идёт в GUI-потоке через QTimer: метаданные окна — это несколько
Win32-вызовов плюс psutil, без блокирующих sleep. Так события не приходят
в GUI из фонового потока (Qt-виджеты не потокобезопасны).

Колбэк из старого API заменён сигналом ``changed``: подписчики получают
dict в потоке получателя.
"""
from __future__ import annotations

from PyQt6.QtCore import QObject, QTimer, pyqtSignal


class WindowTracker(QObject):
    changed = pyqtSignal(dict)

    def __init__(self, interval: float = 3.0, parent=None):
        super().__init__(parent)
        self.interval = max(0.5, float(interval))
        self._last_title = None
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.interval * 1000))
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        try:
            from events.window_metadata import get_active_window_metadata

            meta = get_active_window_metadata()
            title = meta.get("Заголовок", "")
            if title != self._last_title:
                self._last_title = title
                self.changed.emit(meta)
        except Exception:
            # Метаданные — вспомогательная функция: сбой не должен ронять
            # анимацию и перч.
            pass
