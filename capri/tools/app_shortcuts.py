r"""Конструктор ярлыков приложений для Капри.

Файл можно собирать отдельно (как конструктор) или импортировать из Capri.
Список приложений здесь — шаблон: добавьте свои пути и команды, они
подхватятся автоматически.

Формат записи:

    APPS = {
        "команда для Капри": {
            "path": r"C:\Program Files\App\App.exe",
            "name": "Имя приложения",
            "args": [],  # опциональные аргументы командной строки
        },
    }

Имя команды — то, что Капри откроет при вызове из меню или по команде
(смотрите ``open_app``). Капри не парсит речь на лету: команда задаётся
явно из пользовательского файла или из кода.
"""
from __future__ import annotations

import os
import subprocess
from typing import Optional

# --- Шаблон приложений. Добавьте свои записи в этот словарь. ---------------
APPS: dict[str, dict[str, object]] = {
    "открой блокнот": {
        "path": "notepad.exe",
        "name": "Блокнот",
        "args": [],
    },
    "открой калькулятор": {
        "path": "calc.exe",
        "name": "Калькулятор",
        "args": [],
    },
    "открой проводник": {
        "path": "explorer.exe",
        "name": "Проводник",
        "args": [],
    },
    "открой telegram": {
        "path": r"%LOCALAPPDATA%\Telegram Desktop\Telegram.exe",
        "name": "Telegram",
        "args": [],
    },
    # «открой дискорд» не использовать: слова «дискорд» нет в словаре модели
    # Vosk, фраза не распознаётся вовсе.
    "открой чат": {
        "path": r"%LOCALAPPDATA%\Discord\app-*\Discord.exe",
        "name": "Discord",
        "args": [],
    },
}


def _expand_path(path: str) -> str:
    """Раскрывает переменные окружения и пользовательские папки."""
    expanded = os.path.expandvars(path)
    return os.path.expanduser(expanded)


def _resolve_glob(path: str) -> Optional[str]:
    """Если в пути есть звёздочка, берёт первое совпадение."""
    if "*" not in path:
        return path
    import glob

    matches = glob.glob(path)
    return matches[0] if matches else None


def list_apps() -> list[str]:
    """Возвращает доступные команды для открытия приложений."""
    return sorted(APPS.keys())


def open_app(command: str) -> Optional[str]:
    """Запускает приложение по команде из ``APPS``.

    Возвращает имя приложения или None, если команда неизвестна или путь не
    найден.
    """
    entry = APPS.get(command.strip().lower())
    if not entry:
        return None

    path = _resolve_glob(_expand_path(str(entry.get("path", ""))))
    if not path or not os.path.exists(path) and not _is_system_command(path):
        return None

    args = list(entry.get("args") or [])
    try:
        subprocess.Popen([path] + args, close_fds=True)
        return str(entry.get("name", path))
    except Exception:
        return None


def _is_system_command(path: str) -> bool:
    """Не существует файла, но это команда системы (notepad.exe и т.п.)."""
    import shutil

    return bool(shutil.which(path))


def open_app_by_name(name: str) -> bool:
    """Запускает приложение по частичному совпадению с именем."""
    needle = name.lower()
    for command, entry in APPS.items():
        if needle in str(entry.get("name", "")).lower():
            return open_app(command) is not None
    return False
