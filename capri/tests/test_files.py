"""Тесты файловой системы: FileManager, блоклист, FileDropHandler.

Запуск:
    python -m unittest tests.test_files -v
"""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from files.manager import PERMANENT, FileAccessError, FileManager, SYSTEM_PATHS


def make_fake_bin() -> "FakeBin":
    """Корзина для тестов в отдельной временной папке."""
    return FakeBin(tempfile.mkdtemp(prefix="capri_fake_bin_"))


class FakeBin:
    """Корзина для тестов: «удалённое» переносится сюда, как в настоящую.

    Настоящую корзину Windows тесты не трогают: в ней остаются только файлы,
    которые удалил сам пользователь.
    """

    def __init__(self, root: str) -> None:
        self.root = root
        os.makedirs(root, exist_ok=True)
        self.items: list = []

    def __call__(self, path: str) -> None:
        target = os.path.join(self.root, os.path.basename(path))
        os.replace(path, target)
        self.items.append(target)


class TestFileManagerBasic(unittest.TestCase):
    """Базовые операции FileManager без блоклиста."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.bin = make_fake_bin()
        self.fm = FileManager(workspace=self.tmp, recycler=self.bin)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.bin.root, ignore_errors=True)

    def test_create_and_read(self):
        path = self.fm.create_file("hello.txt", "world")
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.fm.read_text("hello.txt"), "world")

    def test_write_text(self):
        self.fm.write_text("sub/file.txt", "capri")
        self.assertEqual(self.fm.read_text("sub/file.txt"), "capri")

    def test_rename(self):
        self.fm.create_file("a.txt", "x")
        dst = self.fm.rename("a.txt", "b.txt")
        self.assertTrue(os.path.exists(dst))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "a.txt")))

    def test_move_file_and_into_dir(self):
        src = self.fm.create_file("m.txt", "move me")
        target_dir = os.path.join(self.tmp, "dest")
        os.makedirs(target_dir)
        moved = self.fm.move(src, target_dir)
        self.assertEqual(os.path.dirname(moved), target_dir)
        self.assertEqual(self.fm.read_text(moved), "move me")
        self.assertFalse(os.path.exists(src))

    def test_move_rejects_self_subfolder(self):
        src_dir = self.fm.create_dir("folder")
        with self.assertRaises(ValueError):
            self.fm.move(src_dir, os.path.join(src_dir, "inner"))

    def test_move_rejects_existing_target(self):
        src = self.fm.create_file("one.txt", "1")
        dst = self.fm.create_file("two.txt", "2")
        with self.assertRaises(FileExistsError):
            self.fm.move(src, dst)

    def test_delete_goes_to_recycle_bin(self):
        self.fm.create_file("del.txt")
        self.assertTrue(self.fm.delete("del.txt"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "del.txt")))
        self.assertEqual(self.bin.items, [os.path.join(self.bin.root, "del.txt")])
        self.assertTrue(os.path.exists(os.path.join(self.bin.root, "del.txt")))

    def test_delete_nonexistent(self):
        self.assertFalse(self.fm.delete("ghost.txt"))
        self.assertEqual(self.bin.items, [])

    def test_copy_file(self):
        self.fm.create_file("src.txt", "copy me")
        self.fm.copy("src.txt", "dst.txt")
        self.assertEqual(self.fm.read_text("dst.txt"), "copy me")

    def test_copy_dir(self):
        src = os.path.join(self.tmp, "srcdir")
        os.makedirs(src)
        with open(os.path.join(src, "f.txt"), "w") as f:
            f.write("nested")
        self.fm.copy(src, os.path.join(self.tmp, "dstdir"))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "dstdir", "f.txt")))

    def test_list_dir(self):
        self.fm.create_file("a.txt")
        self.fm.create_file("b.txt")
        items = self.fm.list_dir()
        names = [i["name"] for i in items]
        self.assertIn("a.txt", names)
        self.assertIn("b.txt", names)

    def test_metadata_text_file(self):
        self.fm.create_file("info.txt", "line1\nline2\n")
        meta = self.fm.metadata("info.txt")
        self.assertIn("имя", meta)
        self.assertIn("размер", meta)
        self.assertIn("превью", meta)
        self.assertIn("line1", meta["превью"])

    def test_metadata_dir(self):
        subdir = os.path.join(self.tmp, "mydir")
        os.makedirs(subdir)
        meta = self.fm.metadata(subdir)
        self.assertEqual(meta["тип"], "папка")
        self.assertIn("содержимое", meta)

    def test_metadata_sha256(self):
        self.fm.create_file("check.txt", "abc")
        meta = self.fm.metadata("check.txt")
        self.assertIn("sha256", meta)
        self.assertTrue(meta["sha256"].endswith("…"))

    def test_is_blocked_false_for_normal(self):
        self.fm.create_file("x.txt")
        path = os.path.join(self.tmp, "x.txt")
        self.assertFalse(self.fm.is_blocked(path))

    def test_absolute_path_outside_workspace(self):
        """Абсолютный путь вне workspace — разрешён, если не системный."""
        other_tmp = tempfile.mkdtemp()
        try:
            test_file = os.path.join(other_tmp, "test.txt")
            with open(test_file, "w") as f:
                f.write("outside")
            meta = self.fm.metadata(test_file)
            self.assertEqual(meta["имя"], "test.txt")
        finally:
            import shutil
            shutil.rmtree(other_tmp, ignore_errors=True)


class TestFileManagerSystemBlock(unittest.TestCase):
    """Системные пути должны быть заблокированы."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.fm = FileManager(workspace=self.tmp)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_system_path_blocked(self):
        """Первый системный путь должен быть заблокирован."""
        if not SYSTEM_PATHS:
            self.skipTest("Нет системных путей на этой платформе")
        sys_path = SYSTEM_PATHS[0]
        # Восстанавливаем оригинальный регистр через os.environ или хардкод
        if sys.platform == "win32":
            test_path = "C:\\Windows\\System32"
        else:
            test_path = "/etc/passwd"
        with self.assertRaises(FileAccessError):
            self.fm.metadata(test_path)

    def test_system_path_is_blocked_method(self):
        if sys.platform == "win32":
            self.assertTrue(self.fm.is_blocked("C:\\Windows\\system32\\kernel32.dll"))
        else:
            self.assertTrue(self.fm.is_blocked("/etc/passwd"))

    def test_system_path_block_reason(self):
        if sys.platform == "win32":
            reason = self.fm.block_reason("C:\\Windows\\regedit.exe")
        else:
            reason = self.fm.block_reason("/usr/bin/python3")
        self.assertIsNotNone(reason)
        self.assertIn("системная", reason)

    def test_readonly_ext_blocked_for_write(self):
        path = os.path.join(self.tmp, "test.exe")
        with self.assertRaises(FileAccessError):
            self.fm.create_file(path, "")

    def test_readonly_ext_allowed_for_read(self):
        """Чтение .exe — разрешено (если файл существует и не в системной папке)."""
        path = os.path.join(self.tmp, "test.exe")
        # Создаём байтами (обход _safe_write)
        with open(path, "wb") as f:
            f.write(b"MZ")
        # metadata должна пройти через _safe_read (разрешено)
        meta = self.fm.metadata(path)
        self.assertEqual(meta["имя"], "test.exe")


class TestFileManagerUserBlock(unittest.TestCase):
    """Пользовательский блоклист."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.blocked_dir = tempfile.mkdtemp()
        self.fm = FileManager(workspace=self.tmp, blocked_paths=[self.blocked_dir])

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.blocked_dir, ignore_errors=True)

    def test_blocked_dir_raises(self):
        path = os.path.join(self.blocked_dir, "secret.txt")
        with open(path, "w") as f:
            f.write("secret")
        with self.assertRaises(FileAccessError):
            self.fm.metadata(path)

    def test_blocked_dir_is_blocked(self):
        self.assertTrue(self.fm.is_blocked(self.blocked_dir))

    def test_blocked_dir_block_reason(self):
        reason = self.fm.block_reason(self.blocked_dir)
        self.assertIsNotNone(reason)
        self.assertIn("пользователем", reason)

    def test_blocked_subpath_is_blocked(self):
        subpath = os.path.join(self.blocked_dir, "sub", "deep.txt")
        self.assertTrue(self.fm.is_blocked(subpath))

    def test_normal_path_not_blocked(self):
        path = os.path.join(self.tmp, "open.txt")
        self.assertFalse(self.fm.is_blocked(path))

    def test_set_blocked_paths_updates(self):
        new_blocked = tempfile.mkdtemp()
        try:
            self.fm.set_blocked_paths([new_blocked])
            # старый blocked_dir теперь разблокирован
            self.assertFalse(self.fm.is_blocked(self.blocked_dir))
            # новый — заблокирован
            self.assertTrue(self.fm.is_blocked(new_blocked))
        finally:
            import shutil
            shutil.rmtree(new_blocked, ignore_errors=True)

    def test_empty_blocked_paths(self):
        self.fm.set_blocked_paths([])
        # После сброса всё открыто (кроме системных)
        self.assertFalse(self.fm.is_blocked(self.blocked_dir))

    def test_blocked_write_raises(self):
        path = os.path.join(self.blocked_dir, "new.txt")
        with self.assertRaises(FileAccessError):
            self.fm.create_file(path, "data")


class TestFileDropHandlerMock(unittest.TestCase):
    """Тесты FileDropHandler без Qt (мокаем QMimeData)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.blocked = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.blocked, ignore_errors=True)

    def _make_handler(self, blocked=()):
        from files.drop_handler import FileDropHandler

        class FakeState:
            file_blocked_paths = list(blocked)
            user_name = "Тест"

        said = []
        noticed = []
        handler = FileDropHandler(
            state=FakeState(),
            say_fn=lambda cat: said.append(cat),
            notice_fn=lambda text, ms: noticed.append(text),
        )
        return handler, said, noticed

    def _make_mime(self, path: str):
        """Мок QMimeData с одним локальным файлом."""
        class FakeUrl:
            def __init__(self, p):
                self._p = p
            def isLocalFile(self):
                return True
            def toLocalFile(self):
                return self._p

        class FakeMime:
            def __init__(self, p):
                self._path = p
            def urls(self):
                return [FakeUrl(self._path)]
            def hasUrls(self):
                return True

        return FakeMime(path)

    def test_drop_text_file(self):
        txt = os.path.join(self.tmp, "readme.txt")
        with open(txt, "w", encoding="utf-8") as f:
            f.write("Hello, Capri!\n")
        handler, said, noticed = self._make_handler()
        handler.handle_drop(self._make_mime(txt))
        self.assertTrue(len(noticed) > 0)
        self.assertIn("readme.txt", noticed[0])
        # Категория — file_text или file
        self.assertTrue(any(c.startswith("file") for c in said))

    def test_drop_blocked_path(self):
        blocked_file = os.path.join(self.blocked, "private.txt")
        with open(blocked_file, "w") as f:
            f.write("private")
        handler, said, noticed = self._make_handler(blocked=[self.blocked])
        handler.handle_drop(self._make_mime(blocked_file))
        # Должно быть уведомление о блокировке
        self.assertTrue(any("блок" in n.lower() or "🚫" in n for n in noticed))
        self.assertIn("file_blocked", said)

    def test_drop_nonexistent(self):
        path = os.path.join(self.tmp, "ghost.txt")
        handler, said, noticed = self._make_handler()
        handler.handle_drop(self._make_mime(path))
        self.assertTrue(len(noticed) > 0)

    def test_can_accept_normal(self):
        txt = os.path.join(self.tmp, "ok.txt")
        with open(txt, "w") as f:
            f.write("x")
        handler, _, _ = self._make_handler()
        self.assertTrue(handler.can_accept(self._make_mime(txt)))

    def test_can_accept_blocked(self):
        blocked_file = os.path.join(self.blocked, "no.txt")
        with open(blocked_file, "w") as f:
            f.write("x")
        handler, _, _ = self._make_handler(blocked=[self.blocked])
        self.assertFalse(handler.can_accept(self._make_mime(blocked_file)))

    def test_refresh_blocked(self):
        txt = os.path.join(self.tmp, "open.txt")
        with open(txt, "w") as f:
            f.write("x")

        class FakeState:
            file_blocked_paths = [self.tmp]
            user_name = "Тест"

        from files.drop_handler import FileDropHandler
        handler = FileDropHandler(
            state=FakeState(),
            say_fn=lambda c: None,
            notice_fn=lambda t, ms: None,
        )
        # После создания — заблокировано
        self.assertFalse(handler.can_accept(self._make_mime(txt)))
        # Обновляем блоклист — снимаем блок
        FakeState.file_blocked_paths = []
        handler.state.file_blocked_paths = []
        handler.refresh_blocked()
        self.assertTrue(handler.can_accept(self._make_mime(txt)))


class TestCapriStateFilePaths(unittest.TestCase):
    """file_blocked_paths в CapriState: сохранение и загрузка."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.state_path = os.path.join(self.tmp, "state.json")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_default_empty(self):
        from core.state import CapriState
        state = CapriState()
        self.assertEqual(state.file_blocked_paths, [])

    def test_save_and_load(self):
        from core.state import CapriState
        state = CapriState()
        state.file_blocked_paths = ["/some/path", "C:\\secret"]
        state.save(self.state_path)
        loaded = CapriState.load(self.state_path)
        self.assertEqual(loaded.file_blocked_paths, ["/some/path", "C:\\secret"])

    def test_load_missing_key_defaults_to_empty(self):
        """Старый state.json без file_blocked_paths — не падает."""
        import json
        old = {"size": 240, "perch_enabled": True}
        with open(self.state_path, "w") as f:
            json.dump(old, f)
        from core.state import CapriState
        state = CapriState.load(self.state_path)
        self.assertEqual(state.file_blocked_paths, [])

    def test_load_non_list_becomes_empty(self):
        """Испорченный state.json — не падает."""
        import json
        broken = {"file_blocked_paths": "not a list"}
        with open(self.state_path, "w") as f:
            json.dump(broken, f)
        from core.state import CapriState
        state = CapriState.load(self.state_path)
        self.assertEqual(state.file_blocked_paths, [])


class TestVoiceFileController(unittest.TestCase):
    """Тесты голосовых файловых операций (без Qt-диалогов)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.workspace = os.path.join(self.tmp, "ws")
        self.other_dir = os.path.join(self.tmp, "other")
        self.blocked_dir = os.path.join(self.tmp, "blocked")
        self.bin = make_fake_bin()
        os.makedirs(self.workspace, exist_ok=True)
        os.makedirs(self.other_dir, exist_ok=True)
        os.makedirs(self.blocked_dir, exist_ok=True)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.bin.root, ignore_errors=True)

    def _make_controller(
        self,
        mood=80,
        blocked=(),
        pick_file=None,
        pick_dir=None,
        confirm=None,
        prompt_text=None,
        rng_val=0.99,
    ):
        from core.state import CapriState
        from files.drop_handler import FileDropHandler
        from files.voice_actions import VoiceFileController

        class FixedRng:
            def random(self):
                return rng_val

        state = CapriState(mood=mood, file_blocked_paths=list(blocked))
        said = []
        noticed = []
        opened = []
        drop = FileDropHandler(
            state=state,
            say_fn=lambda cat: said.append(cat),
            notice_fn=lambda text, ms: noticed.append(text),
            rng=FixedRng(),
            recycler=self.bin,
        )
        ctrl = VoiceFileController(
            drop_handler=drop,
            workspace=self.workspace,
            say_fn=lambda cat: said.append(cat),
            notice_fn=lambda text, ms: noticed.append(text),
            open_dir_fn=lambda: opened.append(True),
            pick_file_fn=pick_file or (lambda _t, _s: None),
            pick_dir_fn=pick_dir or (lambda _t, _s: None),
            confirm_fn=confirm or (lambda _t, _m: False),
            prompt_text_fn=prompt_text or (lambda _t, _l, d: (d, False)),
        )
        return ctrl, drop, said, noticed, opened

    def test_delete_requires_confirmation(self):
        target = os.path.join(self.workspace, "keep.txt")
        with open(target, "w", encoding="utf-8") as f:
            f.write("data")
        ctrl, drop, said, _noticed, _ = self._make_controller(confirm=lambda _t, _m: False)
        drop.last_path = target
        self.assertFalse(ctrl.delete_file())
        self.assertTrue(os.path.exists(target))
        self.assertEqual(drop.last_path, target)

    def test_delete_last_path_with_confirm(self):
        target = os.path.join(self.workspace, "bye.txt")
        with open(target, "w", encoding="utf-8") as f:
            f.write("data")
        ctrl, drop, said, _noticed, _ = self._make_controller(confirm=lambda _t, _m: True)
        drop.last_path = target
        self.assertTrue(ctrl.delete_file())
        self.assertFalse(os.path.exists(target))
        self.assertIsNone(drop.last_path)
        self.assertIn("file_delete", said)
        # Файл не стёрт, а лежит в корзине — его можно вернуть.
        self.assertEqual(self.bin.items, [os.path.join(self.bin.root, "bye.txt")])
        self.assertTrue(os.path.exists(self.bin.items[0]))

    def test_delete_picks_file_when_no_last_path(self):
        target = os.path.join(self.workspace, "picked.txt")
        with open(target, "w", encoding="utf-8") as f:
            f.write("x")
        ctrl, _drop, said, _noticed, _ = self._make_controller(
            pick_file=lambda _t, _s: target,
            confirm=lambda _t, _m: True,
        )
        self.assertTrue(ctrl.delete_file())
        self.assertFalse(os.path.exists(target))
        self.assertIn("file_delete", said)

    def test_delete_blocks_protected_path_and_readonly_ext(self):
        blocked_file = os.path.join(self.blocked_dir, "secret.txt")
        with open(blocked_file, "w") as f:
            f.write("secret")
        exe_file = os.path.join(self.workspace, "app.exe")
        with open(exe_file, "wb") as f:
            f.write(b"MZ")

        confirm_calls = []
        ctrl, drop, said, _noticed, _ = self._make_controller(
            blocked=[self.blocked_dir],
            confirm=lambda _t, _m: confirm_calls.append(True) or True,
        )
        drop.last_path = blocked_file
        self.assertFalse(ctrl.delete_file())
        self.assertTrue(os.path.exists(blocked_file))
        self.assertEqual(confirm_calls, [])
        self.assertIn("file_blocked", said)

        drop.last_path = exe_file
        self.assertFalse(ctrl.delete_file())
        self.assertTrue(os.path.exists(exe_file))
        self.assertEqual(confirm_calls, [])

    def test_move_file_updates_last_path(self):
        src = os.path.join(self.workspace, "doc.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("hello")
        ctrl, drop, said, _noticed, _ = self._make_controller(
            pick_dir=lambda _t, _s: self.other_dir,
        )
        drop.last_path = src
        self.assertTrue(ctrl.move_file())
        moved = os.path.join(self.other_dir, "doc.txt")
        self.assertFalse(os.path.exists(src))
        self.assertTrue(os.path.exists(moved))
        self.assertEqual(drop.last_path, moved)
        self.assertIn("file_move", said)

    def test_move_blocks_into_blocked_dir(self):
        src = os.path.join(self.workspace, "doc.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("hello")
        ctrl, drop, said, _noticed, _ = self._make_controller(
            blocked=[self.blocked_dir],
            pick_dir=lambda _t, _s: self.blocked_dir,
        )
        drop.last_path = src
        self.assertFalse(ctrl.move_file())
        self.assertTrue(os.path.exists(src))
        self.assertIn("file_blocked", said)

    def test_rename_file_and_reject_slashes(self):
        src = os.path.join(self.workspace, "old.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("text")

        ctrl_bad, drop_bad, _, noticed_bad, _ = self._make_controller(
            prompt_text=lambda _t, _l, _d: ("sub/new.txt", True),
        )
        drop_bad.last_path = src
        self.assertFalse(ctrl_bad.rename_file())
        self.assertTrue(any("слэш" in m.lower() for m in noticed_bad))

        ctrl, drop, said, _noticed, _ = self._make_controller(
            prompt_text=lambda _t, _l, _d: ("new.txt", True),
        )
        drop.last_path = src
        self.assertTrue(ctrl.rename_file())
        new_path = os.path.join(self.workspace, "new.txt")
        self.assertFalse(os.path.exists(src))
        self.assertTrue(os.path.exists(new_path))
        self.assertEqual(drop.last_path, new_path)
        self.assertIn("file_move", said)

    def test_copy_file_same_dir_adds_copy_suffix(self):
        src = os.path.join(self.workspace, "note.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("abc")
        ctrl, drop, said, _noticed, _ = self._make_controller(
            pick_dir=lambda _t, _s: self.workspace,
        )
        drop.last_path = src
        self.assertTrue(ctrl.copy_file())
        copied = os.path.join(self.workspace, "note_copy.txt")
        self.assertTrue(os.path.exists(src))
        self.assertTrue(os.path.exists(copied))
        self.assertIn("file_create", said)

    def test_create_file_in_workspace_and_blocks_traversal(self):
        ctrl_bad, _, _, noticed_bad, _ = self._make_controller(
            prompt_text=lambda _t, _l, _d: ("../escape.txt", True),
        )
        self.assertFalse(ctrl_bad.create_file())
        self.assertTrue(any("рабочей" in m.lower() for m in noticed_bad))

        ctrl, drop, said, _noticed, _ = self._make_controller(
            prompt_text=lambda _t, _l, _d: ("fresh.txt", True),
        )
        self.assertTrue(ctrl.create_file())
        created = os.path.join(self.workspace, "fresh.txt")
        self.assertTrue(os.path.exists(created))
        self.assertEqual(drop.last_path, created)
        self.assertIn("file_create", said)

    def test_select_info_and_workspace(self):
        sample = os.path.join(self.workspace, "readme.txt")
        with open(sample, "w", encoding="utf-8") as f:
            f.write("hello")
        ctrl, drop, said, noticed, opened = self._make_controller(
            pick_file=lambda _t, _s: sample,
        )
        self.assertTrue(ctrl.select_file())
        self.assertEqual(drop.last_path, sample)
        self.assertTrue(any("readme.txt" in n for n in noticed))

        noticed.clear()
        self.assertTrue(ctrl.show_info())
        self.assertTrue(any("readme.txt" in n for n in noticed))

        self.assertTrue(ctrl.open_workspace())
        self.assertEqual(opened, [True])

    def test_bad_mood_can_refuse_voice_file_ops(self):
        src = os.path.join(self.workspace, "victim.txt")
        with open(src, "w") as f:
            f.write("stay")
        ctrl, drop, said, _noticed, _ = self._make_controller(
            mood=10,
            confirm=lambda _t, _m: True,
            rng_val=0.1,
        )
        drop.last_path = src
        self.assertFalse(ctrl.delete_file())
        self.assertTrue(os.path.exists(src))
        self.assertIn("file_bad_mood", said)
        self.assertEqual(self.bin.items, [])


class TestRecycleBin(unittest.TestCase):
    """Удаление в корзину. Системный вызов подменяем: корзину Windows не трогаем."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.bin = make_fake_bin()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.bin.root, ignore_errors=True)

    def test_recycler_refusal_keeps_file(self):
        def locked(path):
            raise PermissionError("корзина заперта")

        fm = FileManager(workspace=self.tmp, recycler=locked)
        path = fm.create_file("keep.txt", "data")
        with self.assertRaises(PermissionError):
            fm.delete(path)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(fm.read_text(path), "data")

    def test_recycler_must_actually_remove_the_file(self):
        fm = FileManager(workspace=self.tmp, recycler=lambda path: None)  # ничего не делает
        path = fm.create_file("ghost.txt")
        with self.assertRaises(OSError):
            fm.delete(path)
        self.assertTrue(os.path.exists(path))

    def test_folder_goes_to_bin_as_a_whole(self):
        fm = FileManager(workspace=self.tmp, recycler=self.bin)
        folder = fm.create_dir("notes")
        with open(os.path.join(folder, "a.txt"), "w", encoding="utf-8") as f:
            f.write("a")
        self.assertTrue(fm.delete("notes"))
        self.assertFalse(os.path.exists(folder))
        self.assertTrue(os.path.exists(os.path.join(self.bin.root, "notes", "a.txt")))

    def test_permanent_mode_bypasses_the_bin(self):
        fm = FileManager(workspace=self.tmp, recycler=PERMANENT)
        path = fm.create_file("gone.txt")
        self.assertTrue(fm.delete(path))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.bin.items, [])

    def test_blocked_paths_never_reach_the_recycler(self):
        import shutil
        locked_dir = tempfile.mkdtemp(prefix="capri_locked_")
        try:
            fm = FileManager(workspace=self.tmp, blocked_paths=[locked_dir], recycler=self.bin)
            secret = os.path.join(locked_dir, "secret.txt")
            with open(secret, "w", encoding="utf-8") as f:
                f.write("top secret")
            with self.assertRaises(FileAccessError):
                fm.delete(secret)
            self.assertTrue(os.path.exists(secret))
            self.assertEqual(self.bin.items, [])
        finally:
            shutil.rmtree(locked_dir, ignore_errors=True)

    @unittest.skipUnless(sys.platform == "win32", "корзина — только Windows")
    def test_default_on_windows_is_the_recycle_bin(self):
        import files.manager as manager

        with patch.object(manager, "_send_to_recycle_bin", side_effect=self.bin) as send:
            fm = FileManager(workspace=self.tmp)
            path = fm.create_file("doc.txt")
            self.assertTrue(fm.delete(path))
        send.assert_called_once_with(path)
        self.assertEqual(self.bin.items, [os.path.join(self.bin.root, "doc.txt")])

    @unittest.skipUnless(sys.platform == "win32", "корзина — только Windows")
    def test_remote_drive_is_refused(self):
        import files.manager as manager

        with patch.object(manager, "_drive_is_local", return_value=False):
            fm = FileManager(workspace=self.tmp)
            path = fm.create_file("net.txt", "data")
            with self.assertRaises(OSError):
                fm.delete(path)
        self.assertTrue(os.path.exists(path))

    def test_other_systems_have_no_bin(self):
        import files.manager as manager

        with patch.object(sys, "platform", "linux"):
            self.assertIsNone(manager.default_recycler(os.path.join(self.tmp, "doc.txt")))

    @unittest.skipUnless(sys.platform == "win32", "SHFileOperation — только Windows")
    def test_shell_call_carries_double_null_path_and_safe_flags(self):
        import ctypes
        import files.manager as manager

        full = os.path.abspath(os.path.join(self.tmp, "target with пробел.txt"))
        with open(full, "w", encoding="utf-8") as f:
            f.write("data")
        seen = {}

        def shell(byref_op):
            # Настоящий ctypes сам превращает byref в структуру; подмене помогаем.
            op = byref_op._obj
            seen["func"] = op.wFunc
            seen["flags"] = op.fFlags
            # Читаем строку по указателю из самого поля pFrom: значение
            # op.pFrom — уже Python-строка, по нему двойной нуль не проверить.
            field = ctypes.addressof(op) + type(op).pFrom.offset
            pointer = ctypes.c_void_p.from_address(field).value
            buffer = (ctypes.c_wchar * (len(full) + 4)).from_address(pointer)
            seen["raw"] = buffer[:]
            os.replace(full, os.path.join(self.bin.root, "moved.txt"))
            return 0

        with patch.object(ctypes.windll.shell32, "SHFileOperationW", shell):
            manager._send_to_recycle_bin(full)

        self.assertEqual(seen["func"], 3)  # FO_DELETE
        # FOF_ALLOWUNDO: убрать в корзину; FOF_WANTNUKEWARNING: не стирать молча.
        self.assertTrue(seen["flags"] & 0x0040)
        self.assertTrue(seen["flags"] & 0x4000)
        # Путь — абсолютный, с двойным нулём в конце, как требует SHFileOperation.
        self.assertEqual(seen["raw"][: len(full)], full)
        self.assertTrue(seen["raw"].endswith("\0\0"))

    @unittest.skipUnless(sys.platform == "win32", "SHFileOperation — только Windows")
    def test_declined_or_failed_shell_call_raises(self):
        import ctypes
        import files.manager as manager

        for outcome in ({"aborted": 1, "code": 0}, {"aborted": 0, "code": 0x78}):
            with self.subTest(outcome=outcome):
                full = os.path.abspath(os.path.join(self.tmp, "keep.txt"))
                with open(full, "w", encoding="utf-8") as f:
                    f.write("data")

                def shell(byref_op, outcome=outcome):
                    byref_op._obj.fAnyOperationsAborted = outcome["aborted"]
                    return outcome["code"]

                with patch.object(ctypes.windll.shell32, "SHFileOperationW", shell):
                    with self.assertRaises(OSError):
                        manager._send_to_recycle_bin(full)
                self.assertTrue(os.path.exists(full))


if __name__ == "__main__":
    unittest.main()
