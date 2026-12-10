"""Быстрые unit-тесты без GUI: геометрия, состояние, классификатор окон.

Запуск из папки capri:

    python -m unittest discover -s tests -v

Тесты не создают QApplication и не трогают Win32: только чистые формулы.
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QGuiApplication

from core.state import (
    BACKGROUND_SKIPPED_FIELDS,
    VOLATILE_FIELDS,
    CapriState,
    MAX_SIZE,
    MIN_SIZE,
    needs_save,
)
from events.idle_tracker import AWAKE, ASLEEP, DROWSY, IdleTracker
from events.perch_controller import physical_to_logical
from overlay.animator import (
    CLIP_FALLBACK,
    CLIP_TABLE,
    LOOPING_CLIPS,
    LYING_CLIPS,
    LIE_HEIGHT,
    LIE_RIGHT,
    LIE_SCALE,
    LIE_SHIFT_Y,
    SIT_X,
    SIT_Y,
    Animator,
    HELD_FRAMES,
    Clip,
    art_source,
    lie_spot,
)
from overlay.walker import STEP_FRAMES, is_footstep

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")


class WindowGeometryTest(unittest.TestCase):
    def test_window_size_formula(self) -> None:
        for size in (140, 170, 200, 240, 280, 320, 380, 440, 500, 560):
            with self.subTest(size=size):
                width, height = Animator.window_size_for(size)
                self.assertEqual(width, math.ceil(0.77 * size + 16))
                self.assertEqual(height, math.ceil(1.16 * size + 16))

    def test_known_size_240(self) -> None:
        self.assertEqual(Animator.window_size_for(240), (201, 295))

    def test_hip_is_sit_point(self) -> None:
        for size in (140, 240, 560):
            with self.subTest(size=size):
                hip = Animator.hip_for(size, facing_left=False)
                centre = Animator.centre_for(size)
                self.assertAlmostEqual(hip.x() - centre.x(), size * (SIT_X - 0.5), places=6)
                self.assertAlmostEqual(hip.y() - centre.y(), size * (SIT_Y - 0.5), places=6)

    def test_left_hip_is_mirrored(self) -> None:
        right = Animator.hip_for(240, facing_left=False)
        left = Animator.hip_for(240, facing_left=True)
        centre_x = Animator.centre_for(240).x()
        self.assertAlmostEqual(left.x() + right.x(), 2.0 * centre_x, places=6)
        self.assertAlmostEqual(left.y(), right.y(), places=6)

    def test_pose_headroom(self) -> None:
        # Числа сняты со старого расчёта через body_rect(): сидя Капри ниже,
        # поэтому у верхнего края экрана ей нужно меньше места, чем идущей.
        self.assertEqual(Animator.pose_headroom(240, "perch"), 168)
        self.assertEqual(Animator.pose_headroom(240, "walk"), 203)
        # Неизвестный клип считается по idle; нулевой размер не даёт отрицательного запаса.
        self.assertEqual(
            Animator.pose_headroom(240, "нет такого клипа"),
            Animator.pose_headroom(240, "idle"),
        )
        self.assertEqual(Animator.pose_headroom(0, "walk"), 0)

    def test_pose_headroom_grows_with_size(self) -> None:
        values = [Animator.pose_headroom(size, "walk") for size in (140, 240, 380, 560)]
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[-1], math.ceil(560 * (SIT_Y - 0.5 + 1.11 / 2) - 1e-9))

    def test_lying_constants_match_original(self) -> None:
        # cross/Moves.cs: LieScale, LieHeight, LieShiftY, LieRight.
        self.assertAlmostEqual(LIE_SCALE, 0.85)
        self.assertAlmostEqual(LIE_HEIGHT, 250.0 / 384.0 * 0.85)
        self.assertAlmostEqual(LIE_SHIFT_Y, (0.79 - 0.5) * 0.15 + 94.0 / 384.0 * 0.85)
        self.assertAlmostEqual(LIE_RIGHT, 0.5 + (0.806 - 0.5) * 0.85)

    def test_lying_window_is_wider_and_anchor_moves_to_legs(self) -> None:
        sitting = Animator.window_size_for(240)
        lying = Animator.window_size_for(240, lying=True)
        # Окно — во весь размер персонажа вместо 0.77; высота та же.
        self.assertEqual(lying, (256, sitting[1]))
        # Точка опоры лёжа — как SitAcross в оригинале: LieRight, влево — зеркально.
        right = Animator.hip_for(240, facing_left=False, lying=True)
        left = Animator.hip_for(240, facing_left=True, lying=True)
        centre_x = Animator.centre_for(240, lying=True).x()
        self.assertAlmostEqual(right.x() - centre_x, 240 * (LIE_RIGHT - 0.5), places=6)
        self.assertAlmostEqual(left.x() + right.x(), 2.0 * centre_x, places=6)
        # По высоте опора не меняется: тело лежит на той же кромке, что и бедро.
        self.assertAlmostEqual(left.y(), right.y(), places=6)
        self.assertAlmostEqual(right.y(), Animator.hip_for(240, False).y(), places=6)

    def test_lying_needs_less_room_above_the_ledge(self) -> None:
        for size in (140, 240, 560):
            with self.subTest(size=size):
                # room = SitY - (0.5 + LieShiftY - LieHeight / 2) — как LieDown в оригинале.
                expected = math.ceil(size * (SIT_Y - (0.5 + LIE_SHIFT_Y - LIE_HEIGHT / 2)))
                self.assertEqual(Animator.pose_headroom(size, "laydown"), expected)
        self.assertLess(Animator.pose_headroom(240, "laydown"), Animator.pose_headroom(240, "perch"))


class FacingArtTest(unittest.TestCase):
    """Какой лист показывать и зеркалить ли его (без Qt — только решение)."""

    def test_left_sheet_only_facing_left_and_always_mirrored(self) -> None:
        self.assertEqual(art_source(has_left=True, facing_left=False), (False, False))
        self.assertEqual(art_source(has_left=True, facing_left=True), (True, True))

    def test_without_left_sheet_the_base_is_mirrored(self) -> None:
        self.assertEqual(art_source(has_left=False, facing_left=True), (False, True))
        self.assertEqual(art_source(has_left=False, facing_left=False), (False, False))

    def test_sheets_with_and_without_left_art(self) -> None:
        for name in ("perch", "idle", "perch_talk", *sorted(LYING_CLIPS)):
            with self.subTest(clip=name):
                self.assertTrue(Clip(name, ASSETS).has_left(), "нет листа _flipped")
        for name in ("walk", "dance", "dangle"):
            with self.subTest(clip=name):
                self.assertFalse(Clip(name, ASSETS).has_left())

    def test_left_sheet_shares_cells_with_the_base(self) -> None:
        # Лист _flipped нарисован на тех же клетках и зеркалится вместе с телом.
        clip = Clip("perch", ASSETS)
        base = clip.frame(0, left=False)
        left = clip.frame(0, left=True)
        self.assertEqual(base.size, left.size)
        self.assertNotEqual(base.tobytes(), left.tobytes())

    def test_clip_table_matches_sheets(self) -> None:
        # Число кадров должно делить ширину листа нацело: иначе клип покажется одним кадром.
        from PIL import Image

        from core.paths import sprite

        for name, spec in CLIP_TABLE.items():
            asset = HELD_FRAMES[name][0] if name in HELD_FRAMES else name
            with self.subTest(clip=name), Image.open(sprite(asset)) as sheet:
                self.assertEqual(sheet.width % spec[0], 0)
                self.assertGreater(sheet.width // spec[0], 0)

    def test_new_clips_are_loops_or_transient(self) -> None:
        for name in ("perch_talk", "laydown", "laydown_talk", "laydown_sleep"):
            self.assertIn(name, LOOPING_CLIPS)
        for name in ("laydown_glitch", "laydown_leave", "laydown_blink"):
            self.assertNotIn(name, LOOPING_CLIPS)


class ClipSheetTest(unittest.TestCase):
    """Листы хранятся экономно (с палитрой), а кадры — те же, что при полной загрузке."""

    def test_every_sprite_sheet_belongs_to_a_clip(self) -> None:
        # Ни листа без клипа (лишний вес), ни клипа без листа. perch_sleep —
        # не файл, а удерживаемый кадр perch_blink.
        used = (set(CLIP_TABLE) - set(HELD_FRAMES)) | {asset for asset, _index in HELD_FRAMES.values()}
        used |= set(CLIP_FALLBACK.values())
        sheets = {
            name[:-4]
            for name in os.listdir(os.path.join(ASSETS, "sprites"))
            if name.endswith(".png")
        }
        bases = {
            name[: -len("_flipped")] if name.endswith("_flipped") else name
            for name in sheets
        }
        self.assertEqual(bases, used)

    def test_frames_match_full_rgba_load(self) -> None:
        # Прежде весь лист разворачивался в RGBA и резался на кадры. Теперь лист
        # лежит в исходном режиме, в RGBA идёт только клетка: пиксели обязаны совпасть.
        from PIL import Image

        from core.paths import sprite

        for name in sorted(CLIP_TABLE) + ["perch_sleep"]:
            clip = Clip(name, ASSETS)
            for left in (False, True):
                sheet_path = sprite(clip.asset_name + ("_flipped" if left else ""))
                if not os.path.exists(sheet_path):
                    continue
                with Image.open(sheet_path) as sheet:
                    old = sheet.convert("RGBA")
                width = old.width // clip.count
                with self.subTest(clip=name, left=left):
                    for index in range(clip.count):
                        held = clip.held_index if clip.held else index
                        expected = old.crop((held * width, 0, (held + 1) * width, old.height))
                        frame = clip.frame(index, left)
                        self.assertEqual(frame.mode, "RGBA")
                        self.assertEqual(frame.tobytes(), expected.tobytes(), f"кадр {index}")

    def test_palette_sheets_are_not_expanded(self) -> None:
        # Лист с палитрой — байт на пиксель вместо четырёх: perch это 4 МБ вместо 18.
        clip = Clip("perch", ASSETS)
        self.assertEqual(clip.sheet.mode, "P")
        clip.frame(0, left=True)
        self.assertEqual(clip.left_sheet.mode, "P")


class LieSpotTest(unittest.TestCase):
    """Где лечь на кромке: как LieDown в оригинале."""

    SCREEN = QRect(0, 0, 1920, 1080)

    def test_wide_window_keeps_place_and_facing(self) -> None:
        rect = QRect(400, 300, 800, 600)
        hip = rect.left() + rect.width() * 0.45
        # Обе стороны помещаются и равно близки: Капри не разворачивается.
        self.assertEqual(lie_spot(hip, rect, self.SCREEN, 240, False), (False, round(hip)))
        self.assertEqual(lie_spot(hip, rect, self.SCREEN, 240, True), (True, round(hip)))

    def test_left_screen_edge_makes_her_face_left(self) -> None:
        rect = QRect(0, 300, 300, 600)
        hip = rect.left() + rect.width() * 0.45
        # Смотреть вправо пришлось бы со сдвигом от края: ближе лечь головой вправо.
        self.assertEqual(lie_spot(hip, rect, self.SCREEN, 240, False), (True, round(hip)))

    def test_nearest_feasible_side_wins(self) -> None:
        rect = QRect(1700, 300, 220, 600)
        hip = rect.left() + rect.width() * 0.45
        spot = lie_spot(hip, rect, self.SCREEN, 240, True)
        self.assertEqual(spot, (False, round(hip)))

    def test_too_narrow_window_has_no_room(self) -> None:
        rect = QRect(0, 300, 120, 600)
        self.assertIsNone(lie_spot(54, rect, self.SCREEN, 240, False))
        self.assertIsNone(lie_spot(54, rect, self.SCREEN, 240, True))


class FootstepTest(unittest.TestCase):
    def test_two_steps_per_walk_cycle(self) -> None:
        self.assertEqual(sorted(STEP_FRAMES), [0, 6])
        self.assertEqual(sum(is_footstep("walk", index) for index in range(12)), 2)
        self.assertFalse(is_footstep("perch", 0))
        self.assertFalse(is_footstep("walk", 3))


class IdleTrackerTest(unittest.TestCase):
    """Ступени простоя: бодрствует → ложится → спит. Системный idle подменяем."""

    def _tracker(self, threshold: float = 180.0) -> IdleTracker:
        with patch("events.idle_tracker.get_system_idle_seconds", return_value=0.0):
            tracker = IdleTracker(threshold=threshold, poll=5.0)
        self.signals: list = []
        tracker.drowsy.connect(lambda seconds: self.signals.append("drowsy"))
        tracker.idled.connect(lambda seconds: self.signals.append("idled"))
        tracker.active.connect(lambda seconds: self.signals.append("active"))
        tracker.rested.connect(lambda seconds: self.signals.append("rested"))
        return tracker

    def _idle(self, tracker: IdleTracker, seconds: float) -> None:
        with patch("events.idle_tracker.get_system_idle_seconds", return_value=seconds):
            tracker._tick()

    def test_lies_down_halfway_then_sleeps(self) -> None:
        tracker = self._tracker()
        self._idle(tracker, 0.0)  # первый замер — без сигналов
        self.assertEqual(self.signals, [])
        self._idle(tracker, 89.0)
        self.assertEqual(self.signals, [])
        self._idle(tracker, 90.0)
        self.assertEqual(self.signals, ["drowsy"])
        self._idle(tracker, 120.0)
        self.assertEqual(self.signals, ["drowsy"], "сигнал «лечь» не должен повторяться")
        self._idle(tracker, 180.0)
        self.assertEqual(self.signals, ["drowsy", "idled"])
        self._idle(tracker, 400.0)
        self.assertEqual(self.signals, ["drowsy", "idled"])
        self._idle(tracker, 1.0)
        self.assertEqual(self.signals, ["drowsy", "idled", "active"])
        self.assertEqual(tracker._level, AWAKE)

    def test_return_before_sleep_only_sits_up(self) -> None:
        tracker = self._tracker()
        self._idle(tracker, 0.0)
        self._idle(tracker, 95.0)
        self._idle(tracker, 2.0)
        self.assertEqual(self.signals, ["drowsy", "rested"])
        self._idle(tracker, 1.0)
        self.assertEqual(self.signals, ["drowsy", "rested"], "rested не повторяется")

    def test_short_stir_does_not_count_as_returning(self) -> None:
        tracker = self._tracker()
        self._idle(tracker, 0.0)
        self._idle(tracker, 100.0)
        self._idle(tracker, 95.0)  # шевельнулся, но не проснулся по-настоящему
        self.assertEqual(self.signals, ["drowsy"])
        self.assertEqual(tracker._level, DROWSY)

    def test_waking_from_sleep_does_not_report_rested(self) -> None:
        tracker = self._tracker()
        self._idle(tracker, 0.0)
        self._idle(tracker, 100.0)
        self._idle(tracker, 200.0)
        self._idle(tracker, 150.0)  # пошевелился после сна: будим
        self.assertEqual(self.signals, ["drowsy", "idled", "active"])
        self.assertEqual(tracker._level, DROWSY)
        self._idle(tracker, 1.0)
        self.assertEqual(self.signals, ["drowsy", "idled", "active", "rested"])

    def test_startup_while_already_idle_sends_nothing(self) -> None:
        tracker = self._tracker()
        self._idle(tracker, 500.0)
        self.assertEqual(self.signals, [])
        self.assertEqual(tracker._level, ASLEEP)
        self._idle(tracker, 2.0)
        self.assertEqual(self.signals, ["active"])

    def test_startup_while_drowsy_still_sleeps_later(self) -> None:
        tracker = self._tracker()
        self._idle(tracker, 100.0)
        self.assertEqual(tracker._level, DROWSY)
        self._idle(tracker, 200.0)
        self.assertEqual(self.signals, ["idled"])

    def test_jump_straight_past_both_levels_skips_lying(self) -> None:
        # Между замерами idle вырос больше порога сна: Capri просто засыпает.
        tracker = self._tracker()
        self._idle(tracker, 0.0)
        self._idle(tracker, 200.0)
        self.assertEqual(self.signals, ["idled"])
        self.assertEqual(tracker._level, ASLEEP)

    def test_click_wakes_at_once(self) -> None:
        tracker = self._tracker()
        self._idle(tracker, 0.0)
        self._idle(tracker, 200.0)
        tracker.notify_activity()
        self.assertEqual(self.signals, ["idled", "active"])

    def test_raised_threshold_wakes_up(self) -> None:
        tracker = self._tracker()
        self._idle(tracker, 0.0)
        self._idle(tracker, 200.0)
        tracker.set_threshold(600.0)
        self._idle(tracker, 200.0)
        self.assertEqual(self.signals, ["idled", "active"])

    def test_drowsy_point_follows_threshold(self) -> None:
        self.assertAlmostEqual(self._tracker(180.0).drowsy_after, 90.0)
        self.assertAlmostEqual(self._tracker(30.0).drowsy_after, 15.0)


class StateTest(unittest.TestCase):
    def test_clamps_loaded_values(self) -> None:
        state = CapriState.from_dict(
            {
                "size": 9999,
                "perch_ratio": 5.0,
                "mood": -10,
                "energy": 200,
                "facing_left": 1,
            }
        )
        self.assertEqual(state.size, MAX_SIZE)
        self.assertEqual(state.perch_ratio, 0.69)
        self.assertEqual(state.mood, 0)
        self.assertEqual(state.energy, 100)
        self.assertIs(state.facing_left, True)

    def test_clamps_min_size(self) -> None:
        state = CapriState.from_dict({"size": 1})
        self.assertEqual(state.size, MIN_SIZE)

    def test_save_load_roundtrip(self) -> None:
        state = CapriState(
            size=320,
            x=42,
            y=64,
            placed=True,
            facing_left=True,
            perch_enabled=False,
            perch_ratio=0.6,
            voice_enabled=True,
        )
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "state.json")
            state.save(path)
            loaded = CapriState.load(path)
        self.assertEqual((loaded.size, loaded.x, loaded.y), (320, 42, 64))
        self.assertTrue(loaded.placed)
        self.assertTrue(loaded.facing_left)
        self.assertFalse(loaded.perch_enabled)
        self.assertTrue(loaded.voice_enabled)
        self.assertAlmostEqual(loaded.perch_ratio, 0.6)

    def test_broken_state_falls_back_to_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "state.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{not json")
            loaded = CapriState.load(path)
        self.assertEqual(loaded.size, 240)
        self.assertTrue(loaded.perch_enabled)

    def test_settings_roundtrip(self) -> None:
        state = CapriState(
            taskbar_fallback=False,
            sleep_threshold=420.0,
            reminders_enabled=False,
            reminder_minutes=45,
            system_reactions_enabled=False,
        )
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "state.json")
            state.save(path)
            loaded = CapriState.load(path)
        self.assertFalse(loaded.taskbar_fallback)
        self.assertAlmostEqual(loaded.sleep_threshold, 420.0)
        self.assertFalse(loaded.reminders_enabled)
        self.assertEqual(loaded.reminder_minutes, 45)
        self.assertFalse(loaded.system_reactions_enabled)

    def test_settings_are_clamped(self) -> None:
        loaded = CapriState.from_dict(
            {"sleep_threshold": 1, "reminder_minutes": 99999}
        )
        self.assertEqual(loaded.sleep_threshold, 30.0)
        self.assertEqual(loaded.reminder_minutes, 1440)


class StateWritePolicyTest(unittest.TestCase):
    """Что считается изменением state.json: Capri живёт на флешке, лишние записи изнашивают её."""

    def test_persistent_view_drops_volatile_fields(self) -> None:
        state = CapriState(
            current_clip="walk",
            bubble_text="привет",
            bubble_until=12.5,
            last_interaction=99.0,
        )
        view = state.persistent()
        self.assertEqual(set(view), set(state.to_dict()) - VOLATILE_FIELDS)
        self.assertFalse(VOLATILE_FIELDS & set(view))
        self.assertIn("size", view)
        self.assertIn("mood", view)

    def test_volatile_changes_do_not_count(self) -> None:
        saved = CapriState().persistent()
        busy = CapriState(
            current_clip="perch", bubble_text="x", bubble_until=3.0, last_interaction=7.0
        ).persistent()
        self.assertEqual(busy, saved)
        self.assertFalse(needs_save(busy, saved))
        self.assertFalse(needs_save(busy, saved, background=True))

    def test_first_write_and_real_changes(self) -> None:
        saved = CapriState(size=240).persistent()
        self.assertTrue(needs_save(saved, None), "первую запись никто не отменял")
        self.assertFalse(needs_save(dict(saved), saved))
        self.assertTrue(needs_save(CapriState(size=320).persistent(), saved))
        # Взгляд меняется без явного сохранения, когда Капри переезжает на другое окно.
        self.assertTrue(needs_save(CapriState(facing_left=True).persistent(), saved))

    def test_background_ignores_mood_but_not_settings(self) -> None:
        self.assertEqual(BACKGROUND_SKIPPED_FIELDS, {"mood"})
        saved = CapriState(mood=70, sleep_threshold=180.0).persistent()
        calmer = CapriState(mood=69, sleep_threshold=180.0).persistent()
        self.assertFalse(needs_save(calmer, saved, background=True), "затухание настроения в фоне не пишем")
        self.assertTrue(needs_save(calmer, saved), "а явное сохранение — пишет")
        moved = CapriState(mood=69, sleep_threshold=300.0).persistent()
        self.assertTrue(needs_save(moved, saved, background=True))

    def test_blocked_paths_change_is_a_change(self) -> None:
        saved = CapriState(file_blocked_paths=["C:/a"]).persistent()
        same = CapriState(file_blocked_paths=["C:/a"]).persistent()
        self.assertFalse(needs_save(same, saved, background=True))
        grown = CapriState(file_blocked_paths=["C:/a", "C:/b"]).persistent()
        self.assertTrue(needs_save(grown, saved, background=True))


class _FakeScreen:
    def __init__(self, geometry: QRect, dpr: float):
        self._geometry = geometry
        self._dpr = dpr

    def geometry(self) -> QRect:
        return self._geometry

    def devicePixelRatio(self) -> float:  # noqa: N802 - Qt API
        return self._dpr


class PerchConversionTest(unittest.TestCase):
    def test_invalid_rect_returns_none(self) -> None:
        # Не требует QApplication: проверка размеров идёт до работы с экранами.
        self.assertIsNone(physical_to_logical({"width": 0, "height": 0}))
        self.assertIsNone(physical_to_logical({"left": 0, "top": 0, "width": -10, "height": 50}))

    def test_dpi_200_percent(self) -> None:
        screen = _FakeScreen(QRect(0, 0, 1920, 1080), 2.0)
        with patch.object(QGuiApplication, "screens", lambda: [screen]):
            converted = physical_to_logical(
                {"left": 200, "top": 100, "width": 800, "height": 600}
            )
        self.assertIsNotNone(converted)
        rect, geo = converted
        self.assertEqual(rect, QRect(100, 50, 400, 300))
        self.assertEqual(geo, QRect(0, 0, 1920, 1080))

    def test_dpi_150_percent(self) -> None:
        screen = _FakeScreen(QRect(0, 0, 1280, 720), 1.5)
        with patch.object(QGuiApplication, "screens", lambda: [screen]):
            converted = physical_to_logical(
                {"left": 300, "top": 150, "width": 600, "height": 450}
            )
        self.assertIsNotNone(converted)
        rect, _geo = converted
        self.assertEqual(rect, QRect(200, 100, 400, 300))

    def test_second_monitor_is_used(self) -> None:
        primary = _FakeScreen(QRect(0, 0, 1920, 1080), 1.0)
        secondary = _FakeScreen(QRect(1920, 0, 1920, 1080), 1.0)
        with patch.object(QGuiApplication, "screens", lambda: [primary, secondary]):
            converted = physical_to_logical(
                {"left": 2500, "top": 100, "width": 400, "height": 300}
            )
        self.assertIsNotNone(converted)
        rect, geo = converted
        self.assertEqual(geo, QRect(1920, 0, 1920, 1080))
        self.assertEqual(rect, QRect(2500, 100, 400, 300))


class PhraseTest(unittest.TestCase):
    def _phrases(self) -> dict:
        import json

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "assets", "phrases.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_all_categories_are_non_empty(self) -> None:
        for category, lines in self._phrases().items():
            with self.subTest(category=category):
                self.assertIsInstance(lines, list)
                self.assertTrue(lines)
                for line in lines:
                    self.assertIsInstance(line, str)
                    self.assertTrue(line.strip())

    def test_categories_used_by_window_exist(self) -> None:
        data = self._phrases()
        for category in (
            "greeting", "morning", "night", "pet", "sleep", "wake", "dance",
            "file_create", "size", "perch", "perch_leave", "error",
        ):
            with self.subTest(category=category):
                self.assertTrue(data.get(category))


class WindowClassifierTest(unittest.TestCase):
    def test_known_categories(self) -> None:
        from main import classify_window

        cases = [
            ("main.py - Visual Studio Code", "Code.exe", "vscode"),
            ("Telegram Desktop", "Telegram.exe", "telegram"),
            ("Discord | friends", "Discord.exe", "discord"),
            ("Steam", "steam.exe", "steam"),
            ("YouTube — Mozilla Firefox", "firefox.exe", "browser"),
            ("Просто проводник", "explorer.exe", None),
        ]
        for title, process, expected in cases:
            with self.subTest(title=title):
                self.assertEqual(classify_window(title, process), expected)


if __name__ == "__main__":
    unittest.main()
