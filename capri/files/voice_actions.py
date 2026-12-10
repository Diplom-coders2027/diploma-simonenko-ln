"""Голосовые операции с файлами: выбор, просмотр, создание, удаление, перемещение, копирование, переименование.

Использует политику безопасности FileManager (системные пути, пользовательский
blacklist из настроек и readonly-расширения), запоминает последний файл из
FileDropHandler и учитывает плохое настроение Капри. Все UI-диалоги вынесены
в колбэки, чтобы модуль легко тестировался без GUI.
"""
from __future__ import annotations

import os
from typing import Callable, Optional

from files.drop_handler import FileDropHandler
from files.manager import FileAccessError, FileManager


def _qt_pick_file(parent, title: str, start_dir: str) -> Optional[str]:
    from PyQt6.QtWidgets import QFileDialog

    path, _ = QFileDialog.getOpenFileName(parent, title, start_dir)
    return path or None


def _qt_pick_dir(parent, title: str, start_dir: str) -> Optional[str]:
    from PyQt6.QtWidgets import QFileDialog

    path = QFileDialog.getExistingDirectory(parent, title, start_dir)
    return path or None


def _qt_confirm(parent, title: str, text: str) -> bool:
    from PyQt6.QtWidgets import QMessageBox

    answer = QMessageBox.question(
        parent,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return answer == QMessageBox.StandardButton.Yes


def _qt_prompt_text(parent, title: str, label: str, default: str = "") -> tuple[str, bool]:
    from PyQt6.QtWidgets import QInputDialog

    text, ok = QInputDialog.getText(parent, title, label, text=default)
    return text, bool(ok)


def _unique_copy_path(target_dir: str, src_path: str) -> str:
    """Если файл с таким именем уже есть в папке, подбирает суффикс _copy."""
    base = os.path.basename(src_path)
    candidate = os.path.join(target_dir, base)
    if not os.path.exists(candidate):
        return candidate
    stem, ext = os.path.splitext(base)
    index = 1
    while True:
        suffix = "_copy" if index == 1 else f"_copy{index}"
        candidate = os.path.join(target_dir, f"{stem}{suffix}{ext}")
        if not os.path.exists(candidate):
            return candidate
        index += 1


class VoiceFileController:
    """Обработчик голосовых файловых команд."""

    def __init__(
        self,
        drop_handler: FileDropHandler,
        workspace: str,
        say_fn: Callable[[str], None],
        notice_fn: Callable[[str, int], None],
        open_dir_fn: Callable[[], None],
        parent=None,
        pick_file_fn: Optional[Callable[[str, str], Optional[str]]] = None,
        pick_dir_fn: Optional[Callable[[str, str], Optional[str]]] = None,
        confirm_fn: Optional[Callable[[str, str], bool]] = None,
        prompt_text_fn: Optional[Callable[[str, str, str], tuple[str, bool]]] = None,
    ) -> None:
        self.drop_handler = drop_handler
        self.workspace = os.path.abspath(workspace)
        self._say = say_fn
        self._notice = notice_fn
        self._open_dir = open_dir_fn
        self._parent = parent

        self._pick_file = pick_file_fn or (
            lambda title, start: _qt_pick_file(self._parent, title, start)
        )
        self._pick_dir = pick_dir_fn or (
            lambda title, start: _qt_pick_dir(self._parent, title, start)
        )
        self._confirm = confirm_fn or (
            lambda title, text: _qt_confirm(self._parent, title, text)
        )
        self._prompt_text = prompt_text_fn or (
            lambda title, label, default: _qt_prompt_text(
                self._parent, title, label, default
            )
        )

    @property
    def manager(self) -> FileManager:
        return self.drop_handler.manager

    def _start_dir(self) -> str:
        last = self.drop_handler.last_path
        if last:
            parent = last if os.path.isdir(last) else os.path.dirname(last)
            if os.path.isdir(parent):
                return parent
        if os.path.isdir(self.workspace):
            return self.workspace
        return os.path.expanduser("~")

    def _resolve_target(self, title: str, writable: bool = False) -> Optional[str]:
        """Берёт последний файл или просит выбрать через диалог."""
        path = self.drop_handler.last_path
        if not path or not os.path.exists(path):
            path = self._pick_file(title, self._start_dir())
            if not path:
                return None

        reason = self.manager.block_reason(path)
        if reason is not None:
            self._notice(f"🚫 Не могу: {reason}.", 3500)
            self._say("file_blocked")
            return None

        if writable:
            try:
                self.manager._safe_write(path)
            except FileAccessError as exc:
                self._notice(f"🚫 {exc}", 3500)
                self._say("file_blocked")
                return None
        return path

    def _handle_op_error(self, exc: Exception, verb: str) -> bool:
        if isinstance(exc, PermissionError):
            self._notice(f"🚫 Нет прав: {verb}.", 3000)
            self._say("file_no_access")
        elif isinstance(exc, FileAccessError):
            self._notice(f"🚫 {exc}", 3500)
            self._say("file_blocked")
        else:
            self._notice(f"Не удалось {verb}: {exc}", 3500)
            self._say("error")
        return False

    # --- голосовые действия --------------------------------------------

    def select_file(self) -> bool:
        """Выбрать файл через диалог и показать метаданные."""
        if self.drop_handler.check_mood_sabotage():
            return False
        path = self._pick_file("Выбери файл для Капри", self._start_dir())
        if not path:
            return False
        return self.drop_handler.inspect_path(path, check_mood=False)

    def show_info(self) -> bool:
        """Показать метаданные последнего файла или выбрать новый."""
        if self.drop_handler.check_mood_sabotage():
            return False
        path = self._resolve_target("Какой файл посмотреть?")
        if not path:
            return False
        return self.drop_handler.inspect_path(path, check_mood=False)

    def delete_file(self) -> bool:
        """Удалить последний (или выбранный) файл после подтверждения."""
        if self.drop_handler.check_mood_sabotage():
            return False
        path = self._resolve_target("Выбери файл для удаления", writable=True)
        if not path:
            return False

        name = os.path.basename(path) or path
        confirmed = self._confirm(
            "Удалить файл?",
            f"Убрать «{name}» в корзину?\n{path}\n\nФайл можно будет вернуть из корзины.",
        )
        if not confirmed:
            self._notice("Ладно, не трогаю.", 2000)
            return False

        try:
            deleted = self.manager.delete(path)
        except (PermissionError, FileAccessError, OSError) as exc:
            return self._handle_op_error(exc, "удалить файл")

        if not deleted:
            self._notice("Файл уже куда-то исчез.", 2500)
            return False

        if self.drop_handler.last_path and os.path.normcase(self.drop_handler.last_path) == os.path.normcase(path):
            self.drop_handler.last_path = None
        self._say("file_delete")
        self._notice(f"🗑 В корзине: {name}", 3500)
        return True

    def move_file(self) -> bool:
        """Переместить последний (или выбранный) файл в выбранную папку."""
        if self.drop_handler.check_mood_sabotage():
            return False
        path = self._resolve_target("Выбери файл для перемещения", writable=True)
        if not path:
            return False

        name = os.path.basename(path) or path
        target_dir = self._pick_dir(
            f"Куда переместить «{name}»?",
            os.path.dirname(path) or self._start_dir(),
        )
        if not target_dir:
            return False

        dst = os.path.join(target_dir, os.path.basename(path))
        try:
            new_path = self.manager.move(path, dst)
        except (PermissionError, FileAccessError, FileExistsError, ValueError, OSError) as exc:
            return self._handle_op_error(exc, "переместить файл")

        self.drop_handler.last_path = new_path
        folder_name = os.path.basename(target_dir.rstrip("\\/")) or target_dir
        self._say("file_move")
        self._notice(f"📦 Перемещено в {folder_name}: {os.path.basename(new_path)}", 4000)
        return True

    def rename_file(self) -> bool:
        """Переименовать последний (или выбранный) файл в той же папке."""
        if self.drop_handler.check_mood_sabotage():
            return False
        path = self._resolve_target("Выбери файл для переименования", writable=True)
        if not path:
            return False

        old_name = os.path.basename(path)
        new_name, ok = self._prompt_text(
            "Переименовать файл",
            "Новое имя файла:",
            old_name,
        )
        new_name = (new_name or "").strip()
        if not ok or not new_name or new_name == old_name:
            return False
        if any(sep in new_name for sep in ("/", "\\")):
            self._notice("Укажи только имя файла без слэшей.", 3000)
            return False

        dst = os.path.join(os.path.dirname(path), new_name)
        try:
            new_path = self.manager.rename(path, dst)
        except (PermissionError, FileAccessError, FileExistsError, OSError) as exc:
            return self._handle_op_error(exc, "переименовать файл")

        self.drop_handler.last_path = new_path
        self._say("file_move")
        self._notice(f"✏️ Переименовано: {os.path.basename(new_path)}", 3500)
        return True

    def copy_file(self) -> bool:
        """Скопировать последний (или выбранный) файл в выбранную папку."""
        if self.drop_handler.check_mood_sabotage():
            return False
        path = self._resolve_target("Выбери файл для копирования", writable=False)
        if not path:
            return False

        name = os.path.basename(path) or path
        target_dir = self._pick_dir(
            f"Куда скопировать «{name}»?",
            os.path.dirname(path) or self._start_dir(),
        )
        if not target_dir:
            return False

        dst = _unique_copy_path(target_dir, path)
        try:
            new_path = self.manager.copy(path, dst)
        except (PermissionError, FileAccessError, OSError) as exc:
            return self._handle_op_error(exc, "скопировать файл")

        self.drop_handler.last_path = new_path
        self._say("file_create")
        self._notice(f"📄 Скопировано: {os.path.basename(new_path)}", 3500)
        return True

    def create_file(self) -> bool:
        """Создать новый файл в рабочей папке."""
        if self.drop_handler.check_mood_sabotage():
            return False
        name, ok = self._prompt_text(
            "Новый файл",
            "Имя файла в рабочей папке:",
            "note.txt",
        )
        name = (name or "").strip()
        if not ok or not name:
            return False

        os.makedirs(self.workspace, exist_ok=True)
        target = os.path.normpath(os.path.join(self.workspace, name))
        # Не позволяем выйти выше workspace через «..»
        ws_prefix = os.path.normcase(self.workspace).rstrip(os.sep) + os.sep
        if os.path.normcase(target) != os.path.normcase(self.workspace) and not os.path.normcase(target).startswith(ws_prefix):
            self._notice("🚫 Укажи имя внутри рабочей папки.", 3000)
            return False
        if os.path.exists(target):
            self._notice(f"Файл «{name}» уже существует.", 3000)
            return False

        try:
            created = self.manager.create_file(target, "")
        except (PermissionError, FileAccessError, OSError) as exc:
            return self._handle_op_error(exc, "создать файл")

        self.drop_handler.last_path = created
        self._say("file_create")
        self._notice(f"📝 Создан файл: {os.path.basename(created)}", 3500)
        return True

    def open_workspace(self) -> bool:
        """Открыть рабочую папку Капри."""
        self._open_dir()
        self._notice("📁 Открываю рабочую папку.", 2500)
        return True
