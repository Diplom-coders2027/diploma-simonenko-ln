"""Реестр колонии: кто, где и когда появился.

Единственный источник правды для «Собрать колонию»: удаляется только то, что
записано здесь и отмечено на диске. Файл лежит рядом с state.json и пишется
атомарно, как и состояние.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from typing import Optional

from colony.policy import canon


@dataclass(frozen=True)
class Member:
    """Одна копия Капри на диске."""

    id: str
    path: str
    created_at: float
    kind: str  # "source" — из исходников, "frozen" — из PyInstaller-сборки


def _new_id(path: str) -> str:
    return f"{int(time.time() * 1000):x}-{os.urandom(3).hex()}-{abs(hash(canon(path))) & 0xFFFF:x}"


class ColonyRegistry:
    """Список копий над одним JSON-файлом."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._members: list[Member] = []

    def load(self) -> None:
        """Читает реестр; отсутствующий или битый файл — пустая колония."""
        self._members = []
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            members = []
            for item in data.get("members", []):
                if not isinstance(item, dict):
                    continue
                member_path = str(item.get("path") or "")
                if not member_path:
                    continue
                members.append(
                    Member(
                        id=str(item.get("id") or _new_id(member_path)),
                        path=os.path.abspath(member_path),
                        created_at=float(item.get("created_at") or 0.0),
                        kind=str(item.get("kind") or "source"),
                    )
                )
            self._members = members
        except (OSError, ValueError, TypeError):
            self._members = []

    @property
    def members(self) -> tuple[Member, ...]:
        return tuple(self._members)

    def paths(self) -> list[str]:
        return [member.path for member in self._members]

    def find(self, path: str) -> Optional[Member]:
        real = canon(path)
        for member in self._members:
            if canon(member.path) == real:
                return member
        return None

    def add(self, path: str, kind: str) -> Member:
        member = Member(
            id=_new_id(path),
            path=os.path.abspath(path),
            created_at=time.time(),
            kind=kind,
        )
        self._members.append(member)
        return member

    def remove(self, path: str) -> Optional[Member]:
        """Вычёркивает копию по пути и возвращает её (или None)."""
        real = canon(path)
        for index, member in enumerate(self._members):
            if canon(member.path) == real:
                return self._members.pop(index)
        return None

    def save(self) -> None:
        """Атомарная запись: не оставляет полусломанный colony.json."""
        folder = os.path.dirname(self.path) or "."
        os.makedirs(folder, exist_ok=True)
        payload = {"version": 1, "members": [asdict(member) for member in self._members]}
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)
