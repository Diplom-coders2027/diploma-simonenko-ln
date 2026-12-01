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

from core.state import CapriState, MAX_SIZE, MIN_SIZE
from overlay.animator import (
    SIT_X,
    SIT_Y,
    Animator,
    PERCH_TOP,
)
from events.perch_controller import physical_to_logical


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

    def test_headroom(self) -> None:
        for size in (140, 240, 560):
            with self.subTest(size=size):
                expected = math.ceil(size * (SIT_Y - PERCH_TOP))
                self.assertEqual(Animator.headroom_for(size), expected)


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
