"""Тесты случайных реплик, событий и посадки на панель задач.

Без GUI и без Win32: проверяются чистые функции, таблицы и состояние.
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import QRect

from core.state import CapriState
from dialogue.chatter import CHATTER_CATEGORIES, pick_category
from dialogue.random_events import (
    EVENTS,
    RandomEvent,
    available_events,
    pick_event,
)
from dialogue.scheduler import next_delay, weighted_pick
from events.perch_controller import usable_taskbar
from events.reminders import REMINDER_CHOICES, REMINDER_PRESETS, clamp_minutes, preset_text
from events.system_status import should_warn_battery, should_warn_cpu
from overlay.animator import CLIP_TABLE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def phrases() -> dict:
    with open(os.path.join(ROOT, "assets", "phrases.json"), encoding="utf-8") as f:
        return json.load(f)


class RandomHelpersTest(unittest.TestCase):
    def test_next_delay_stays_in_range(self) -> None:
        rng = random.Random(7)
        for _ in range(500):
            delay = next_delay(10.0, 20.0, rng)
            self.assertGreaterEqual(delay, 10.0)
            self.assertLessEqual(delay, 50.0)

    def test_next_delay_swaps_broken_range(self) -> None:
        delay = next_delay(20.0, 10.0, random.Random(1))
        self.assertGreaterEqual(delay, 10.0)

    def test_weighted_pick_ignores_empty_weights(self) -> None:
        self.assertIsNone(weighted_pick([], random.Random(1)))
        self.assertIsNone(weighted_pick([("a", 0), ("b", -1)], random.Random(1)))

    def test_weighted_pick_respects_zero_weight(self) -> None:
        rng = random.Random(3)
        for _ in range(100):
            self.assertEqual(weighted_pick([("only", 1)], rng), "only")

    def test_pick_category_never_repeats(self) -> None:
        rng = random.Random(11)
        last = None
        for _ in range(100):
            category = pick_category(CHATTER_CATEGORIES, rng, last)
            self.assertIsNotNone(category)
            self.assertNotEqual(category, last)
            last = category


class RandomEventTest(unittest.TestCase):
    def test_cooldown_filters_events(self) -> None:
        events = (
            RandomEvent("a", "joke", cooldown=10),
            RandomEvent("b", "comment", cooldown=100),
        )
        last = {"a": 100.0, "b": 50.0}
        available = available_events(events, last, now=115.0)
        self.assertEqual([event.key for event in available], ["a"])

    def test_all_on_cooldown_returns_none(self) -> None:
        events = (RandomEvent("a", "joke", cooldown=100),)
        self.assertIsNone(pick_event(events, {"a": 50.0}, now=100.0, rng=random.Random(1)))

    def test_pick_event_returns_available(self) -> None:
        events = (
            RandomEvent("a", "joke", weight=1, cooldown=10),
            RandomEvent("b", "comment", weight=1, cooldown=1000),
        )
        picked = pick_event(events, {"b": 50.0}, now=100.0, rng=random.Random(2))
        self.assertIsNotNone(picked)
        self.assertEqual(picked.key, "a")

    def test_event_categories_exist(self) -> None:
        data = phrases()
        for event in EVENTS:
            with self.subTest(event=event.key):
                self.assertTrue(data.get(event.category))

    def test_event_animations_exist(self) -> None:
        for event in EVENTS:
            if event.animation:
                with self.subTest(event=event.key):
                    self.assertIn(event.animation, CLIP_TABLE)


class ChatterContentTest(unittest.TestCase):
    def test_chatter_categories_exist(self) -> None:
        data = phrases()
        for category, weight in CHATTER_CATEGORIES:
            with self.subTest(category=category):
                self.assertGreater(weight, 0)
                self.assertTrue(data.get(category))

    def test_system_reaction_categories_exist(self) -> None:
        data = phrases()
        for category in ("battery_low", "cpu_hot"):
            with self.subTest(category=category):
                self.assertTrue(data.get(category))


class ReminderHelpersTest(unittest.TestCase):
    def test_minutes_are_clamped(self) -> None:
        self.assertEqual(clamp_minutes(-5), 1)
        self.assertEqual(clamp_minutes(0), 1)
        self.assertEqual(clamp_minutes(25), 25)
        self.assertEqual(clamp_minutes(99999), 1440)
        self.assertEqual(clamp_minutes("bad"), 20)

    def test_preset_text(self) -> None:
        self.assertIn("Пять минут", preset_text(5))
        self.assertTrue(preset_text(7).strip())
        self.assertTrue(preset_text(20).strip())

    def test_menu_presets_match_phrases(self) -> None:
        """Оба меню берут пункты из REMINDER_CHOICES — у каждого есть своя фраза."""
        self.assertTrue(REMINDER_CHOICES)
        self.assertEqual(
            [minutes for minutes, _title in REMINDER_CHOICES],
            sorted(REMINDER_PRESETS),
        )

    def test_system_warning_thresholds(self) -> None:
        self.assertTrue(should_warn_battery(15, False))
        self.assertFalse(should_warn_battery(15, True))
        self.assertFalse(should_warn_battery(50, False))
        self.assertFalse(should_warn_battery(None, False))

        self.assertFalse(should_warn_cpu(90.0, 1))
        self.assertTrue(should_warn_cpu(90.0, 2))
        self.assertFalse(should_warn_cpu(20.0, 5))
        self.assertFalse(should_warn_cpu(None, 5))


class RandomStateTest(unittest.TestCase):
    def test_toggles_are_saved(self) -> None:
        import tempfile

        state = CapriState(chatter_enabled=False, events_enabled=False)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "state.json")
            state.save(path)
            loaded = CapriState.load(path)
        self.assertFalse(loaded.chatter_enabled)
        self.assertFalse(loaded.events_enabled)

    def test_toggles_default_to_true(self) -> None:
        loaded = CapriState.from_dict({})
        self.assertTrue(loaded.chatter_enabled)
        self.assertTrue(loaded.events_enabled)


class TaskbarPerchTest(unittest.TestCase):
    def test_bottom_bar_is_usable(self) -> None:
        screen = QRect(0, 0, 1920, 1080)
        self.assertTrue(usable_taskbar(QRect(0, 1040, 1920, 40), screen))

    def test_top_bar_is_not_usable(self) -> None:
        screen = QRect(0, 0, 1920, 1080)
        self.assertFalse(usable_taskbar(QRect(0, 0, 1920, 40), screen))

    def test_vertical_bar_is_not_usable(self) -> None:
        screen = QRect(0, 0, 1920, 1080)
        self.assertFalse(usable_taskbar(QRect(0, 0, 60, 1080), screen))

    def test_empty_rect_is_not_usable(self) -> None:
        screen = QRect(0, 0, 1920, 1080)
        self.assertFalse(usable_taskbar(QRect(0, 0, 0, 0), screen))

    def test_autohidden_bar_is_not_usable(self) -> None:
        screen = QRect(0, 0, 1920, 1080)
        self.assertFalse(usable_taskbar(QRect(0, 1080, 1920, 48), screen))


class _FakePerchWindow:
    def __init__(self) -> None:
        self.dragging = False
        self.perched = False
        self.moves = []
        self.detaches = 0
        self.visible = True

    def isVisible(self) -> bool:  # noqa: N802 - Qt API
        return self.visible

    def perch_to(self, rect, screen) -> None:
        self.moves.append((rect, screen))
        self.perched = True

    def detach_perch(self) -> None:
        self.detaches += 1
        self.perched = False

    def frameGeometry(self) -> QRect:  # noqa: N802 - Qt API
        return QRect(0, 0, 100, 100)


class _FakePerchState:
    perch_enabled = True
    taskbar_fallback = True


class PerchFallbackTest(unittest.TestCase):
    def setUp(self) -> None:
        import events.perch_controller as module

        self.module = module
        self._original_active = module.get_active_window_rect
        self._original_taskbar = module.get_taskbar_rects
        self.window = _FakePerchWindow()
        self.controller = module.PerchController(self.window, _FakePerchState())
        self.taskbar = QRect(0, 1040, 1920, 40)
        self.screen = QRect(0, 0, 1920, 1080)
        self.controller._taskbar_target = lambda _now: (self.taskbar, self.screen)

    def tearDown(self) -> None:
        self.module.get_active_window_rect = self._original_active
        self.module.get_taskbar_rects = self._original_taskbar

    def test_desktop_falls_back_to_taskbar(self) -> None:
        self.module.get_active_window_rect = lambda: None
        self.controller._tick()
        self.assertTrue(self.controller._on_taskbar)
        self.assertTrue(self.window.perched)
        expected_edge = QRect(int(self.taskbar.left() + self.taskbar.width() * 0.85), self.taskbar.top(), self.taskbar.width(), self.taskbar.height())
        self.assertEqual(self.window.moves[-1][0], expected_edge)

    def test_maximized_window_falls_back_to_taskbar(self) -> None:
        self.module.get_active_window_rect = lambda: {
            "maximized": True,
            "width": 1920,
            "height": 1040,
        }
        self.controller._tick()
        self.assertTrue(self.controller._on_taskbar)
        expected_edge = QRect(int(self.taskbar.left() + self.taskbar.width() * 0.85), self.taskbar.top(), self.taskbar.width(), self.taskbar.height())
        self.assertEqual(self.window.moves[-1][0], expected_edge)

    def test_fullscreen_detaches_without_taskbar(self) -> None:
        self.window.perched = True
        self.module.get_active_window_rect = lambda: {"fullscreen": True}
        self.controller._tick()
        self.assertEqual(self.window.detaches, 1)
        self.assertFalse(self.controller._on_taskbar)
        self.assertFalse(self.window.moves)

    def test_own_window_keeps_last_edge(self) -> None:
        self.controller._tick()  #desktop → taskbar
        self.assertTrue(self.controller._on_taskbar)
        expected_edge = QRect(int(self.taskbar.left() + self.taskbar.width() * 0.85), self.taskbar.top(), self.taskbar.width(), self.taskbar.height())
        self.assertEqual(self.window.moves[-1][0], expected_edge)
        self.controller._last_rect = self.screen
        self.controller._last_screen = self.screen
        self.controller._last_valid_at = time.monotonic()
        self.module.get_active_window_rect = lambda: {"own": True}
        self.controller._tick()
        self.assertFalse(self.controller._on_taskbar)

    def test_missing_taskbar_detaches(self) -> None:
        self.window.perched = True
        self.controller._taskbar_target = lambda _now: None
        self.module.get_active_window_rect = lambda: None
        self.controller._tick()
        self.assertEqual(self.window.detaches, 1)

    def test_disabled_fallback_detaches_instead_of_sitting(self) -> None:
        self.controller.state.taskbar_fallback = False
        self.window.perched = True
        self.module.get_active_window_rect = lambda: None
        self.controller._tick()
        self.assertEqual(self.window.detaches, 1)
        self.assertFalse(self.controller._on_taskbar)
        self.assertFalse(self.window.moves)


if __name__ == "__main__":
    unittest.main()
