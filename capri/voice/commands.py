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
BASE_COMMANDS: tuple[VoiceCommand, ...] = (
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
    VoiceCommand(
        "remind_default",
        ("напомни", "напомни отдохнуть"),
        "напомнить отдохнуть через время из настроек",
    ),
    VoiceCommand(
        "remind_5",
        ("напомни через пять минут",),
        "напомнить через 5 минут",
    ),
    VoiceCommand(
        "remind_10",
        ("напомни через десять минут",),
        "напомнить через 10 минут",
    ),
    VoiceCommand(
        "remind_20",
        ("напомни через двадцать минут",),
        "напомнить через 20 минут",
    ),
    VoiceCommand(
        "remind_30",
        ("напомни через тридцать минут",),
        "напомнить через 30 минут",
    ),
    VoiceCommand(
        "remind_60",
        ("напомни через час",),
        "напомнить через час",
    ),
    VoiceCommand(
        "remind_cancel",
        ("отмени напоминания", "убери напоминания"),
        "отменить все напоминания",
    ),
    VoiceCommand(
        "file_select",
        ("выбери файл", "открой файл"),
        "выбрать файл и показать данные",
    ),
    VoiceCommand(
        "file_info",
        ("покажи файл", "прочитай файл", "что за файл"),
        "показать метаданные файла",
    ),
    VoiceCommand(
        "file_delete",
        ("удали файл", "удалить файл", "сотри файл", "убери файл"),
        "удалить файл с подтверждением",
    ),
    VoiceCommand(
        "file_move",
        ("переместить файл", "перенеси файл", "перенести файл", "передвинь файл"),
        "переместить файл в другую папку",
    ),
    VoiceCommand(
        "file_rename",
        ("переименовать файл", "смени имя файла", "новое имя файла"),
        "переименовать файл",
    ),
    VoiceCommand(
        "file_copy",
        ("скопируй файл", "копировать файл"),
        "скопировать файл в другую папку",
    ),
    VoiceCommand(
        "file_create",
        ("создай файл", "создать файл", "новый файл"),
        "создать файл в рабочей папке",
    ),
    VoiceCommand(
        "file_workspace",
        ("рабочая папка", "открой рабочую папку", "открой папку", "покажи папку"),
        "открыть рабочую папку",
    ),
)

_PUNCT = re.compile(r"[^а-яa-z0-9]+")


def normalize(text: str) -> str:
    """Нижний регистр, ё→е, без пунктуации и лишних пробелов."""
    text = (text or "").lower().replace("ё", "е")
    return " ".join(_PUNCT.sub(" ", text).split())


# Как Vosk может расслышать латинские имена из конструкторов ярлыков.
# Сюда попадают только варианты, которые есть в словаре модели
# vosk-model-small-ru-0.22 (проверка — tools/test_voice.py). «гитхаб» и
# «дискорд» в словаре отсутствуют: их нельзя распознать в принципе, поэтому
# для GitHub и Discord команды переименованы в «открой код» и «открой чат».
EXTRA_LAUNCH_ALIASES: dict[str, tuple[str, ...]] = {
    "telegram": ("телеграм", "телега"),
    "youtube": ("ютуб",),
}


def _launch_aliases(key: str) -> list[str]:
    """Варианты фразы: полная команда и короткое имя без «открой»."""
    normalized = normalize(key)
    candidates = [normalized]
    for prefix in ("открой ", "откройте ", "запусти ", "включи "):
        if normalized.startswith(prefix):
            short = normalized[len(prefix):].strip()
            if short:
                candidates.append(short)
            for extra in EXTRA_LAUNCH_ALIASES.get(short, ()):
                candidates.append(extra)
                candidates.append(f"открой {extra}")
            break
    return candidates


def _launch_commands() -> tuple[VoiceCommand, ...]:
    """Команды «открой ...» из конструкторов сайтов и приложений.

    Таблицы ярлыков — обычные словари, поэтому новый сайт или программа
    автоматически получает голосовой алиас. Конфликты с базовыми командами
    разрешаются в пользу базовых: «включи звук» остаётся командой звука.
    """
    try:
        from tools.app_shortcuts import APPS
        from tools.browser_shortcuts import SITES
    except Exception:  # noqa: BLE001 - без ярлыков голос всё равно работает
        return ()

    taken: set[str] = set()
    for command in BASE_COMMANDS:
        taken.update(normalize(alias) for alias in command.aliases)

    result: list[VoiceCommand] = []
    for table, prefix, kind in (
        (SITES, "launch_site", "сайт"),
        (APPS, "launch_app", "приложение"),
    ):
        for key in sorted(table):
            aliases: list[str] = []
            for candidate in _launch_aliases(key):
                if not candidate or candidate in taken or candidate in aliases:
                    continue
                aliases.append(candidate)
                taken.add(candidate)
            if aliases:
                result.append(
                    VoiceCommand(
                        f"{prefix}:{key}",
                        tuple(aliases),
                        f"открыть {kind}: {key}",
                    )
                )
    return tuple(result)


COMMANDS: tuple[VoiceCommand, ...] = BASE_COMMANDS + _launch_commands()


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
