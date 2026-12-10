"""Состояние Капри: анимация, настроение, позиция, размер, перч."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional

MIN_SIZE = 140
MAX_SIZE = 560

SIZE_NAMES = {
    140: "Tiny",
    170: "Small",
    200: "Small+",
    240: "Medium",
    280: "Medium+",
    320: "Large",
    380: "Large+",
    440: "Huge",
    500: "Huge+",
    560: "Giant",
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


# Поля, которые живут только в памяти: меняются каждый кадр (текущий клип,
# текст и срок пузыря) или при каждом вводе, и при старте всё равно не
# восстанавливаются. В сравнение «изменилось ли что-то на диске» не входят.
VOLATILE_FIELDS = frozenset(
    {"current_clip", "bubble_text", "bubble_until", "last_interaction"}
)

# Меняются сами по себе (настроение затухает по таймеру), поэтому фоновая
# запись их изменением не считает — на диск они попадают с явным сохранением
# и при выходе. Иначе простое приложение писало бы state.json каждую минуту.
BACKGROUND_SKIPPED_FIELDS = frozenset({"mood"})


def needs_save(view: dict, saved: Optional[dict], background: bool = False) -> bool:
    """Отличается ли *view* (см. ``CapriState.persistent``) от записанного *saved*.

    ``saved=None`` — файла ещё не писали. В фоновом режиме поля из
    ``BACKGROUND_SKIPPED_FIELDS`` не сравниваются.
    """
    if saved is None:
        return True
    if background:
        skipped = BACKGROUND_SKIPPED_FIELDS
        view = {key: value for key, value in view.items() if key not in skipped}
        saved = {key: value for key, value in saved.items() if key not in skipped}
    return view != saved


@dataclass
class CapriState:
    # Текущая анимация (логическое имя клипа)
    current_clip: str = "idle"
    # Направление: True = смотрит влево
    facing_left: bool = False
    # Размер персонажа в пикселях (высота спрайта до масштабирования)
    size: int = 240
    # Позиция окна (x, y), когда Капри не сидит на окне
    x: int = 100
    y: int = 100
    # Позиция уже была выбрана (а не дефолтные 100,100)
    placed: bool = False
    # Настроение 0..100
    mood: int = 70
    # Уровень энергии 0..100
    energy: int = 80
    # Время последнего взаимодействия (секунды с эпохи)
    last_interaction: float = 0.0
    # Включён ли звук
    sound_enabled: bool = True
    # Включена ли анимация
    animation_enabled: bool = True
    # Включены ли голосовые команды (микрофон работает только по хоткею)
    voice_enabled: bool = False
    # Случайные реплики и события (без ИИ, просто выбор из phrases.json)
    chatter_enabled: bool = True
    events_enabled: bool = True
    # Текущий диалоговый пузырь
    bubble_text: Optional[str] = None
    bubble_until: float = 0.0
    # Имя пользователя (для диалогов)
    user_name: str = "Лев"
    # Сидеть на верхней кромке активного окна
    perch_enabled: bool = True
    # Где по ширине окна сидеть: 0.21..0.69 (как PerchLeft..PerchRight в оригинале)
    perch_ratio: float = 0.45
    # Fallback на панель задач, если окно не подходит
    taskbar_fallback: bool = True
    # Засыпать через N секунд бездействия
    sleep_threshold: float = 180.0
    # Ложиться на кромку, когда до сна остаётся половина порога
    lie_down_enabled: bool = True
    # Напоминания и реакции на состояние системы
    reminders_enabled: bool = True
    reminder_minutes: int = 20
    system_reactions_enabled: bool = True
    # Файлы — пользовательский blacklist (список абсолютных путей)
    file_blocked_paths: list = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.file_blocked_paths is None:
            self.file_blocked_paths = []

    def to_dict(self) -> dict:
        return {
            "current_clip": self.current_clip,
            "facing_left": self.facing_left,
            "size": self.size,
            "x": self.x,
            "y": self.y,
            "placed": self.placed,
            "mood": self.mood,
            "energy": self.energy,
            "last_interaction": self.last_interaction,
            "sound_enabled": self.sound_enabled,
            "animation_enabled": self.animation_enabled,
            "voice_enabled": self.voice_enabled,
            "chatter_enabled": self.chatter_enabled,
            "events_enabled": self.events_enabled,
            "user_name": self.user_name,
            "perch_enabled": self.perch_enabled,
            "perch_ratio": self.perch_ratio,
            "taskbar_fallback": self.taskbar_fallback,
            "sleep_threshold": self.sleep_threshold,
            "lie_down_enabled": self.lie_down_enabled,
            "reminders_enabled": self.reminders_enabled,
            "reminder_minutes": self.reminder_minutes,
            "system_reactions_enabled": self.system_reactions_enabled,
            "file_blocked_paths": list(self.file_blocked_paths or []),
        }

    def persistent(self) -> dict:
        """То, что должно пережить перезапуск: ``to_dict`` без летучих полей."""
        return {
            key: value
            for key, value in self.to_dict().items()
            if key not in VOLATILE_FIELDS
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CapriState":
        s = cls()
        for key, value in (d or {}).items():
            if hasattr(s, key):
                setattr(s, key, value)
        s.size = int(_clamp(int(s.size), MIN_SIZE, MAX_SIZE))
        s.perch_ratio = float(_clamp(float(s.perch_ratio), 0.21, 0.69))
        s.sleep_threshold = float(_clamp(float(s.sleep_threshold), 30.0, 3600.0))
        s.lie_down_enabled = bool(s.lie_down_enabled)
        s.reminder_minutes = int(_clamp(int(s.reminder_minutes), 1, 1440))
        s.mood = int(_clamp(int(s.mood), 0, 100))
        s.energy = int(_clamp(int(s.energy), 0, 100))
        s.facing_left = bool(s.facing_left)
        s.perch_enabled = bool(s.perch_enabled)
        s.taskbar_fallback = bool(s.taskbar_fallback)
        s.sound_enabled = bool(s.sound_enabled)
        s.animation_enabled = bool(s.animation_enabled)
        s.voice_enabled = bool(s.voice_enabled)
        s.chatter_enabled = bool(s.chatter_enabled)
        s.events_enabled = bool(s.events_enabled)
        s.reminders_enabled = bool(s.reminders_enabled)
        s.system_reactions_enabled = bool(s.system_reactions_enabled)
        if not isinstance(s.file_blocked_paths, list):
            s.file_blocked_paths = []
        s.file_blocked_paths = [
            str(p) for p in s.file_blocked_paths if p
        ]
        return s

    def save(self, path: str) -> None:
        """Атомарная запись: не оставляет полусломанный state.json."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
        try:
            os.replace(tmp, path)
        except OSError:
            # На некоторых ФС replace может быть недоступен — пишем напрямую.
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
            try:
                os.remove(tmp)
            except OSError:
                pass

    @classmethod
    def load(cls, path: str) -> "CapriState":
        if not os.path.exists(path):
            return cls()
        try:
            with open(path, "r", encoding="utf-8") as f:
                return cls.from_dict(json.load(f))
        except Exception:
            return cls()
