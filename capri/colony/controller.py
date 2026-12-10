"""Контроллер колонии: связывает политику, реестр и копирование.

Файлы копируются и удаляются вне GUI-потока (``_Job`` — отдельный QThread);
наружу контроллер отдаёт только сигналы. Для unit-тестов исполнитель
подменяется синхронным (``runner``), чтобы проверять логику без event loop.

Размножается только оригинал: у копии в папке лежит ``colony_member.json``, и
такая Capri считает себя стерильной. Это исключает экспоненту — копии не
плодят копии — и не требует межпроцессных блокировок.
"""
from __future__ import annotations

import os
import threading
from typing import Callable, Optional

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from colony.policy import (
    BUSY,
    MAX_MEMBERS,
    STERILE,
    Decision,
    SpawnPolicy,
    canon,
    default_cloud_roots,
    is_inside,
)
from colony.registry import ColonyRegistry, Member
from colony.replicator import copy_bundle, remove_tree
from core import paths
from files.manager import SYSTEM_PATHS


class _Job(QThread):
    """Одна фоновая операция; результат или текст ошибки уходят сигналами."""

    ok = pyqtSignal(object)
    fail = pyqtSignal(str)

    def __init__(self, fn: Callable[[], object], parent=None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:  # noqa: D401 - QThread API
        try:
            self.ok.emit(self._fn())
        except Exception as exc:  # noqa: BLE001 - любая ошибка становится подсказкой
            self.fail.emit(f"{type(exc).__name__}: {exc}")


def thread_runner(job: _Job) -> None:
    """Исполнитель по умолчанию: работа в отдельном потоке."""
    job.start()


def sync_runner(job: _Job) -> None:
    """Исполнитель для тестов: работа выполняется сразу, в том же потоке."""
    job.run()
    job.deleteLater()


class ColonyController(QObject):
    """Публичная логика колонии: проверка, появление копии, сбор копий."""

    spawned = pyqtSignal(str)       # путь новой копии
    refused = pyqtSignal(str)       # причина отказа словами
    recalled = pyqtSignal(int)      # сколько копий убрано с диска
    changed = pyqtSignal(int)       # текущий размер колонии
    busy_changed = pyqtSignal(bool)
    progress = pyqtSignal(int, int)  # (скопировано файлов, всего)

    def __init__(
        self,
        app_dir: str,
        registry_path: str,
        state,
        policy: Optional[SpawnPolicy] = None,
        copier: Callable = copy_bundle,
        runner: Callable[[_Job], None] = thread_runner,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._app_dir = os.path.abspath(app_dir)
        self._state = state
        self._copier = copier
        self._runner = runner
        self._policy = policy or SpawnPolicy(
            home=os.path.expanduser("~"),
            app_dir=self._app_dir,
            system_paths=SYSTEM_PATHS,
            cloud_roots=default_cloud_roots(),
        )
        self._registry = ColonyRegistry(registry_path)
        self._registry.load()
        self._job: Optional[_Job] = None
        self._cancel = threading.Event()
        self._sterile = os.path.isfile(os.path.join(self._app_dir, paths.MEMBER_MARKER))
        self._prune()

    # --- свойства -----------------------------------------------------
    @property
    def sterile(self) -> bool:
        """Это копия: размножаться не может."""
        return self._sterile

    @property
    def busy(self) -> bool:
        return self._job is not None

    @property
    def members(self) -> tuple[Member, ...]:
        """Копии, которые сейчас есть на диске.

        Реестр хранит записи, а не папки. Копию можно убрать руками — и запись
        осталась бы числиться в лимите навсегда: после пяти таких циклов
        «Размножиться» отказывало бы, пока не удалишь colony.json. Поэтому
        каждое обращение вычёркивает то, чего на диске больше нет.
        """
        self._prune()
        return self._registry.members

    @property
    def max_members(self) -> int:
        return self._policy.max_members

    # --- запросы ------------------------------------------------------
    def check(self, parent_dir: str) -> Decision:
        """Можно ли появиться копией в *parent_dir*.

        Файлы не создаёт; записи о копиях, которых уже нет, вычёркивает.
        """
        if self._sterile:
            return Decision.refuse(STERILE, "Я копия: размножаться умеет только оригинал.")
        if self.busy:
            return Decision.refuse(BUSY, "Я ещё не закончила с прошлой копией.")
        return self._policy.check(parent_dir, self._blocked(), [m.path for m in self.members])

    def is_member_path(self, path: str) -> bool:
        """Путь — это меченая копия внутри профиля, которую можно убрать."""
        if not path or self._policy.refuses_removal(path):
            return False
        if not is_inside(canon(path), self._policy.home):
            return False
        return os.path.isdir(path) and os.path.isfile(os.path.join(path, paths.MEMBER_MARKER))

    # --- действия -----------------------------------------------------
    def spawn(self, parent_dir: str) -> bool:
        """Создать копию в *parent_dir*. False — отказ (причина уже в сигнале)."""
        decision = self.check(parent_dir)
        if not decision.ok:
            self.refused.emit(decision.reason)
            return False
        target = decision.target
        kind = "frozen" if paths.FROZEN else "source"
        self._cancel.clear()
        return self._run(
            lambda: self._copier(
                self._app_dir, target, kind,
                progress=self.progress.emit, should_cancel=self._cancel.is_set,
            ),
            lambda _count: self._on_spawned(target, kind),
            self.refused.emit,
        )

    def recall_all(self) -> bool:
        """Убрать с диска все зарегистрированные копии."""
        if self.busy:
            return False
        doomed = [member.path for member in self.members]  # исчезнувшие уже вычеркнуты
        if not doomed:
            self.recalled.emit(0)
            return False
        return self._run(
            lambda: self._remove_all(doomed),
            self._on_recalled,
            self.refused.emit,
        )

    def shutdown(self) -> None:
        """Остановить фоновую копию перед выходом: временная папка будет убрана."""
        self._cancel.set()
        if self._job is not None:
            self._job.wait(15_000)

    # --- внутреннее ---------------------------------------------------
    def _blocked(self) -> list[str]:
        return list(getattr(self._state, "file_blocked_paths", None) or [])

    def _prune(self) -> int:
        """Вычеркнуть записи о копиях, которых нет на диске. Сигналов не посылает.

        Папку без метки тоже считаем чужой: «Собрать колонию» такое не тронет,
        значит, и держать в реестре нечего.
        """
        doomed = [
            member.path
            for member in self._registry.members
            if not self.is_member_path(member.path)
        ]
        for path in doomed:
            self._registry.remove(path)
        if doomed:
            self._save_registry()
        return len(doomed)

    def _save_registry(self) -> None:
        """Записать реестр. На носителе «только чтение» правка остаётся в памяти:
        после перезапуска вычёркивание повторится."""
        try:
            self._registry.save()
        except OSError as exc:  # noqa: BLE001 - колония не должна ронять Capri
            print(f"[Colony] не удалось записать реестр: {exc}")

    def _run(self, fn: Callable, on_ok: Callable, on_fail: Callable) -> bool:
        if self.busy:
            return False
        job = _Job(fn, self)
        job.ok.connect(lambda result: self._finish(job, on_ok, result))
        job.fail.connect(lambda text: self._finish(job, on_fail, text))
        job.finished.connect(job.deleteLater)
        self._job = job
        self.busy_changed.emit(True)
        self._runner(job)
        return True

    def _finish(self, job: _Job, handler: Callable, argument) -> None:
        if self._job is job:
            self._job = None
            self.busy_changed.emit(False)
        handler(argument)

    def _on_spawned(self, target: str, kind: str) -> None:
        self._registry.add(target, kind)
        self._save_registry()
        self.spawned.emit(target)
        self.changed.emit(len(self.members))

    @staticmethod
    def _remove_all(targets: list[str]) -> list[str]:
        """Удаляет копии; возвращает пути тех, что действительно исчезли."""
        return [path for path in targets if remove_tree(path)]

    def _on_recalled(self, removed: list[str]) -> None:
        for path in removed:
            self._registry.remove(path)
        self._save_registry()
        self.recalled.emit(len(removed))
        self.changed.emit(len(self.members))


__all__ = ["ColonyController", "MAX_MEMBERS", "Member", "Decision", "sync_runner"]
