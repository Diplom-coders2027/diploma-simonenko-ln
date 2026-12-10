"""Действия колонии для меню: выбор папки и подтверждение сбора копий.

Диалоги вынесены сюда, чтобы контекстное меню Капри и трей не дублировали их.
Сама логика — в ColonyController; здесь только интерфейс.
"""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from colony.controller import ColonyController


def _plural(count: int, forms: tuple[str, str, str]) -> str:
    """Русская форма слова: 1 копию, 2 копии, 5 копий."""
    if count % 100 in (11, 12, 13, 14):
        return forms[2]
    if count % 10 == 1:
        return forms[0]
    if count % 10 in (2, 3, 4):
        return forms[1]
    return forms[2]


def spawn_label(colony: "ColonyController") -> str:
    if colony.sterile:
        return "Копия не размножается"
    if colony.busy:
        return "🦠 Копирую себя…"
    return "🦠 Размножиться здесь…"


def recall_label(colony: "ColonyController") -> str:
    count = len(colony.members)
    return f"🧹 Собрать колонию ({count})" if count else "🧹 Собрать колонию"


def pick_spawn_folder(parent, colony: "ColonyController") -> None:
    """Меню: выбрать папку профиля и появиться в ней копией."""
    from PyQt6.QtWidgets import QFileDialog

    folder = QFileDialog.getExistingDirectory(
        parent,
        "Где появиться копии Капри?",
        os.path.expanduser("~"),
    )
    if folder:
        colony.spawn(folder)


def confirm_recall(parent, colony: "ColonyController") -> None:
    """Меню: собрать колонию — удалить все зарегистрированные копии."""
    from PyQt6.QtWidgets import QMessageBox

    count = len(colony.members)
    if not count:
        return
    word = _plural(count, ("копию", "копии", "копий"))
    answer = QMessageBox.question(
        parent,
        "Собрать колонию",
        f"Удалить {count} {word} Капри с диска?\n\n"
        "Оригинал не пострадает. Отменить удаление будет нельзя.",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if answer == QMessageBox.StandardButton.Yes:
        colony.recall_all()
