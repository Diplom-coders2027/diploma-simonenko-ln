"""Правила колонии: где Капри может появиться копией.

Здесь только чистые правила. Всё окружение — домашняя папка, системные пути,
blacklist, облачные корни, тип диска — приходит снаружи, поэтому политика
целиком проверяется unit-тестами во временных каталогах, не трогая реальный
профиль.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

MEMBER_DIR_NAME = "Capri"
MAX_MEMBERS = 5

# Тип диска Win32: локальный фиксированный. Всё остальное (съёмный, сетевой,
# RAM-диск, неизвестный) для колонии не подходит.
DRIVE_FIXED = 3

# Коды отказов: на них опираются тесты и интерфейс.
CAP_REACHED = "cap_reached"
NOT_A_FOLDER = "not_a_folder"
OUTSIDE_PROFILE = "outside_profile"
SYSTEM_PATH = "system_path"
BLOCKED_BY_USER = "blocked_by_user"
INSIDE_APP = "inside_app"
INSIDE_MEMBER = "inside_member"
ALREADY_EXISTS = "already_exists"
CLOUD_SYNC = "cloud_sync"
NOT_LOCAL_DISK = "not_local_disk"
STERILE = "sterile"
BUSY = "busy"


@dataclass(frozen=True)
class Decision:
    """Вердикт политики: либо путь будущей копии, либо причина отказа."""

    ok: bool
    target: Optional[str] = None
    code: str = ""
    reason: str = ""

    @classmethod
    def allow(cls, target: str) -> "Decision":
        return cls(ok=True, target=target)

    @classmethod
    def refuse(cls, code: str, reason: str) -> "Decision":
        return cls(ok=False, code=code, reason=reason)


def canon(path: str) -> str:
    """Канонический путь: реальные symlink и junction, регистр файловой системы."""
    return os.path.normcase(os.path.realpath(path))


def is_inside(path: str, root: str) -> bool:
    """path совпадает с root или лежит внутри него (обе — канонические пути)."""
    root = root.rstrip(os.sep)
    return path == root or path.startswith(root + os.sep)


def default_cloud_roots() -> list[str]:
    """Корни облачной синхронизации, о которых знает Windows.

    OneDrive отдаёт свои папки через переменные окружения, включая корпоративные
    и «персональные»; Dropbox — через %Dropbox%. Папки Known Folders (Рабочий
    стол, Документы), перенесённые в OneDrive, попадают под эти корни сами.
    Прочие облака пользователь закрывает через «заблокированные папки».
    """
    roots: list[str] = []
    for name in (
        "OneDrive",
        "OneDriveConsumer",
        "OneDriveCommercial",
        "OneDriveWVD",
        "Dropbox",
    ):
        value = os.environ.get(name)
        if value and os.path.isabs(value):
            roots.append(value)
    return roots


def default_drive_type(path: str) -> int:
    """Тип диска, на котором лежит путь (Win32 GetDriveType)."""
    if not sys.platform.startswith("win"):
        return DRIVE_FIXED
    try:
        import ctypes

        root = os.path.splitdrive(os.path.abspath(path))[0] + os.sep
        return int(ctypes.windll.kernel32.GetDriveTypeW(root))
    except Exception:  # noqa: BLE001 - не смогли спросить у системы: считаем неизвестным
        return 0


class SpawnPolicy:
    """Решает, можно ли создать копию в ``<parent>/Capri``.

    Статичное окружение задаётся в конструкторе, изменчивое (blacklist из
    настроек и текущие копии) — в ``check``.
    """

    def __init__(
        self,
        home: str,
        app_dir: str,
        system_paths: Iterable[str] = (),
        cloud_roots: Iterable[str] = (),
        max_members: int = MAX_MEMBERS,
        drive_type: Callable[[str], int] = default_drive_type,
    ) -> None:
        self.home = canon(home)
        self.app_dir = canon(app_dir)
        self.system_paths = [canon(p) for p in system_paths if p]
        self.cloud_roots = [canon(p) for p in cloud_roots if p]
        self.max_members = int(max_members)
        self._drive_type = drive_type

    def check(
        self,
        parent_dir: str,
        blocked_paths: Iterable[str] = (),
        members: Iterable[str] = (),
    ) -> Decision:
        """Можно ли создать копию в папке *parent_dir*."""
        members = [canon(m) for m in members if m]
        if len(members) >= self.max_members:
            return Decision.refuse(
                CAP_REACHED,
                f"Колония уже полная: больше {self.max_members} меня на одном устройстве — перебор.",
            )
        if not parent_dir or not os.path.isdir(parent_dir):
            return Decision.refuse(NOT_A_FOLDER, "Такой папки нет.")

        target = os.path.join(os.path.abspath(parent_dir), MEMBER_DIR_NAME)
        real = canon(target)

        if not is_inside(real, self.home):
            return Decision.refuse(
                OUTSIDE_PROFILE, "Только внутри твоего профиля: за пределы устройства я не выхожу."
            )
        for system in self.system_paths:
            if is_inside(real, system):
                return Decision.refuse(SYSTEM_PATH, "Системные папки — не моя территория.")
        for blocked in blocked_paths:
            if blocked and is_inside(real, canon(blocked)):
                return Decision.refuse(
                    BLOCKED_BY_USER, "Эта папка в списке заблокированных. Сам запретил — сам и терпи."
                )
        # Ни внутри оригинала, ни поверх него.
        if is_inside(real, self.app_dir) or is_inside(self.app_dir, real):
            return Decision.refuse(INSIDE_APP, "Внутри себя самой не размножаюсь: некуда.")
        # Существующую папку не трогаем никогда — даже если это наша же копия.
        if os.path.exists(target):
            return Decision.refuse(ALREADY_EXISTS, "Тут уже кто-то живёт: папку не перезаписываю.")
        for member in members:
            if is_inside(real, member) or is_inside(member, real):
                return Decision.refuse(INSIDE_MEMBER, "Копия внутри копии? Без рекурсии, пожалуйста.")
        for root in self.cloud_roots:
            if is_inside(real, root):
                return Decision.refuse(
                    CLOUD_SYNC,
                    "Эта папка синхронизируется с облаком — так я выберусь за пределы устройства.",
                )
        if self._drive_type(target) != DRIVE_FIXED:
            return Decision.refuse(
                NOT_LOCAL_DISK, "Это не локальный диск: съёмные и сетевые папки не подходят."
            )
        return Decision.allow(target)

    def refuses_removal(self, path: str) -> bool:
        """Путь нельзя удалять, даже если он числится в реестре: система или сам оригинал."""
        real = canon(path)
        if is_inside(real, self.app_dir):
            return True
        return any(is_inside(real, system) for system in self.system_paths)
