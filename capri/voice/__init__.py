"""Локальные голосовые команды Капри.

Модуль намеренно не содержит генеративного ИИ: Vosk только превращает
короткую фразу в текст, а решение принимает обычная таблица алиасов из
``commands.py``.
"""
from __future__ import annotations

from voice.commands import COMMANDS, VoiceCommand, grammar, match_command, normalize

__all__ = [
    "COMMANDS",
    "VoiceCommand",
    "grammar",
    "match_command",
    "normalize",
]
