"""Вкладка настроек «Файлы» — управление заблокированными путями.

Встраивается в SettingsDialog как отдельная группа.
"""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from core.state import CapriState


class FileSettingsWidget(QWidget):
    """Группа «Файлы»: список заблокированных путей + кнопки добавить/удалить.

    Значения вынимаются через `blocked_paths()`.
    """

    def __init__(self, state: "CapriState", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._init_ui(state)

    def _init_ui(self, state: "CapriState") -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        box = QGroupBox("Файлы — заблокированные папки и файлы")
        layout = QVBoxLayout(box)

        hint = QLabel(
            "Капри не будет смотреть на перетащенные файлы из этих папок.\n"
            "Системные папки (Windows, Program Files) защищены всегда."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: rgba(246,236,255,160); font-size: 11px;")
        layout.addWidget(hint)

        self._list = QListWidget()
        self._list.setMinimumHeight(100)
        for p in (state.file_blocked_paths or []):
            self._add_item(p)
        layout.addWidget(self._list)

        btn_row = QHBoxLayout()

        btn_add_dir = QPushButton("+ Папка…")
        btn_add_dir.clicked.connect(self._browse_dir)
        btn_row.addWidget(btn_add_dir)

        btn_add_file = QPushButton("+ Файл…")
        btn_add_file.clicked.connect(self._browse_file)
        btn_row.addWidget(btn_add_file)

        btn_remove = QPushButton("✕ Удалить")
        btn_remove.clicked.connect(self._remove_selected)
        btn_row.addWidget(btn_remove)

        layout.addLayout(btn_row)
        root.addWidget(box)

    # --- helpers ------------------------------------------------------

    def _add_item(self, path: str) -> None:
        path = os.path.normpath(path)
        # Не добавлять дубликаты
        for i in range(self._list.count()):
            if self._list.item(i).text() == path:
                return
        item = QListWidgetItem(path)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self._list.addItem(item)

    def _browse_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Выберите папку для блокировки",
            os.path.expanduser("~"),
        )
        if path:
            self._add_item(path)

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите файл для блокировки",
            os.path.expanduser("~"),
            "Все файлы (*)",
        )
        if path:
            self._add_item(path)

    def _remove_selected(self) -> None:
        for item in self._list.selectedItems():
            self._list.takeItem(self._list.row(item))

    # --- публичный API ------------------------------------------------

    def blocked_paths(self) -> list[str]:
        """Текущий список заблокированных путей."""
        return [
            self._list.item(i).text()
            for i in range(self._list.count())
        ]
