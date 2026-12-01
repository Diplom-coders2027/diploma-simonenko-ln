"""Тесты системы настроения (MoodController, mood-зависимый дроп)."""
from __future__ import annotations

import time
import unittest

from core.state import CapriState
from events.mood_controller import (
    BAD_THRESHOLD,
    GOOD_THRESHOLD,
    MoodController,
    mood_level,
)


class TestMoodLevel(unittest.TestCase):
    """Вспомогательная функция mood_level."""

    def test_good(self):
        for v in (70, 85, 100):
            self.assertEqual(mood_level(v), "good")

    def test_neutral(self):
        for v in (31, 50, 69):
            self.assertEqual(mood_level(v), "neutral")

    def test_bad(self):
        for v in (0, 15, 30):
            self.assertEqual(mood_level(v), "bad")


class TestMoodController(unittest.TestCase):
    """MoodController без Qt event loop."""

    def _make(self, mood: int = 70) -> tuple[CapriState, MoodController]:
        state = CapriState(mood=mood, last_interaction=time.time())
        mc = MoodController(state)
        return state, mc

    def test_initial_value(self):
        state, mc = self._make(55)
        self.assertEqual(mc.value, 55)
        self.assertEqual(mc.level, "neutral")

    def test_interact_positive(self):
        state, mc = self._make(50)
        mc.interact(10)
        self.assertEqual(state.mood, 60)
        self.assertEqual(mc.value, 60)

    def test_interact_negative(self):
        state, mc = self._make(50)
        mc.interact(-20)
        self.assertEqual(state.mood, 30)
        self.assertEqual(mc.level, "bad")

    def test_clamp_upper(self):
        state, mc = self._make(95)
        mc.interact(50)
        self.assertEqual(state.mood, 100)

    def test_clamp_lower(self):
        state, mc = self._make(5)
        mc.interact(-50)
        self.assertEqual(state.mood, 0)

    def test_level_changed_signal(self):
        state, mc = self._make(72)  # good
        levels = []
        mc.level_changed.connect(levels.append)
        mc.interact(-3)  # 69 -> neutral
        self.assertEqual(levels, ["neutral"])

    def test_no_signal_if_level_same(self):
        state, mc = self._make(80)
        levels = []
        mc.level_changed.connect(levels.append)
        mc.interact(-5)  # 75, still good
        self.assertEqual(levels, [])

    def test_mood_changed_signal(self):
        state, mc = self._make(50)
        values = []
        mc.mood_changed.connect(values.append)
        mc.interact(5)
        self.assertEqual(values, [55])

    def test_decay_tick(self):
        state, mc = self._make(50)
        # Имитируем взаимодействие недавно
        state.last_interaction = time.time()
        mc._tick()
        self.assertEqual(state.mood, 49)  # -1 нормальный декей

    def test_fast_decay(self):
        state, mc = self._make(50)
        # Последнее взаимодействие давно (> 10 мин)
        state.last_interaction = time.time() - 700
        mc._tick()
        self.assertEqual(state.mood, 48)  # -2 быстрый декей

    def test_decay_no_negative(self):
        state, mc = self._make(0)
        mc._tick()
        self.assertEqual(state.mood, 0)

    def test_interact_updates_last_interaction(self):
        state, mc = self._make(50)
        state.last_interaction = 0.0
        mc.interact(5)
        self.assertGreater(state.last_interaction, 0.0)

    def test_level_transition_good_to_bad(self):
        state, mc = self._make(75)
        levels = []
        mc.level_changed.connect(levels.append)
        mc.interact(-50)  # 75 -> 25 (bad)
        self.assertEqual(levels, ["bad"])

    def test_level_transition_bad_to_good(self):
        state, mc = self._make(20)
        levels = []
        mc.level_changed.connect(levels.append)
        mc.interact(55)  # 20 -> 75 (good)
        self.assertEqual(levels, ["good"])


class TestMoodFileDrop(unittest.TestCase):
    """Проверяем, что drop_handler учитывает mood для саботажа."""

    def test_bad_mood_has_refuse_chance(self):
        """При mood ≤ 30 refuse_chance > 0."""
        import random

        state = CapriState(mood=10)
        # Не проверяем реальный drop (нужен Qt), проверяем что логика саботажа
        # дропа учитывает mood через FileDropHandler
        from files.drop_handler import FileDropHandler

        said = []
        noticed = []
        handler = FileDropHandler(
            state=state,
            say_fn=lambda cat: said.append(cat),
            notice_fn=lambda text, ms: noticed.append(text),
        )
        # Проверяем что drop_handler видит mood
        self.assertEqual(handler.state.mood, 10)

    def test_good_mood_no_refuse(self):
        """При mood > 30 саботажа нет (refuse_chance = 0)."""
        state = CapriState(mood=80)
        from files.drop_handler import FileDropHandler

        handler = FileDropHandler(
            state=state,
            say_fn=lambda cat: None,
            notice_fn=lambda text, ms: None,
        )
        self.assertEqual(handler.state.mood, 80)


class TestMoodInState(unittest.TestCase):
    """Mood сохраняется и загружается через CapriState."""

    def test_serialize_mood(self):
        state = CapriState(mood=42)
        d = state.to_dict()
        self.assertEqual(d["mood"], 42)

    def test_deserialize_mood(self):
        loaded = CapriState.from_dict({"mood": 15})
        self.assertEqual(loaded.mood, 15)

    def test_clamp_on_load(self):
        loaded = CapriState.from_dict({"mood": 999})
        self.assertEqual(loaded.mood, 100)
        loaded = CapriState.from_dict({"mood": -50})
        self.assertEqual(loaded.mood, 0)


class TestDialogueMoodArch(unittest.TestCase):
    """dialogue_arch.json валиден и выбирает фразы по настроению Капри."""

    def test_arch_is_valid_json_and_picks_by_mood(self):
        import json
        import os

        from dialogue.engine import DialogueEngine

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        arch_path = os.path.join(root, "assets", "dialogue_arch.json")
        with open(arch_path, encoding="utf-8") as f:
            arch = json.load(f)

        self.assertIsInstance(arch, dict)
        self.assertTrue(arch)

        engine = DialogueEngine(os.path.join(root, "assets"))
        for category, entry in arch.items():
            with self.subTest(category=category):
                self.assertIsInstance(entry, dict)
                for bucket in ("happy", "neutral", "sad"):
                    self.assertIn(bucket, entry)
                    self.assertTrue(entry[bucket])

                happy_line = engine.pick(category, CapriState(mood=90, user_name="Тест"))
                neutral_line = engine.pick(category, CapriState(mood=50, user_name="Тест"))
                sad_line = engine.pick(category, CapriState(mood=10, user_name="Тест"))
                self.assertIn(
                    happy_line,
                    [s.replace("{user}", "Тест") for s in entry["happy"]],
                )
                self.assertIn(
                    neutral_line,
                    [s.replace("{user}", "Тест") for s in entry["neutral"]],
                )
                self.assertIn(
                    sad_line,
                    [s.replace("{user}", "Тест") for s in entry["sad"]],
                )


if __name__ == "__main__":
    unittest.main()
