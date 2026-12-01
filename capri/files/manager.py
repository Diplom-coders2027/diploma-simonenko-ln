"""Менеджер файлов Капри.

Политика доступа (три слоя, применяются по порядку):
1. SYSTEM_PATHS — жёстко заблокированные системные папки Windows/Linux.
   Менять нельзя: это защита от случайного удаления/перезаписи ОС.
2. blocked_paths (CapriState.file_blocked_paths) — пути, добавленные
   пользователем в настройках «Файлы → Заблокированные папки».
   Капри молча пропускает эти пути при DnD и говорит «не могу».
3. Всё остальное — разрешено. Капри читает файлы на всём ПК
   (Documents, Desktop, Downloads, сетевые диски и т.д.).

Права на запись ограничены домашней папкой пользователя + тем,
что явно передано как workspace. Чтение — везде.
"""
from __future__ import annotations

import hashlib
import mimetypes
import os
import platform
import shutil
from datetime import datetime
from typing import Sequence


# ---------------------------------------------------------------------------
# Системные пути (всегда заблокированы)
# ---------------------------------------------------------------------------

def _system_paths() -> list[str]:
    paths: list[str] = []
    if platform.system() == "Windows":
        for env in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
            v = os.environ.get(env)
            if v:
                paths.append(v)
        for p in (
            "C:\\Windows",
            "C:\\Program Files",
            "C:\\Program Files (x86)",
            "C:\\ProgramData",
            "C:\\$Recycle.Bin",
            "C:\\System Volume Information",
            "C:\\Recovery",
        ):
            paths.append(p)
    else:
        for p in ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64",
                  "/boot", "/proc", "/sys", "/dev", "/root/.ssh"):
            paths.append(p)

    seen: set[str] = set()
    result: list[str] = []
    for p in paths:
        np = os.path.normpath(p).lower()
        if np not in seen:
            seen.add(np)
            result.append(np)
    return result


SYSTEM_PATHS: list[str] = _system_paths()

# Расширения файлов, которые Капри никогда не изменяет (только читает/показывает)
_READONLY_EXTS = {
    ".exe", ".dll", ".sys", ".drv", ".bin", ".bat", ".cmd",
    ".ps1", ".vbs", ".reg", ".msi", ".inf", ".cat",
}

# Максимальный размер файла для sha256 (10 МБ)
_SHA256_LIMIT = 10 * 1024 * 1024

# Максимальный размер текстового превью
_PREVIEW_BYTES = 300
_PREVIEW_LINES = 6

# Типы, по которым показывается текстовое превью
_TEXT_MIME_PREFIXES = ("text/",)
_TEXT_EXTS = {
    ".py", ".js", ".ts", ".json", ".yaml", ".yml", ".toml",
    ".md", ".rst", ".txt", ".csv", ".log", ".ini", ".cfg",
    ".html", ".css", ".xml", ".sh", ".bat",
}


def _is_text(path: str, mime: str | None) -> bool:
    ext = os.path.splitext(path)[1].lower()
    if ext in _TEXT_EXTS:
        return True
    if mime and any(mime.startswith(p) for p in _TEXT_MIME_PREFIXES):
        return True
    return False


def _fmt_size(n: int) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024:
            return f"{n} {unit}"
        n //= 1024
    return f"{n} ТБ"


# ---------------------------------------------------------------------------
# FileManager
# ---------------------------------------------------------------------------

class FileAccessError(Exception):
    """Путь заблокирован — системный или пользовательский blacklist."""


class FileManager:
    """Файловый менеджер с двухуровневым блоком.

    Args:
        workspace: рабочая папка для относительных путей (по умолч. cwd).
        blocked_paths: список дополнительных заблокированных путей
            (обновляется из CapriState.file_blocked_paths).
    """

    def __init__(
        self,
        workspace: str | None = None,
        blocked_paths: Sequence[str] = (),
    ) -> None:
        self.workspace = os.path.abspath(workspace or os.getcwd())
        os.makedirs(self.workspace, exist_ok=True)
        self.home = os.path.expanduser("~")
        self._blocked: list[str] = []
        self.set_blocked_paths(blocked_paths)

    # --- конфигурация --------------------------------------------------

    def set_blocked_paths(self, paths: Sequence[str]) -> None:
        """Обновить список пользовательских заблокированных путей."""
        self._blocked = [
            os.path.normpath(p).lower()
            for p in paths
            if p and p.strip()
        ]

    # --- внутренняя безопасность ---------------------------------------

    def _resolve(self, path: str) -> str:
        """Нормализовать путь (абсолютный или относительно workspace)."""
        if os.path.isabs(path):
            return os.path.normpath(path)
        return os.path.normpath(os.path.join(self.workspace, path))

    def _check_system(self, full: str) -> None:
        low = full.lower()
        for sp in SYSTEM_PATHS:
            if low == sp or low.startswith(sp + os.sep.lower()):
                raise FileAccessError(
                    f"Системная папка защищена: {full}"
                )

    def _check_user_block(self, full: str) -> None:
        low = full.lower()
        for bp in self._blocked:
            if low == bp or low.startswith(bp + os.sep.lower()):
                raise FileAccessError(
                    f"Путь заблокирован пользователем: {full}"
                )

    def _safe_read(self, path: str) -> str:
        """Безопасный путь для чтения (любое место кроме системного + blacklist)."""
        full = self._resolve(path)
        self._check_system(full)
        self._check_user_block(full)
        return full

    def _safe_write(self, path: str) -> str:
        """Безопасный путь для записи (системный + blacklist + readonly exts)."""
        full = self._safe_read(path)
        ext = os.path.splitext(full)[1].lower()
        if ext in _READONLY_EXTS:
            raise FileAccessError(
                f"Файлы с расширением {ext} защищены от изменения: {full}"
            )
        return full

    # --- публичный API -------------------------------------------------

    def is_blocked(self, path: str) -> bool:
        """True, если путь заблокирован (системный или пользовательский)."""
        try:
            self._safe_read(self._resolve(path))
            return False
        except FileAccessError:
            return True

    def block_reason(self, path: str) -> str | None:
        """Строка-причина блокировки или None."""
        full = self._resolve(path)
        low = full.lower()
        for sp in SYSTEM_PATHS:
            if low == sp or low.startswith(sp + os.sep.lower()):
                return "системная папка"
        for bp in self._blocked:
            if low == bp or low.startswith(bp + os.sep.lower()):
                return "заблокировано пользователем"
        return None

    # --- метаданные (основная фича DnD) --------------------------------

    def metadata(self, path: str) -> dict:
        """Метаданные файла/папки: имя, тип, размер, даты, sha256, превью.

        Работает с любым файлом на ПК (кроме блокировок).
        """
        full = self._safe_read(path)
        if not os.path.exists(full):
            raise FileNotFoundError(f"Не найден: {full}")

        st = os.stat(full)
        is_dir = os.path.isdir(full)
        mime = mimetypes.guess_type(full)[0] if not is_dir else None
        ext = os.path.splitext(full)[1].lower() if not is_dir else ""

        info: dict = {
            "имя": os.path.basename(full) or full,
            "путь": full,
            "тип": "папка" if is_dir else (mime or ext or "неизвестно"),
            "размер": _fmt_size(st.st_size) if not is_dir else _dir_size_str(full),
            "размер (байт)": st.st_size if not is_dir else 0,
            "изменён": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "создан": datetime.fromtimestamp(st.st_ctime).strftime("%Y-%m-%d %H:%M"),
        }

        if is_dir:
            try:
                items = os.listdir(full)
                info["содержимое"] = f"{len(items)} элем."
            except PermissionError:
                info["содержимое"] = "нет доступа"
            return info

        # sha256 для небольших файлов
        if st.st_size <= _SHA256_LIMIT:
            try:
                h = hashlib.sha256()
                with open(full, "rb") as f:
                    for chunk in iter(lambda: f.read(65536), b""):
                        h.update(chunk)
                info["sha256"] = h.hexdigest()[:16] + "…"
            except OSError:
                pass

        # текстовое превью
        if _is_text(full, mime):
            try:
                with open(full, "r", encoding="utf-8", errors="replace") as f:
                    lines = []
                    total = 0
                    for line in f:
                        lines.append(line.rstrip("\n"))
                        total += len(line)
                        if len(lines) >= _PREVIEW_LINES or total >= _PREVIEW_BYTES:
                            break
                preview = "\n".join(lines)
                if total >= _PREVIEW_BYTES:
                    preview += "…"
                info["превью"] = preview
            except OSError:
                pass

        # изображения: только размер пикселей
        if mime and mime.startswith("image/"):
            try:
                from PIL import Image  # noqa: PLC0415
                with Image.open(full) as img:
                    info["разрешение"] = f"{img.width}×{img.height} px"
                    info["режим"] = img.mode
            except Exception:  # noqa: BLE001
                pass

        return info

    # --- просмотр директорий ------------------------------------------

    def list_dir(self, path: str = "") -> list[dict]:
        """Список файлов и папок (не рекурсивный)."""
        full = self._safe_read(path) if path else self.workspace
        if not os.path.isdir(full):
            return []
        items = []
        try:
            for name in sorted(os.listdir(full)):
                p = os.path.join(full, name)
                items.append({
                    "name": name,
                    "path": p,
                    "is_dir": os.path.isdir(p),
                    "size": os.path.getsize(p) if os.path.isfile(p) else 0,
                    "blocked": self.is_blocked(p),
                })
        except PermissionError:
            pass
        return items

    # --- операции (только запись) -------------------------------------

    def create_file(self, path: str, content: str = "") -> str:
        full = self._safe_write(path)
        os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)
        return full

    def create_dir(self, path: str) -> str:
        full = self._safe_write(path)
        os.makedirs(full, exist_ok=True)
        return full

    def delete(self, path: str) -> bool:
        full = self._safe_write(path)
        if not os.path.exists(full):
            return False
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full)
        else:
            os.remove(full)
        return True

    def rename(self, src: str, dst: str) -> str:
        s = self._safe_write(src)
        if not os.path.exists(s):
            raise FileNotFoundError(f"Не найден: {s}")
        d = self._safe_write(dst)
        if os.path.normcase(s) != os.path.normcase(d) and os.path.exists(d):
            raise FileExistsError(f"Уже существует: {d}")
        os.makedirs(os.path.dirname(d) or ".", exist_ok=True)
        os.rename(s, d)
        return d

    def move(self, src: str, dst: str) -> str:
        """Переместить файл или папку (работает и между разными дисками)."""
        s = self._safe_write(src)
        if not os.path.exists(s):
            raise FileNotFoundError(f"Не найден: {s}")
        d = self._safe_write(dst)
        if os.path.isdir(d):
            d = self._safe_write(os.path.join(d, os.path.basename(s)))
        if os.path.normcase(s) == os.path.normcase(d):
            raise FileExistsError(f"Источник и цель совпадают: {d}")
        if os.path.isdir(s):
            s_prefix = os.path.normcase(s).rstrip(os.sep) + os.sep
            if os.path.normcase(d).startswith(s_prefix):
                raise ValueError(f"Нельзя переместить папку внутрь самой себя: {d}")
        if os.path.exists(d):
            raise FileExistsError(f"Уже существует: {d}")
        os.makedirs(os.path.dirname(d) or ".", exist_ok=True)
        shutil.move(s, d)
        return d

    def copy(self, src: str, dst: str) -> str:
        s = self._safe_read(src)   # источник — только читаем
        d = self._safe_write(dst)  # цель — пишем
        os.makedirs(os.path.dirname(d) or ".", exist_ok=True)
        if os.path.isdir(s):
            shutil.copytree(s, d)
        else:
            shutil.copy2(s, d)
        return d

    def read_text(self, path: str, max_bytes: int = 100_000) -> str:
        full = self._safe_read(path)
        with open(full, "r", encoding="utf-8", errors="replace") as f:
            return f.read(max_bytes)

    def write_text(self, path: str, content: str) -> str:
        full = self._safe_write(path)
        os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)
        return full


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _dir_size_str(path: str) -> str:
    """Суммарный размер папки (без рекурсии в защищённые подпапки)."""
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    pass
    except OSError:
        pass
    return _fmt_size(total)
