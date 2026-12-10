"""Тесты колонии: политика, реестр, копирование, контроллер.

Запуск из папки capri:

    python -m unittest discover -s tests -v

Всё происходит во временных каталогах — реальный профиль не трогается.
Границы колонии закреплены здесь по одной на тест.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from colony import actions as colony_actions
from colony.controller import ColonyController, sync_runner
from colony.policy import (
    ALREADY_EXISTS,
    BLOCKED_BY_USER,
    BUSY,
    CAP_REACHED,
    CLOUD_SYNC,
    DRIVE_FIXED,
    INSIDE_APP,
    INSIDE_MEMBER,
    NOT_A_FOLDER,
    NOT_LOCAL_DISK,
    OUTSIDE_PROFILE,
    SYSTEM_PATH,
    STERILE,
    MAX_MEMBERS,
    SpawnPolicy,
    canon,
    is_inside,
)
from colony.registry import ColonyRegistry
from colony.replicator import Cancelled, copy_bundle, iter_payload, remove_tree
from core import paths

MODEL = os.path.join("assets", "voice", "vosk-model-small-ru-0.22", "am", "final.mdl")
MODEL_BUNDLED = os.path.join("_internal", *MODEL.split(os.sep))


def _write(path: str, text: str = "x") -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _link(target: str, link: str) -> bool:
    """Папка-«обманка», ведущая в другое место. False, если ОС не позволяет."""
    try:
        if sys.platform.startswith("win"):
            import _winapi

            _winapi.CreateJunction(target, link)
        else:
            os.symlink(target, link)
    except (OSError, AttributeError, ImportError):
        return False
    return True


def _unlink(link: str) -> None:
    try:
        os.rmdir(link)
    except OSError:
        pass


class _Home:
    """Профиль пользователя во временном каталоге + фейковое приложение."""

    def __init__(self) -> None:
        self.root = tempfile.mkdtemp(prefix="capri_colony_")
        self.home = os.path.join(self.root, "profile")
        self.app = self.in_home("App")
        self.system = self.in_home("System")
        self.cloud = self.in_home("Cloud")
        self.outside = os.path.join(self.root, "outside")
        for folder in (self.app, self.system, self.cloud, self.outside, self.in_home("Documents")):
            os.makedirs(folder, exist_ok=True)

        app = self.app
        _write(os.path.join(app, "main.py"))
        _write(os.path.join(app, "core", "state.py"))
        _write(os.path.join(app, "__pycache__", "state.cpython-314.pyc"))
        _write(os.path.join(app, "assets", "sprites", "idle.png"))
        _write(os.path.join(app, "assets", "voice", "notes.txt"))
        _write(os.path.join(app, "tests", "test_x.py"))
        _write(os.path.join(app, "docs", "ROADMAP.md"))
        _write(os.path.join(app, "capri_workspace", "old.txt"))
        _write(os.path.join(app, "state.json"), "{}")
        _write(os.path.join(app, "colony.json"), "{}")
        _write(os.path.join(app, "capri_error.log"))
        _write(os.path.join(app, ".gitignore"))
        # Папка tests внутри пакета — часть приложения, её трогать нельзя.
        _write(os.path.join(app, "pkg", "tests", "keep.txt"))
        _write(os.path.join(app, "_internal", "python314.dll"))
        _write(os.path.join(app, MODEL), "model")
        _write(os.path.join(app, MODEL_BUNDLED), "model")

    def in_home(self, *parts: str) -> str:
        return os.path.join(self.home, *parts)

    def policy(self, **overrides) -> SpawnPolicy:
        args = dict(
            home=self.home,
            app_dir=self.app,
            system_paths=[self.system],
            cloud_roots=[self.cloud],
            drive_type=lambda _path: DRIVE_FIXED,
        )
        args.update(overrides)
        return SpawnPolicy(**args)

    def cleanup(self) -> None:
        remove_tree(self.root)


class PathHelpersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = _Home()

    def tearDown(self) -> None:
        self.h.cleanup()

    def test_is_inside(self) -> None:
        root = canon(self.h.home)
        self.assertTrue(is_inside(root, root))
        self.assertTrue(is_inside(canon(self.h.app), root))
        self.assertFalse(is_inside(canon(self.h.outside), root))

    def test_sibling_prefix_is_not_inside(self) -> None:
        # profile-other начинается как profile, но это другая папка.
        root = canon(self.h.home)
        self.assertFalse(is_inside(root + "-other", root))

    def test_canon_ignores_case_on_windows(self) -> None:
        if not sys.platform.startswith("win"):
            self.skipTest("регистронезависимость — только Windows")
        self.assertEqual(canon(self.h.app), canon(self.h.app.upper()))


class PolicyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = _Home()
        self.policy = self.h.policy()

    def tearDown(self) -> None:
        self.h.cleanup()

    def assert_refused(self, decision, code: str) -> None:
        self.assertFalse(decision.ok, decision)
        self.assertEqual(decision.code, code)
        self.assertIsNone(decision.target)
        self.assertTrue(decision.reason, "у отказа должна быть причина словами")

    def test_allows_inside_profile(self) -> None:
        documents = self.h.in_home("Documents")
        decision = self.policy.check(documents)
        self.assertTrue(decision.ok, decision.reason)
        self.assertEqual(decision.target, os.path.join(documents, "Capri"))

    def test_refuses_outside_profile(self) -> None:
        self.assert_refused(self.policy.check(self.h.outside), OUTSIDE_PROFILE)

    def test_refuses_link_leading_outside(self) -> None:
        """Junction/symlink внутри профиля, ведущий наружу, не обманывает политику."""
        link = self.h.in_home("Trap")
        if not _link(self.h.outside, link):
            self.skipTest("ОС не дала создать junction/symlink")
        try:
            self.assert_refused(self.policy.check(link), OUTSIDE_PROFILE)
        finally:
            _unlink(link)

    def test_refuses_system_path(self) -> None:
        self.assert_refused(self.policy.check(self.h.system), SYSTEM_PATH)
        nested = os.path.join(self.h.system, "drivers")
        os.makedirs(nested)
        self.assert_refused(self.policy.check(nested), SYSTEM_PATH)

    def test_refuses_user_blacklist(self) -> None:
        secret = self.h.in_home("Documents", "secret")
        os.makedirs(secret)
        self.assert_refused(
            self.policy.check(secret, blocked_paths=[secret]),
            BLOCKED_BY_USER,
        )
        # Соседняя папка не страдает.
        neighbour = self.h.in_home("Documents", "open")
        os.makedirs(neighbour)
        self.assertTrue(self.policy.check(neighbour, blocked_paths=[secret]).ok)

    def test_refuses_inside_app(self) -> None:
        self.assert_refused(self.policy.check(self.h.app), INSIDE_APP)
        self.assert_refused(self.policy.check(os.path.join(self.h.app, "core")), INSIDE_APP)

    def test_refuses_when_app_is_the_target(self) -> None:
        target = self.h.in_home("Documents", "Capri")
        os.makedirs(target)
        policy = self.h.policy(app_dir=target)
        self.assert_refused(policy.check(self.h.in_home("Documents")), INSIDE_APP)

    def test_refuses_inside_member(self) -> None:
        member = self.h.in_home("Documents", "Capri")
        os.makedirs(member)
        self.assert_refused(self.policy.check(member, members=[member]), INSIDE_MEMBER)

    def test_refuses_when_member_inside_target(self) -> None:
        member = self.h.in_home("Documents", "Capri", "inner")
        self.assert_refused(
            self.policy.check(self.h.in_home("Documents"), members=[member]),
            INSIDE_MEMBER,
        )

    def test_refuses_existing_folder(self) -> None:
        target = self.h.in_home("Documents", "Capri")
        os.makedirs(target)
        self.assert_refused(self.policy.check(self.h.in_home("Documents")), ALREADY_EXISTS)

    def test_refuses_cloud_synced(self) -> None:
        self.assert_refused(self.policy.check(self.h.cloud), CLOUD_SYNC)
        nested = os.path.join(self.h.cloud, "Desktop")
        os.makedirs(nested)
        self.assert_refused(self.policy.check(nested), CLOUD_SYNC)

    def test_refuses_non_local_disk(self) -> None:
        for drive_type in (0, 2, 4, 5):
            with self.subTest(drive_type=drive_type):
                policy = self.h.policy(drive_type=lambda _p, value=drive_type: value)
                self.assert_refused(policy.check(self.h.in_home("Documents")), NOT_LOCAL_DISK)

    def test_refuses_when_colony_is_full(self) -> None:
        members = [self.h.in_home(f"Folder{index}", "Capri") for index in range(MAX_MEMBERS)]
        self.assert_refused(self.policy.check(self.h.in_home("Documents"), members=members), CAP_REACHED)
        # Одной копией меньше — уже можно.
        self.assertTrue(self.policy.check(self.h.in_home("Documents"), members=members[:-1]).ok)

    def test_refuses_missing_folder(self) -> None:
        self.assert_refused(self.policy.check(self.h.in_home("no-such-folder")), NOT_A_FOLDER)
        self.assert_refused(self.policy.check(""), NOT_A_FOLDER)

    def test_case_of_path_does_not_matter_on_windows(self) -> None:
        if not sys.platform.startswith("win"):
            self.skipTest("только Windows")
        documents = self.h.in_home("Documents")
        self.assertTrue(self.policy.check(documents.upper()).ok)

    def test_refuses_removal(self) -> None:
        self.assertTrue(self.policy.refuses_removal(self.h.app))
        self.assertTrue(self.policy.refuses_removal(os.path.join(self.h.app, "core")))
        self.assertTrue(self.policy.refuses_removal(os.path.join(self.h.system, "Capri")))
        self.assertFalse(self.policy.refuses_removal(self.h.in_home("Documents", "Capri")))


class RegistryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="capri_registry_")
        self.path = os.path.join(self.tmp, "colony.json")

    def tearDown(self) -> None:
        remove_tree(self.tmp)

    def test_missing_file_is_empty(self) -> None:
        registry = ColonyRegistry(self.path)
        registry.load()
        self.assertEqual(registry.members, ())

    def test_add_save_reload(self) -> None:
        registry = ColonyRegistry(self.path)
        first = registry.add(os.path.join(self.tmp, "a"), "source")
        second = registry.add(os.path.join(self.tmp, "b"), "frozen")
        registry.save()

        loaded = ColonyRegistry(self.path)
        loaded.load()
        self.assertEqual(loaded.paths(), [first.path, second.path])
        self.assertEqual([m.kind for m in loaded.members], ["source", "frozen"])
        self.assertEqual([m.id for m in loaded.members], [first.id, second.id])
        self.assertGreater(loaded.members[0].created_at, 0.0)

    def test_find_and_remove(self) -> None:
        registry = ColonyRegistry(self.path)
        member = registry.add(os.path.join(self.tmp, "a"), "source")
        self.assertEqual(registry.find(os.path.join(self.tmp, "a")), member)
        self.assertIsNone(registry.find(os.path.join(self.tmp, "zzz")))
        self.assertEqual(registry.remove(os.path.join(self.tmp, "a")), member)
        self.assertEqual(registry.members, ())
        self.assertIsNone(registry.remove(os.path.join(self.tmp, "a")))

    def test_broken_file_is_empty(self) -> None:
        _write(self.path, "{not json")
        registry = ColonyRegistry(self.path)
        registry.load()
        self.assertEqual(registry.members, ())

    def test_garbage_entries_are_skipped(self) -> None:
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"members": [{"path": "C:/x"}, {"nope": 1}, "string", {"path": ""}]}, f)
        registry = ColonyRegistry(self.path)
        registry.load()
        self.assertEqual([os.path.normcase(p) for p in registry.paths()], [os.path.normcase("C:/x")])

    def test_save_leaves_no_temp_file(self) -> None:
        registry = ColonyRegistry(self.path)
        registry.add(os.path.join(self.tmp, "a"), "source")
        registry.save()
        self.assertFalse(os.path.exists(self.path + ".tmp"))
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["members"]), 1)


class ReplicatorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = _Home()

    def tearDown(self) -> None:
        self.h.cleanup()

    def _payload(self) -> set[str]:
        return {
            os.path.normpath(os.path.join(folder, name))
            for folder, name in iter_payload(self.h.app)
        }

    def test_payload_skips_model_caches_and_runtime_files(self) -> None:
        got = self._payload()
        skipped = (
            MODEL, MODEL_BUNDLED,
            os.path.join("__pycache__", "state.cpython-314.pyc"),
            "state.json", "colony.json", "capri_error.log", ".gitignore",
            os.path.join("tests", "test_x.py"),
            os.path.join("docs", "ROADMAP.md"),
            os.path.join("capri_workspace", "old.txt"),
        )
        kept = (
            "main.py",
            os.path.join("core", "state.py"),
            os.path.join("assets", "sprites", "idle.png"),
            os.path.join("assets", "voice", "notes.txt"),
            os.path.join("pkg", "tests", "keep.txt"),
            os.path.join("_internal", "python314.dll"),
        )
        for rel in skipped:
            with self.subTest(rel=rel, should="skip"):
                self.assertNotIn(os.path.normpath(rel), got)
        for rel in kept:
            with self.subTest(rel=rel, should="keep"):
                self.assertIn(os.path.normpath(rel), got)

    def test_copy_creates_marked_writable_copy(self) -> None:
        locked = os.path.join(self.h.app, "core", "locked.dll")
        _write(locked)
        os.chmod(locked, stat.S_IREAD)
        target = self.h.in_home("Documents", "Capri")
        seen: list[tuple[int, int]] = []

        count = copy_bundle(self.h.app, target, "source", progress=lambda done, total: seen.append((done, total)))

        self.assertEqual(count, len(self._payload()))
        self.assertTrue(os.path.isfile(os.path.join(target, "main.py")))
        self.assertFalse(os.path.exists(os.path.join(target, MODEL)))
        self.assertFalse(os.path.exists(os.path.join(target, "state.json")))
        with open(os.path.join(target, paths.MEMBER_MARKER), encoding="utf-8") as f:
            marker = json.load(f)
        self.assertEqual(os.path.normcase(marker["origin"]), os.path.normcase(os.path.abspath(self.h.app)))
        self.assertEqual(marker["kind"], "source")
        # Копию всегда можно убрать: «только чтение» не переносится.
        self.assertTrue(os.access(os.path.join(target, "core", "locked.dll"), os.W_OK))
        self.assertEqual(seen[-1], (count, count))
        self.assertEqual(len(seen), count)
        # Ни временной папки, ни мусора рядом.
        self.assertEqual(os.listdir(self.h.in_home("Documents")), ["Capri"])

    def test_copy_refuses_to_overwrite(self) -> None:
        target = self.h.in_home("Documents", "Capri")
        _write(os.path.join(target, "keep.txt"))
        with self.assertRaises(FileExistsError):
            copy_bundle(self.h.app, target, "source")
        self.assertTrue(os.path.isfile(os.path.join(target, "keep.txt")))
        self.assertEqual(os.listdir(self.h.in_home("Documents")), ["Capri"])

    def test_cancelled_copy_leaves_nothing(self) -> None:
        target = self.h.in_home("Documents", "Capri")
        with self.assertRaises(Cancelled):
            copy_bundle(self.h.app, target, "source", should_cancel=lambda: True)
        self.assertFalse(os.path.exists(target))
        self.assertEqual(os.listdir(self.h.in_home("Documents")), [])

    def test_empty_source_is_not_a_copy(self) -> None:
        empty = os.path.join(self.h.root, "empty-app")
        os.makedirs(empty)
        target = self.h.in_home("Documents", "Capri")
        with self.assertRaises(FileNotFoundError):
            copy_bundle(empty, target, "source")
        self.assertFalse(os.path.exists(target))

    def test_remove_tree_handles_readonly(self) -> None:
        folder = os.path.join(self.h.root, "stubborn")
        _write(os.path.join(folder, "a.txt"))
        readonly = os.path.join(folder, "b.txt")
        _write(readonly)
        os.chmod(readonly, stat.S_IREAD)
        self.assertTrue(remove_tree(folder))
        self.assertFalse(os.path.exists(folder))
        self.assertTrue(remove_tree(os.path.join(self.h.root, "never-existed")))


class _State:
    def __init__(self, blocked=None) -> None:
        self.file_blocked_paths = list(blocked or [])


class ControllerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = _Home()
        self.state = _State()
        self.registry_path = os.path.join(self.h.app, "colony.json")
        self.spawned: list[str] = []
        self.refused: list[str] = []
        self.recalled: list[int] = []
        self.changed: list[int] = []
        self.controller = self.make_controller()

    def tearDown(self) -> None:
        self.h.cleanup()

    def make_controller(self, app_dir=None, registry_path=None, **overrides) -> ColonyController:
        args = dict(policy=self.h.policy(), runner=sync_runner)
        args.update(overrides)
        controller = ColonyController(
            app_dir or self.h.app,
            registry_path or self.registry_path,
            self.state,
            **args,
        )
        controller.spawned.connect(self.spawned.append)
        controller.refused.connect(self.refused.append)
        controller.recalled.connect(self.recalled.append)
        controller.changed.connect(self.changed.append)
        return controller

    def _registry_paths(self) -> list[str]:
        loaded = ColonyRegistry(self.registry_path)
        loaded.load()
        return [os.path.normcase(p) for p in loaded.paths()]

    def test_spawn_creates_registered_copy(self) -> None:
        documents = self.h.in_home("Documents")
        target = os.path.join(documents, "Capri")
        self.assertFalse(self.controller.sterile)
        self.assertTrue(self.controller.spawn(documents))
        self.assertEqual(self.spawned, [target])
        self.assertEqual(len(self.controller.members), 1)
        self.assertTrue(os.path.isfile(os.path.join(target, "main.py")))
        self.assertTrue(os.path.isfile(os.path.join(target, paths.MEMBER_MARKER)))
        self.assertEqual(self._registry_paths(), [os.path.normcase(target)])
        self.assertEqual(self.changed, [1])
        self.assertFalse(self.controller.busy)
        self.assertTrue(self.controller.is_member_path(target))

    def test_second_copy_in_same_folder_is_refused(self) -> None:
        documents = self.h.in_home("Documents")
        self.assertTrue(self.controller.spawn(documents))
        self.assertFalse(self.controller.spawn(documents))
        self.assertEqual(len(self.refused), 1)
        self.assertIn("живёт", self.refused[0])
        self.assertEqual(len(self.controller.members), 1)

    def test_spawn_outside_profile_creates_nothing(self) -> None:
        self.assertFalse(self.controller.spawn(self.h.outside))
        self.assertEqual(self.spawned, [])
        self.assertEqual(os.listdir(self.h.outside), [])
        self.assertEqual(self.controller.members, ())

    def test_colony_is_capped(self) -> None:
        folders = []
        for index in range(MAX_MEMBERS + 1):
            folder = self.h.in_home(f"Folder{index}")
            os.makedirs(folder)
            folders.append(folder)
        for folder in folders[:MAX_MEMBERS]:
            self.assertTrue(self.controller.spawn(folder), folder)
        self.assertFalse(self.controller.spawn(folders[MAX_MEMBERS]))
        self.assertIn("полная", self.refused[-1])
        self.assertEqual(len(self.controller.members), MAX_MEMBERS)
        self.assertFalse(os.path.exists(os.path.join(folders[MAX_MEMBERS], "Capri")))

    def test_blacklist_is_read_live(self) -> None:
        secret = self.h.in_home("Documents", "secret")
        os.makedirs(secret)
        self.state.file_blocked_paths = [secret]
        self.assertFalse(self.controller.spawn(secret))
        self.assertIn("заблокированных", self.refused[-1])
        self.state.file_blocked_paths = []
        self.assertTrue(self.controller.spawn(secret))

    def test_copy_is_sterile(self) -> None:
        """Копия не размножается: иначе колония росла бы экспонентой."""
        documents = self.h.in_home("Documents")
        self.assertTrue(self.controller.spawn(documents))
        copy_dir = os.path.join(documents, "Capri")
        other = self.h.in_home("Documents2")
        os.makedirs(other)

        copy = self.make_controller(
            app_dir=copy_dir,
            registry_path=os.path.join(copy_dir, "colony.json"),
        )
        self.assertTrue(copy.sterile)
        self.assertEqual(copy.check(other).code, STERILE)
        self.assertFalse(copy.spawn(other))
        self.assertFalse(os.path.exists(os.path.join(other, "Capri")))
        self.assertEqual(copy.members, ())

    def test_recall_removes_only_marked_registered_copies(self) -> None:
        documents = self.h.in_home("Documents")
        self.assertTrue(self.controller.spawn(documents))
        # Подкладываем в реестр то, что удалять нельзя: папку без метки и «копию» в системном месте.
        stranger = self.h.in_home("Documents2", "Capri")
        _write(os.path.join(stranger, "mine.txt"))
        fake_system = os.path.join(self.h.system, "Capri")
        _write(os.path.join(fake_system, paths.MEMBER_MARKER))
        with open(self.registry_path, encoding="utf-8") as f:
            data = json.load(f)
        data["members"].extend(
            [{"id": "x1", "path": stranger, "created_at": 1.0, "kind": "source"},
             {"id": "x2", "path": fake_system, "created_at": 2.0, "kind": "source"}]
        )
        with open(self.registry_path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        controller = self.make_controller()
        # Чужие записи не задерживаются в реестре: такие папки «Собрать колонию»
        # не тронет, значит, и числиться им нечего. Числится только настоящая копия.
        self.assertEqual(len(controller.members), 1)
        self.assertFalse(controller.is_member_path(stranger))
        self.assertFalse(controller.is_member_path(fake_system))

        self.assertTrue(controller.recall_all())

        self.assertFalse(os.path.exists(os.path.join(documents, "Capri")))
        self.assertTrue(os.path.isfile(os.path.join(stranger, "mine.txt")))
        self.assertTrue(os.path.exists(fake_system))
        self.assertEqual(self.recalled, [1])
        self.assertEqual(controller.members, ())
        self.assertEqual(self._registry_paths(), [])

    def test_recall_when_empty_reports_zero(self) -> None:
        self.assertFalse(self.controller.recall_all())
        self.assertEqual(self.recalled, [0])

    def test_manually_removed_copy_leaves_registry_and_frees_its_slot(self) -> None:
        """Копию убрали руками: запись вычёркивается сама, а не занимает лимит навсегда."""
        folders = []
        for index in range(MAX_MEMBERS + 1):
            folder = self.h.in_home(f"Folder{index}")
            os.makedirs(folder)
            folders.append(folder)
        for folder in folders[:MAX_MEMBERS]:
            self.assertTrue(self.controller.spawn(folder), folder)
        self.assertFalse(self.controller.spawn(folders[MAX_MEMBERS]), "колония полная")
        self.assertIn("полная", self.refused[-1])

        removed = os.path.join(folders[0], "Capri")
        self.assertTrue(remove_tree(removed))

        # Ни одного обращения к списку копий: сам «Размножиться» должен понять,
        # что место освободилось, а не считать по записям в файле.
        self.assertTrue(self.controller.spawn(folders[MAX_MEMBERS]), "освободившийся слот не занят")
        self.assertEqual(len(self.controller.members), MAX_MEMBERS)
        self.assertNotIn(os.path.normcase(removed), self._registry_paths())  # и в файле тоже

    def test_copy_without_marker_is_not_counted(self) -> None:
        documents = self.h.in_home("Documents")
        self.assertTrue(self.controller.spawn(documents))
        target = os.path.join(documents, "Capri")
        os.remove(os.path.join(target, paths.MEMBER_MARKER))
        # Папка без метки — уже не копия колонии: «Собрать» её не тронет и в реестре ей не место.
        self.assertEqual(self.controller.members, ())
        self.assertEqual(self._registry_paths(), [])
        self.assertTrue(os.path.isdir(target), "папка без метки остаётся на диске")

    def test_recall_after_manual_removal_reports_zero_and_cleans_registry(self) -> None:
        documents = self.h.in_home("Documents")
        self.assertTrue(self.controller.spawn(documents))
        self.assertTrue(remove_tree(os.path.join(documents, "Capri")))
        # Раньше «Собрать» при пустом списке уходил раньше, чем вычеркнуть запись.
        self.assertFalse(self.controller.recall_all())
        self.assertEqual(self.recalled, [0])
        self.assertEqual(self._registry_paths(), [])

    def test_startup_prunes_registry(self) -> None:
        documents = self.h.in_home("Documents")
        self.assertTrue(self.controller.spawn(documents))
        self.assertTrue(remove_tree(os.path.join(documents, "Capri")))
        fresh = self.make_controller()  # новый запуск Capri
        self.assertEqual(fresh.members, ())
        self.assertEqual(self._registry_paths(), [])

    def test_prune_survives_unwritable_registry(self) -> None:
        """Capri с флешки «только чтение»: вычёркивание живёт в памяти и повторяется позже."""
        documents = self.h.in_home("Documents")
        self.assertTrue(self.controller.spawn(documents))
        self.assertTrue(remove_tree(os.path.join(documents, "Capri")))
        with patch.object(ColonyRegistry, "save", side_effect=PermissionError("только чтение")):
            with patch("builtins.print") as out:
                controller = self.make_controller()
                self.assertEqual(controller.members, ())
                self.assertEqual(controller.members, ())  # повторно в запись не упираемся
        self.assertEqual(out.call_count, 1)
        self.assertNotEqual(self._registry_paths(), [], "запись осталась в файле")
        # Запись снова возможна (другой носитель, снятый запрет) — вычёркивание повторяется.
        again = self.make_controller()
        self.assertEqual(again.members, ())
        self.assertEqual(self._registry_paths(), [])

    def test_menu_count_follows_disk(self) -> None:
        """Надпись для меню берётся с диска, а не из файла реестра."""
        documents = self.h.in_home("Documents")
        self.assertTrue(self.controller.spawn(documents))
        self.assertEqual(colony_actions.recall_label(self.controller), "🧹 Собрать колонию (1)")
        self.assertTrue(remove_tree(os.path.join(documents, "Capri")))
        self.assertEqual(colony_actions.recall_label(self.controller), "🧹 Собрать колонию")

    def test_busy_blocks_second_job(self) -> None:
        parked: list = []
        controller = self.make_controller(runner=parked.append)
        documents = self.h.in_home("Documents")
        self.assertTrue(controller.spawn(documents))
        self.assertTrue(controller.busy)
        self.assertEqual(len(parked), 1)
        other = self.h.in_home("Documents2")
        os.makedirs(other)
        self.assertFalse(controller.spawn(other))
        self.assertFalse(controller.recall_all())
        self.assertEqual(controller.check(documents).code, BUSY)
        self.assertIn("закончила", self.refused[-1])

        parked[0].run()  # «фоновая» работа выполнена
        self.assertFalse(controller.busy)
        self.assertEqual(len(controller.members), 1)
        self.assertEqual(self.spawned, [os.path.join(documents, "Capri")])

    def test_failed_copy_explains_and_registers_nothing(self) -> None:
        """Ошибка копирования приходит сигналом, а не исключением в GUI-потоке."""

        def broken(app_dir, target, kind, progress=None, should_cancel=None):
            raise OSError("диск полный")

        controller = self.make_controller(copier=broken)
        documents = self.h.in_home("Documents")
        controller.spawn(documents)
        self.assertEqual(len(self.refused), 1)
        self.assertIn("диск полный", self.refused[0])
        self.assertEqual(controller.members, ())
        self.assertFalse(controller.busy)

    def test_progress_reports_files(self) -> None:
        seen: list[tuple[int, int]] = []
        self.controller.progress.connect(lambda done, total: seen.append((done, total)))
        self.assertTrue(self.controller.spawn(self.h.in_home("Documents")))
        self.assertTrue(seen)
        self.assertEqual(seen[-1][0], seen[-1][1])


if __name__ == "__main__":
    unittest.main()
