"""Поиск локальной модели Vosk и проверка зависимостей.

Голосовой ввод работает только на русском: используется модель
``vosk-model-small-ru-0.22`` и грамматика из русских алиасов. Английский и
другие языки не поддерживаются принципиально.
"""
from __future__ import annotations

import importlib.util
import os
import re
from typing import Optional

from core import paths

MODEL_DIR_NAME = "vosk-model-small-ru-0.22"
# Голосовой ввод пока поддерживает только русский язык.
SUPPORTED_LANGUAGE = "ru"

# lite-сборка собирается без Qt Multimedia, vosk и модели: голоса в ней нет.
NO_MULTIMEDIA = (
    "Голосовых команд нет в этой сборке — это lite-версия для флешки. "
    "Полная собирается командой build.bat."
)

# Коды языков, которые встречаются в именах моделей Vosk:
# vosk-model-small-ru-0.22, vosk-model-small-en-us-0.15 и т.п.
_LANGUAGE_RE = re.compile(
    r"(?:^|[-_])"
    r"(ru|en|de|fr|es|it|pt|nl|pl|uk|tr|cn|ja|ko|hi|fa|vi|ar|cs|ca)"
    r"(?:[-_]|$)"
)


def vosk_available() -> bool:
    return importlib.util.find_spec("vosk") is not None


def model_language(path: str) -> Optional[str]:
    """Код языка из имени папки модели или None, если его там нет."""
    name = os.path.basename(os.path.abspath(path)).lower()
    match = _LANGUAGE_RE.search(name)
    return match.group(1) if match else None


def is_russian_model(path: str) -> bool:
    """True, если модель русская (или язык в имени не указан).

    Модели с явным чужим кодом (en, de, fr, ...) отклоняются: движок и
    грамматика рассчитаны только на русскую речь.
    """
    language = model_language(path)
    return language is None or language == SUPPORTED_LANGUAGE


def _looks_like_model(path: str) -> bool:
    return (
        os.path.isfile(os.path.join(path, "am", "final.mdl"))
        or os.path.isfile(os.path.join(path, "conf", "model.conf"))
        or os.path.isfile(os.path.join(path, "graph", "HCLr.fst"))
    )


def find_model(voice_dir: str) -> Optional[str]:
    """Найти русскую модель: env CAPRI_VOSK_MODEL, затем assets/voice.

    Модели с чужим языком в имени (en, de, fr, …) пропускаются, даже если
    путь задан явно: голосовой ввод пока только на русском.
    """
    candidates: list[str] = []
    env = os.environ.get("CAPRI_VOSK_MODEL")
    if env:
        candidates.append(env)
    candidates.append(os.path.join(voice_dir, MODEL_DIR_NAME))
    if os.path.isdir(voice_dir):
        for entry in sorted(os.listdir(voice_dir)):
            if entry.startswith("vosk-model"):
                candidates.append(os.path.join(voice_dir, entry))

    seen: set[str] = set()
    for candidate in candidates:
        path = os.path.abspath(candidate)
        if path in seen:
            continue
        seen.add(path)
        if not is_russian_model(path):
            continue
        if os.path.isdir(path) and _looks_like_model(path):
            return path
    return None


def setup_hint() -> str:
    if paths.FROZEN:
        # В собранном exe доустановить ничего нельзя — только пересобрать.
        return (
            "Голос не настроен: в этой сборке не хватает vosk или русской модели. "
            "Пересоберите полной командой: build.bat"
        )
    return (
        "Голос не настроен: нужен пакет vosk и русская модель "
        "(голосовой ввод пока только на русском). Выполните: "
        "pip install -r requirements-voice.txt, затем "
        "python tools/setup_voice.py"
    )
