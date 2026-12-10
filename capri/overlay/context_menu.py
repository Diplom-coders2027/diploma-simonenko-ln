"""Контекстное меню Капри (ПКМ).

Меню собирается один раз из публичного API окна и само обновляет галочки
(``sync``): окно вызывает его после каждого изменения состояния, а перед
открытием меню синхронизируется само через ``aboutToShow``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtWidgets import QMenu

from colony import actions as colony_actions
from events.reminders import REMINDER_CHOICES

if TYPE_CHECKING:
    from overlay.window import CapriWindow


class CapriContextMenu(QMenu):
    """ПКМ по Капри: действия, которые не повесить на клик или колесо."""

    def __init__(self, window: "CapriWindow") -> None:
        super().__init__(window)
        self._window = window
        self._colony = None
        self.setStyleSheet(
            "QMenu { background: rgba(14,10,18,240); color: #f6ecff;"
            " border: 1px solid rgba(255,42,109,170); border-radius: 8px; padding: 4px; }"
            "QMenu::item { padding: 6px 24px; border-radius: 4px; }"
            "QMenu::item:selected { background: rgba(255,42,109,150); }"
            "QMenu::item:disabled { color: rgba(246,236,255,90); }"
        )

        talk = self.addAction("💬 Поговорить")
        talk.triggered.connect(window.greet)

        dance = self.addAction("🎵 Потанцевать")
        dance.triggered.connect(window.dance)

        self.act_sleep = self.addAction("😴 Спать")
        self.act_sleep.triggered.connect(window.toggle_sleep)

        self.act_perch = self.addAction("🪟 Сидеть на окнах")
        self.act_perch.setCheckable(True)
        self.act_perch.triggered.connect(window.set_perch_enabled)

        self.act_down = self.addAction("⬇️ Слезть с окна")
        self.act_down.triggered.connect(window.leave_perch)

        self.act_lie = self.addAction("🛋 Лечь")
        self.act_lie.triggered.connect(window.toggle_lie)

        remind_menu = self.addMenu("⏰ Напомнить")
        for minutes, title in REMINDER_CHOICES:
            action = remind_menu.addAction(title)
            action.triggered.connect(
                lambda _checked=False, value=minutes: window.reminder_requested.emit(value)
            )
        remind_menu.addSeparator()
        cancel_reminders = remind_menu.addAction("Отменить все напоминания")
        cancel_reminders.triggered.connect(
            lambda _checked=False: window.reminder_cancel_requested.emit()
        )

        self.addSeparator()

        listen = self.addAction("🎙️ Слушать команду")
        listen.triggered.connect(
            lambda _checked=False: window.voice_listen_requested.emit()
        )

        # Подменю колонии вставляется перед этим разделителем (см. add_colony).
        self._tools_anchor = self.addSeparator()

        settings = self.addAction("⚙️ Настройки")
        settings.triggered.connect(window.open_settings)

        self.addSeparator()

        quit_action = self.addAction("❌ Выход")
        quit_action.triggered.connect(window.quit_app)

        self.aboutToShow.connect(self.sync)

    def add_colony(self, colony) -> None:
        """Подменю «Колония». Вызывается из main.py, когда контроллер готов."""
        self._colony = colony
        colony_menu = QMenu("🦠 Колония", self)
        self.insertMenu(self._tools_anchor, colony_menu)
        self.act_spawn = colony_menu.addAction("🦠 Размножиться здесь…")
        self.act_spawn.triggered.connect(
            lambda _checked=False: colony_actions.pick_spawn_folder(self, colony)
        )
        self.act_recall = colony_menu.addAction("🧹 Собрать колонию")
        self.act_recall.triggered.connect(
            lambda _checked=False: colony_actions.confirm_recall(self, colony)
        )
        self.insertSeparator(self._tools_anchor)
        colony.changed.connect(lambda _count: self.sync())
        colony.busy_changed.connect(lambda _busy: self.sync())
        self.sync()

    def sync(self) -> None:
        """Галочки и доступность пунктов — по текущему состоянию окна."""
        self.act_perch.setChecked(bool(self._window.state.perch_enabled))
        self.act_down.setEnabled(self._window.perched)
        self.act_sleep.setText("☀️ Разбудить" if self._window.sleeping else "😴 Спать")
        if self._window.lying:
            self.act_lie.setText("🧍 Встать")
            self.act_lie.setEnabled(True)
        else:
            self.act_lie.setText("🛋 Лечь")
            self.act_lie.setEnabled(
                self._window.perched
                and not self._window.sleeping
                and bool(self._window.state.animation_enabled)
            )
        if self._colony is not None:
            count = len(self._colony.members)
            self.act_spawn.setText(colony_actions.spawn_label(self._colony))
            self.act_spawn.setEnabled(not self._colony.sterile and not self._colony.busy)
            self.act_recall.setText(colony_actions.recall_label(self._colony))
            self.act_recall.setEnabled(count > 0 and not self._colony.busy)
