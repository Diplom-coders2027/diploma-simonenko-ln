"""Глобальный хоткей Windows без сторонних библиотек.

RegisterHotKey работает, даже когда окно Капри не в фокусе. Если комбинация
занята другой программой, пробуем следующую; в трее всё равно остаётся
пункт «Слушать команду».
"""
from __future__ import annotations

import ctypes
import platform
from ctypes import wintypes
from typing import Optional

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, pyqtSignal

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

# (подпись, модификаторы, виртуальный код)
CANDIDATES = (
    ("Ctrl+Alt+C", MOD_CONTROL | MOD_ALT, 0x43),
    ("Ctrl+Alt+V", MOD_CONTROL | MOD_ALT, 0x56),
    ("Ctrl+Shift+C", MOD_CONTROL | MOD_SHIFT, 0x43),
)


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, callback):
        super().__init__()
        self._id = hotkey_id
        self._callback = callback

    def nativeEventFilter(self, eventType, message):  # noqa: N802 - Qt API
        try:
            name = bytes(eventType)
            if name not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                return False, 0
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and int(msg.wParam) == self._id:
                self._callback()
                return True, 0
        except Exception:
            pass
        return False, 0


class GlobalHotkey(QObject):
    activated = pyqtSignal()

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self._app = app
        self._id = 0xB001
        self._registered = False
        self._combo: Optional[str] = None
        self._filter = _HotkeyFilter(self._id, self.activated.emit)

    @property
    def combo(self) -> Optional[str]:
        return self._combo

    @property
    def is_registered(self) -> bool:
        return self._registered

    @property
    def is_supported(self) -> bool:
        return platform.system() == "Windows"

    def register(self) -> bool:
        if self._registered:
            return True
        if not self.is_supported:
            return False
        user32 = ctypes.windll.user32
        for label, modifiers, key in CANDIDATES:
            if user32.RegisterHotKey(None, self._id, modifiers | MOD_NOREPEAT, key):
                self._app.installNativeEventFilter(self._filter)
                self._registered = True
                self._combo = label
                return True
        return False

    def unregister(self) -> None:
        if not self._registered:
            return
        try:
            ctypes.windll.user32.UnregisterHotKey(None, self._id)
        except Exception:
            pass
        try:
            self._app.removeNativeEventFilter(self._filter)
        except Exception:
            pass
        self._registered = False
        self._combo = None
