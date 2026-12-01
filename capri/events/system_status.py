"""Редкие реакции на состояние компьютера: батарея и загрузка CPU.

Никакого ИИ и сети: только системные счётчики. Проверки дешёвые и идут
раз в минуту. Если нужных API нет (или не установлен psutil), watcher
просто молчит — приложение не должно падать из-за необязательной фичи.
"""
from __future__ import annotations

import ctypes
import sys
import time
from typing import Optional, Tuple

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

BATTERY_LOW_PERCENT = 20
CPU_HIGH_PERCENT = 85
CPU_HIGH_STREAK = 2
POLL_SECONDS = 60
BATTERY_COOLDOWN = 45 * 60
CPU_COOLDOWN = 20 * 60


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


def battery_status() -> Optional[Tuple[int, bool]]:
    """(процент, подключено ли питание) или None, если батареи нет."""
    if sys.platform != "win32":
        try:
            import psutil

            battery = psutil.sensors_battery()
            if battery is None:
                return None
            return int(round(battery.percent)), bool(battery.power_plugged)
        except Exception:  # noqa: BLE001 - необязательная возможность
            return None

    try:
        status = _SystemPowerStatus()
        ok = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
        if not ok or status.BatteryLifePercent == 255:
            return None
        plugged = status.ACLineStatus == 1
        return int(status.BatteryLifePercent), plugged
    except Exception:  # noqa: BLE001
        return None


def cpu_percent() -> Optional[float]:
    """Текущая загрузка CPU в процентах или None без psutil."""
    try:
        import psutil

        return float(psutil.cpu_percent(interval=None))
    except Exception:  # noqa: BLE001
        return None


def should_warn_battery(percent: Optional[int], plugged: bool) -> bool:
    return percent is not None and not plugged and percent <= BATTERY_LOW_PERCENT


def should_warn_cpu(percent: Optional[float], streak: int) -> bool:
    return percent is not None and percent >= CPU_HIGH_PERCENT and streak >= CPU_HIGH_STREAK


class SystemStatusWatcher(QObject):
    """Раз в минуту проверяет батарею и CPU; шлёт редкие сигналы."""

    battery_low = pyqtSignal(int)
    cpu_hot = pyqtSignal(float)

    def __init__(self, state, poll_seconds: float = POLL_SECONDS, parent=None):
        super().__init__(parent)
        self.state = state
        self._enabled = bool(getattr(state, "system_reactions_enabled", True))
        self._cpu_streak = 0
        self._cpu_primed = False
        self._battery_said_at = float("-inf")
        self._cpu_said_at = float("-inf")
        self._timer = QTimer(self)
        self._timer.setInterval(max(10_000, int(poll_seconds * 1000)))
        self._timer.timeout.connect(self._tick)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.state.system_reactions_enabled = self._enabled
        if not self._enabled:
            self._timer.stop()
            self._cpu_streak = 0

    def start(self) -> None:
        if self._enabled:
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        if not self._enabled:
            return
        now = time.monotonic()

        percent, plugged = battery_status() or (None, False)
        if should_warn_battery(percent, plugged):
            if now - self._battery_said_at >= BATTERY_COOLDOWN:
                self._battery_said_at = now
                self.battery_low.emit(int(percent or 0))

        cpu = cpu_percent()
        if cpu is None:
            return
        if not self._cpu_primed:
            # Первый вызов psutil всегда возвращает 0.0 — пропускаем его.
            self._cpu_primed = True
            return
        self._cpu_streak = self._cpu_streak + 1 if cpu >= CPU_HIGH_PERCENT else 0
        if should_warn_cpu(cpu, self._cpu_streak):
            if now - self._cpu_said_at >= CPU_COOLDOWN:
                self._cpu_said_at = now
                self._cpu_streak = 0
                self.cpu_hot.emit(cpu)
