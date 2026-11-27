"""Таблица голосовых команд: алиасы, нормализация, разбор фразы.

Никакой генерации: распознанный текст сравнивается с заранее написанными
фразами. Это делает поведение предсказуемым и удобным для курсовой.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class VoiceCommand:
    name: str
    aliases: tuple[str, ...]
    description: str


# Алиасы проверены на модели vosk-model-small-ru-0.22: слова, которых нет
# в её словаре (например, «станцуй»), сюда не попадают — иначе грамматика
# молча выбрасывает фразу.
COMMANDS: tuple[VoiceCommand, ...] = (
    VoiceCommand(
        "sleep",
        ("спать", "иди спать", "засни", "усни", "отдохни"),
        "уснуть",
    ),
    VoiceCommand(
        "wake",
        ("проснись", "вставай", "хватит спать", "открой глаза"),
        "проснуться",
    ),
    VoiceCommand(
        "perch_on",
        ("сядь на окно", "сидеть на окнах", "займи окно"),
        "сесть на активное окно",
    ),
    VoiceCommand(
        "perch_off",
        ("слезь", "слезай", "слезь с окна", "хватит сидеть"),
        "слезть с окна",
    ),
    VoiceCommand(
        "dance",
        ("танцуй", "потанцуй"),
        "потанцевать",
    ),
    VoiceCommand(
        "greet",
        ("поговори", "привет", "как дела"),
        "сказать реплику",
    ),
    VoiceCommand(
        "size_up",
        ("больше", "стань больше", "крупнее"),
        "увеличить масштаб",
    ),
    VoiceCommand(
        "size_down",
        ("меньше", "стань меньше", "мельче"),
        "уменьшить масштаб",
    ),
    VoiceCommand(
        "home",
        ("на место", "вернись", "домой"),
        "вернуться в центр экрана",
    ),
    VoiceCommand(
        "metadata",
        ("метаданные", "что за окно", "покажи метаданные", "информация об окне"),
        "показать данные активного окна",
    ),
    VoiceCommand(
        "sound_off",
        ("выключи звук", "тихо", "без звука"),
        "выключить звук",
    ),
    VoiceCommand(
        "sound_on",
        ("включи звук", "со звуком"),
        "включить звук",
    ),
    VoiceCommand(
        "pet",
        ("молодец", "хорошая"),
        "погладить",
    ),
)

_PUNCT = re.compile(r"[^а-яa-z0-9]+")


def normalize(text: str) -> str:
    """Нижний регистр, ё→е, без пунктуации и лишних пробелов."""
    text = (text or "").lower().replace("ё", "е")
    return " ".join(_PUNCT.sub(" ", text).split())


def _build_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for command in COMMANDS:
        for alias in command.aliases:
            key = normalize(alias)
            if not key:
                continue
            if key in index and index[key] != command.name:
                raise ValueError(f"Алиас «{alias}» принадлежит двум командам")
            index[key] = command.name
    return index


_ALIASES = _build_index()
# Длинные фразы проверяем первыми: «хватит спать» не должно стать «спать».
_ALIASES_BY_LENGTH = sorted(_ALIASES, key=lambda value: (len(value.split()), len(value)), reverse=True)


def grammar() -> list[str]:
    """Список фраз для грамматики Vosk."""
    return sorted(_ALIASES)


def match_command(text: str) -> Optional[str]:
    """Вернуть имя команды или None.

    Сначала точное совпадение, затем вхождение алиаса в фразу целиком
    («ну пожалуйста, танцуй»). Нечёткого сравнения нет специально:
    «включи звук» и «выключи звук» слишком похожи, чтобы угадывать.
    """
    normalized = normalize(text)
    if not normalized:
        return None
    if normalized in _ALIASES:
        return _ALIASES[normalized]
    padded = f" {normalized} "
    for alias in _ALIASES_BY_LENGTH:
        if f" {alias} " in padded:
            return _ALIASES[alias]
    return None


def describe() -> list[tuple[str, str]]:
    """Пары (команда, описание) для справки в UI/README."""
    return [(command.name, command.description) for command in COMMANDS]
