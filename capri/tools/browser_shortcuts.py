"""Конструктор ярлыков вкладок браузера для Капри.

Файл можно собирать отдельно (как конструктор) или импортировать из Capri.
Список сайтов здесь — шаблон: добавьте свои URL и команды, они подхватятся
автоматически.

Формат записи:

    SITES = {
        "команда для Капри": {
            "url": "https://example.com",
            "name": "Человекочитаемое имя",
        },
    }

Имя команды — то, что Капри откроет при вызове из меню или по команде
(смотрите ``open_site``). Капри не парсит речь на лету: команда задаётся
явно из пользовательского файла или из кода.
"""
from __future__ import annotations

import os
import webbrowser
from typing import Optional

# --- Шаблон сайтов. Добавьте свои записи в этот словарь. -------------------
SITES: dict[str, dict[str, str]] = {
    # «открой гитхаб» не использовать: слова «гитхаб» нет в словаре модели
    # Vosk, и фраза распознаётся как «открой хабр» (открывался не тот сайт).
    "открой код": {
        "url": "https://github.com",
        "name": "GitHub",
    },
    "открой ютуб": {
        "url": "https://www.youtube.com",
        "name": "YouTube",
    },
    "открой хабр": {
        "url": "https://habr.com",
        "name": "Habr",
    },
    "открой музыку": {
        "url": "https://music.youtube.com",
        "name": "YouTube Music",
    },
}

# Браузер по умолчанию. Можно задать конкретный исполняемый файл через
# переменную окружения CAPRI_BROWSER_EXE, тогда откроется именно он.
DEFAULT_BROWSER_EXE = os.environ.get("CAPRI_BROWSER_EXE")


def list_sites() -> list[str]:
    """Возвращает доступные команды для открытия сайтов."""
    return sorted(SITES.keys())


def open_site(command: str) -> Optional[str]:
    """Открывает вкладку сайта по команде из ``SITES``.

    Возвращает имя сайта или None, если команда неизвестна.
    """
    entry = SITES.get(command.strip().lower())
    if not entry:
        return None
    url = entry["url"]
    name = entry.get("name", url)

    if DEFAULT_BROWSER_EXE and os.path.exists(DEFAULT_BROWSER_EXE):
        try:
            import subprocess

            subprocess.Popen([DEFAULT_BROWSER_EXE, url], close_fds=True)
            return name
        except Exception:
            pass

    try:
        webbrowser.open_new_tab(url)
    except Exception:
        try:
            webbrowser.open(url)
        except Exception:
            return None
    return name


def open_site_by_name(name_or_url: str) -> bool:
    """Открывает сайт по частичному совпадению с именем или URL."""
    needle = name_or_url.lower()
    for command, entry in SITES.items():
        if needle in entry.get("name", "").lower() or needle in entry.get("url", "").lower():
            return open_site(command) is not None
    return False
