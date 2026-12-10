"""Копирование приложения: оригинал → новая папка Capri.

Копия полностью рабочая, но без голосовой модели (около 87 МБ; без неё голос
просто выключен), кэшей, состояния и артефактов сборки. Сначала всё пишется во
временную папку и сверяется по числу файлов; финальное имя она получает только
после сверки — недописанных копий не остаётся.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import time
from typing import Callable, Iterator, Optional, Tuple

from core import paths

# Не нужны для работы копии. Имена из первого списка исключаются в любом месте
# дерева, из второго — только в корне приложения.
EXCLUDE_DIRS_EVERYWHERE = {"__pycache__", ".git"}
EXCLUDE_DIRS_TOP = {"build", "dist", "tests", "docs", "capri_workspace", ".github", ".idea", ".vscode"}
EXCLUDE_FILES = {"state.json", "state.json.tmp", "colony.json", "capri_error.log", ".gitignore"}
EXCLUDE_SUFFIXES = (".pyc", ".pyo")
# Голосовую модель не копируем: её папки лежат в assets/voice и начинаются с vosk-model.
# В сборке assets находится в _internal, поэтому смотрим на два последних звена пути.
VOICE_MODEL_PREFIX = "vosk-model"
VOICE_DIR_PARTS = ("assets", "voice")

Progress = Callable[[int, int], None]


class Cancelled(RuntimeError):
    """Копирование прервали (выход из программы); временная папка уже убрана."""


def iter_payload(app_dir: str) -> Iterator[Tuple[str, str]]:
    """Файлы копии: пары (относительная папка, имя файла) в стабильном порядке."""
    app_dir = os.path.abspath(app_dir)
    for root, dirs, files in os.walk(app_dir):
        rel_root = os.path.relpath(root, app_dir)
        rel_parts = () if rel_root == "." else tuple(rel_root.split(os.sep))

        def excluded(name: str) -> bool:
            if name in EXCLUDE_DIRS_EVERYWHERE:
                return True
            if not rel_parts and name in EXCLUDE_DIRS_TOP:
                return True
            in_voice_dir = rel_parts[-2:] == VOICE_DIR_PARTS
            return in_voice_dir and name.startswith(VOICE_MODEL_PREFIX)

        dirs[:] = sorted(d for d in dirs if not excluded(d))
        for name in sorted(files):
            rel = os.path.join(rel_root, name) if rel_parts else name
            folder = os.path.dirname(rel)
            if name in EXCLUDE_FILES and not folder:
                continue
            if name == paths.MEMBER_MARKER or name.endswith(EXCLUDE_SUFFIXES):
                continue
            yield folder, name


def _count(folder: str) -> int:
    return sum(len(files) for _root, _dirs, files in os.walk(folder))


def remove_tree(path: str) -> bool:
    """Удаляет папку целиком; файлы «только чтение» не мешают. True, если папки больше нет."""
    for root, _dirs, files in os.walk(path):
        for name in files:
            full = os.path.join(root, name)
            try:
                if not os.access(full, os.W_OK):
                    os.chmod(full, stat.S_IWRITE)
            except OSError:
                pass
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.exists(path)


def copy_bundle(
    app_dir: str,
    target: str,
    kind: str,
    progress: Optional[Progress] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> int:
    """Копирует *app_dir* в *target* и ставит метку копии. Возвращает число файлов.

    Бросает исключение и убирает за собой, если что-то пошло не так (в том
    числе если *should_cancel* попросил остановиться): частично скопированной
    папки Capri на диске не остаётся.
    """
    app_dir = os.path.abspath(app_dir)
    target = os.path.abspath(target)
    if os.path.exists(target):
        raise FileExistsError(f"Уже существует: {target}")
    staging = os.path.join(os.path.dirname(target), f"{os.path.basename(target)}.part-{os.getpid()}")
    items = list(iter_payload(app_dir))
    if not items:
        # Пустой «оригинал» — значит, папка приложения не найдена. Пустышку не создаём.
        raise FileNotFoundError(f"Нечего копировать: в {app_dir} нет файлов приложения")
    shutil.rmtree(staging, ignore_errors=True)
    try:
        done = 0
        for folder, name in items:
            if should_cancel is not None and should_cancel():
                raise Cancelled("Копирование отменено: выход из программы.")
            src = os.path.join(app_dir, folder, name)
            dst = os.path.join(staging, folder, name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            # Копия должна оставаться удаляемой: атрибут «только чтение» не переносим.
            os.chmod(dst, os.stat(dst).st_mode | stat.S_IWRITE)
            done += 1
            if progress is not None:
                progress(done, len(items))
        if _count(staging) != len(items):
            raise OSError(f"Копия не сошлась: ожидалось {len(items)} файлов, получилось {_count(staging)}")
        with open(os.path.join(staging, paths.MEMBER_MARKER), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "origin": app_dir,
                    "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "kind": kind,
                    "note": "Это копия Капри из колонии. Она не размножается и не запускается сама.",
                },
                f,
                ensure_ascii=False,
                indent=2,
            )
        os.rename(staging, target)
        return len(items)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
