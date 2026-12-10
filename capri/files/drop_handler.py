"""Обработчик перетаскивания файлов на Капри.

Отделён от CapriWindow, чтобы не раздувать window.py.
Вызывается из dragEnterEvent / dropEvent.
"""
from __future__ import annotations

import os
import random
from typing import TYPE_CHECKING, Callable, Optional

from PyQt6.QtCore import QMimeData
from PyQt6.QtWidgets import QApplication

from files.manager import FileAccessError, FileManager

if TYPE_CHECKING:
    from core.state import CapriState


class FileDropHandler:
    """Принимает один файл или папку, возвращает текст реплики Капри.

    Args:
        state: CapriState (читает file_blocked_paths).
        say_fn: callback(category: str) — Капри говорит реплику.
        notice_fn: callback(text: str, ms: int) — уведомление без анимации.
        recycler: чем убирать файлы в корзину (см. FileManager); по умолчанию —
            системная корзина.
    """

    def __init__(
        self,
        state: "CapriState",
        say_fn: Callable[[str], None],
        notice_fn: Callable[[str, int], None],
        rng=None,
        recycler: object = None,
    ) -> None:
        self.state = state
        self._say = say_fn
        self._notice = notice_fn
        self._rng = rng or random
        self._recycler = recycler
        self._manager = self._make_manager()
        self.last_path: Optional[str] = None

    def _make_manager(self) -> FileManager:
        return FileManager(
            workspace=os.path.expanduser("~"),
            blocked_paths=list(self.state.file_blocked_paths or []),
            recycler=self._recycler,
        )

    @property
    def manager(self) -> FileManager:
        return self._manager

    def refresh_blocked(self) -> None:
        """Вызвать после изменения file_blocked_paths в настройках."""
        self._manager.set_blocked_paths(list(self.state.file_blocked_paths or []))

    def check_mood_sabotage(self) -> bool:
        """Если настроение плохое (mood ≤ 30), Капри может отказаться от работы с файлом."""
        mood = getattr(self.state, "mood", 70)
        if mood <= 30:
            refuse_chance = 0.6 if mood <= 15 else 0.4
            if self._rng.random() < refuse_chance:
                self._say("file_bad_mood")
                self._notice("😤 Отстань со своими файлами! Я не твоя ручная утилита.", 3500)
                return True
        return False

    # --- Qt drag/drop helpers ------------------------------------------

    @staticmethod
    def urls_from_mime(mime) -> list[str]:
        """Извлечь локальные пути из QMimeData (или duck-typed мока)."""
        paths = []
        for url in (mime.urls() or []):
            # Поддерживаем как QUrl, так и duck-typed объект с isLocalFile/toLocalFile
            try:
                if url.isLocalFile():
                    paths.append(url.toLocalFile())
            except AttributeError:
                # Если url — просто строка
                if isinstance(url, str) and os.path.isabs(url):
                    paths.append(url)
        return paths

    def can_accept(self, mime: QMimeData) -> bool:
        """True, если хотя бы один путь разрешён."""
        for path in self.urls_from_mime(mime):
            if not self._manager.is_blocked(path):
                return True
        return False

    # --- основная точка входа -----------------------------------------

    def handle_drop(self, mime: QMimeData) -> None:
        """Обработать drop: достать метаданные и показать реплику.

        Если настроение плохое (mood ≤ 30), Капри может саботировать —
        отказаться смотреть файл или выдать саркастический комментарий.
        """
        paths = self.urls_from_mime(mime)
        if not paths:
            return
        self.inspect_path(paths[0])

    def inspect_path(self, path: str, check_mood: bool = True) -> bool:
        """Прочитать метаданные файла/папки, показать карточку и запомнить путь."""
        if check_mood and self.check_mood_sabotage():
            return False

        # Проверяем блокировку
        reason = self._manager.block_reason(path)
        if reason is not None:
            self._notice(f"🚫 Не могу: {reason}.", 3500)
            self._say("file_blocked")
            return False

        # Получаем метаданные
        try:
            meta = self._manager.metadata(path)
        except FileNotFoundError:
            self._notice("Файл не найден.", 2500)
            return False
        except PermissionError:
            self._notice("🚫 Нет доступа к файлу.", 3000)
            self._say("file_no_access")
            return False
        except FileAccessError as e:
            self._notice(f"🚫 {e}", 3500)
            return False
        except Exception as e:  # noqa: BLE001
            self._notice(f"Не могу прочитать файл: {e}", 3000)
            return False

        self.last_path = meta.get("путь", path)

        # Копируем метаданные в буфер обмена (для удобства), только если Qt доступен
        lines = [f"{k}: {v}" for k, v in meta.items() if k != "превью"]
        clip_text = "\n".join(lines)
        try:
            clip = QApplication.clipboard()
            if clip is not None:
                clip.setText(clip_text)
        except RuntimeError:
            pass  # нет QApplication в тестах — не страшно

        # Показываем пузырь с главными полями
        is_dir = meta.get("тип") == "папка"
        name = meta.get("имя", os.path.basename(path))
        size = meta.get("размер", "?")
        modified = meta.get("изменён", "?")
        mime_type = meta.get("тип", "?")

        if is_dir:
            content = meta.get("содержимое", "?")
            bubble = (
                f"📁 {name}\n"
                f"Содержимое: {content}\n"
                f"Изменена: {modified}"
            )
            self._say("file_dir")
        else:
            resolution = meta.get("разрешение")
            if resolution:
                bubble = (
                    f"🖼 {name}\n"
                    f"Тип: {mime_type}\n"
                    f"{resolution}\n"
                    f"Размер: {size}"
                )
                self._say("file_image")
            else:
                preview = meta.get("превью")
                if preview:
                    bubble = (
                        f"📄 {name}  ({size})\n"
                        f"{preview[:120]}"
                    )
                    self._say("file_text")
                else:
                    bubble = (
                        f"📄 {name}\n"
                        f"Тип: {mime_type}\n"
                        f"Размер: {size}\n"
                        f"Изменён: {modified}"
                    )
                    self._say("file")

        self._notice(bubble, 7000)
        return True
