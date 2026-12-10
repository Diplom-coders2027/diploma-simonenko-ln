"""Локальные напоминания: обычные ``QTimer``, без сети и без ИИ.

Напоминание — это таймер с текстом. Пока приложение работает, менеджер
держит список активных таймеров и сообщает о срабатывании сигналом
``due``. Состояние таймеров не сохраняется между запусками: после
перезапуска Капри не должна молча выстреливать старыми напоминаниями.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

DEFAULT_REMINDER_TEXT = "Пора сделать паузу: разомнись, попей воды и посмотри вдаль."
MAX_MINUTES = 24 * 60

# Готовые фразы для голосовых команд и меню: минут -> текст.
REMINDER_PRESETS: Dict[int, str] = {
    5: "Пять минут прошло. Проверь, не пора ли переключиться.",
    10: "Десять минут. Короткая пауза не помешает.",
    20: DEFAULT_REMINDER_TEXT,
    30: "Полчаса. Встань, разомнись и дай глазам отдохнуть.",
    60: "Час прошёл. Самое время сделать перерыв.",
}

# Пункты меню «⏰ Напомнить» (в контекстном меню Капри и в трее):
# минуты -> заголовок. Ключи — те же, что в REMINDER_PRESETS.
REMINDER_TITLES: Dict[int, str] = {
    5: "Через 5 минут",
    10: "Через 10 минут",
    20: "Через 20 минут",
    30: "Через полчаса",
    60: "Через час",
}
REMINDER_CHOICES: Tuple[Tuple[int, str], ...] = tuple(sorted(REMINDER_TITLES.items()))


@dataclass
class _Reminder:
    id: int
    text: str
    minutes: int
    due_at: float
    timer: QTimer


def clamp_minutes(minutes: float) -> int:
    """Приводит минуты к разумному диапазону 1..1440."""
    try:
        value = int(round(float(minutes)))
    except (TypeError, ValueError):
        value = 20
    return max(1, min(MAX_MINUTES, value))


def preset_text(minutes: int) -> str:
    return REMINDER_PRESETS.get(clamp_minutes(minutes), DEFAULT_REMINDER_TEXT)


class ReminderManager(QObject):
    """Список активных напоминаний. Всё живёт в GUI-потоке."""

    due = pyqtSignal(str)
    added = pyqtSignal(int, int)      # (id, минут)
    cancelled = pyqtSignal(int)       # сколько отменено

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self._items: Dict[int, _Reminder] = {}
        self._next_id = 1

    @property
    def enabled(self) -> bool:
        return bool(getattr(self.state, "reminders_enabled", True))

    @property
    def pending(self) -> int:
        return len(self._items)

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self.state.reminders_enabled = enabled
        if not enabled:
            self.cancel_all()

    def add_minutes(self, minutes: float, text: Optional[str] = None) -> Optional[int]:
        """Ставит напоминание. Возвращает id или None, если они выключены."""
        if not self.enabled:
            return None
        minutes = clamp_minutes(minutes)
        text = (text or preset_text(minutes)).strip()
        if not text:
            text = DEFAULT_REMINDER_TEXT

        reminder_id = self._next_id
        self._next_id += 1

        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda rid=reminder_id: self._fire(rid))

        self._items[reminder_id] = _Reminder(
            id=reminder_id,
            text=text,
            minutes=minutes,
            due_at=time.monotonic() + minutes * 60.0,
            timer=timer,
        )
        timer.start(int(minutes * 60_000))
        self.added.emit(reminder_id, minutes)
        return reminder_id

    def cancel_all(self) -> int:
        """Отменяет все напоминания и возвращает их количество."""
        count = len(self._items)
        for item in self._items.values():
            item.timer.stop()
            item.timer.deleteLater()
        self._items.clear()
        if count:
            self.cancelled.emit(count)
        return count

    def cancel(self, reminder_id: int) -> bool:
        item = self._items.pop(int(reminder_id), None)
        if item is None:
            return False
        item.timer.stop()
        item.timer.deleteLater()
        self.cancelled.emit(1)
        return True

    def _fire(self, reminder_id: int) -> None:
        item = self._items.pop(reminder_id, None)
        if item is None:
            return
        item.timer.deleteLater()
        if not self.enabled:
            return
        self.due.emit(item.text)
