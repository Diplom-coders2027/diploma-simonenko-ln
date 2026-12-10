"""Проверка глобального хоткея Windows без запуска Капри.

    python tools/test_hotkey.py          # только зарегистрировать и показать комбинацию
    python tools/test_hotkey.py --press  # ещё и синтетически нажать её

`--press` отправляет Ctrl/Alt/... в систему через keybd_event. Запускайте,
когда в фокусе нет важных приложений: нажатие глобальное.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import platform
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from voice.hotkey import GlobalHotkey

VK = {
    "Ctrl": 0x11,
    "Alt": 0x12,
    "Shift": 0x10,
}
KEYUP = 2


def parse_combo(label: str) -> tuple[list[int], int]:
    parts = label.split("+")
    modifiers = [VK[part] for part in parts[:-1]]
    key = ord(parts[-1].upper())
    return modifiers, key


def press_combo(label: str) -> None:
    user32 = ctypes.windll.user32
    modifiers, key = parse_combo(label)
    for code in modifiers:
        user32.keybd_event(code, 0, 0, 0)
    user32.keybd_event(key, 0, 0, 0)
    user32.keybd_event(key, 0, KEYUP, 0)
    for code in reversed(modifiers):
        user32.keybd_event(code, 0, KEYUP, 0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка глобального хоткея Capri")
    parser.add_argument("--press", action="store_true", help="синтетически нажать комбинацию")
    args = parser.parse_args()

    if platform.system() != "Windows":
        print("Проверка доступна только в Windows.")
        return 1

    app = QApplication([])
    hotkey = GlobalHotkey(app)
    if not hotkey.register():
        print("Не удалось зарегистрировать ни одну комбинацию.")
        return 1
    print("registered:", hotkey.combo)

    fired: list[bool] = []
    hotkey.activated.connect(lambda: fired.append(True))

    if args.press:
        QTimer.singleShot(400, lambda: press_combo(hotkey.combo or "Ctrl+Alt+C"))
    QTimer.singleShot(1800, app.quit)
    app.exec()
    hotkey.unregister()

    if args.press:
        print("fired:", len(fired))
        if fired != [True]:
            print("HOTKEY FAILED")
            return 1
    print("HOTKEY OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
