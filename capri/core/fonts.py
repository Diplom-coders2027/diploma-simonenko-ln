"""Загрузка шрифтов проекта.

Шрифты лежат в assets/fonts и регистрируются в Qt при старте. Без этого
CSS-свойство font-family не находит их, и пузырь рисуется системным шрифтом.
"""
from __future__ import annotations

import os
from typing import Dict, List

from PyQt6.QtGui import QFontDatabase

# Значения заполняются load_fonts(). Модуль импортируется целиком, поэтому
# окно читает актуальные имена через FONT_FAMILIES, а не через from-import.
FONT_FAMILIES: Dict[str, str] = {
    "ui": "Segoe UI",
    "mono": "Consolas",
}


def _pick(families: List[str], *needles: str) -> str:
    """Выбирает первое семейство, в имени которого есть одна из подстрок."""
    normalized = [(f, f.lower().replace(" ", "")) for f in families]
    for needle in needles:
        wanted = needle.lower().replace(" ", "")
        for family, low in normalized:
            if wanted in low:
                return family
    return families[0] if families else ""


def load_fonts(assets_dir: str) -> Dict[str, str]:
    """Регистрирует все .ttf/.otf из assets/fonts. Возвращает выбранные семьи."""
    fonts_dir = os.path.join(assets_dir, "fonts")
    families: List[str] = []
    if os.path.isdir(fonts_dir):
        for name in sorted(os.listdir(fonts_dir)):
            if not name.lower().endswith((".ttf", ".otf")):
                continue
            font_id = QFontDatabase.addApplicationFont(os.path.join(fonts_dir, name))
            if font_id >= 0:
                families.extend(QFontDatabase.applicationFontFamilies(font_id))

    # Убираем дубликаты, сохраняя порядок.
    families = list(dict.fromkeys(families))
    ui = _pick(families, "Barlow Semi Condensed", "Barlow") or "Segoe UI"
    mono = _pick(families, "Share Tech Mono", "Capri Mainframe", "Consolas") or "Consolas"
    FONT_FAMILIES["ui"] = ui
    FONT_FAMILIES["mono"] = mono
    return dict(FONT_FAMILIES)
