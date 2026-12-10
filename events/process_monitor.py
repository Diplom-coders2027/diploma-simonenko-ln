"""Мониторинг процессов (лёгкий опрос в GUI-потоке).

Перенос с фонового ``threading.Thread`` на ``QTimer``: колбэк получает
список процессов в главном потоке и может безопасно трогать UI.
"""
from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import QObject, QTimer

from events.window_metadata import get_process_list


class ProcessMonitor(QObject):
    def __init__(
        self,
        callback: Callable[[list], None],
        interval: float = 10.0,
        watch_list: Optional[list] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.callback = callback
        self.interval = max(1.0, float(interval))
        self.watch_list = watch_list or []
        self._running = False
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
            procs = get_process_list(10)
            if self.watch_list:
                found = [
                    p
                    for p in procs
                    if any(
                        w.lower() in (p.get("name") or "").lower()
                        for w in self.watch_list
                    )
                ]
                if found:
                    self.callback(found)
            else:
                self.callback(procs)
        except Exception:
            pass
