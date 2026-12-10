"""Unit-тесты голосового слоя без микрофона и без Vosk."""
from __future__ import annotations

import array
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from voice.audio import rms_int16, to_vosk_pcm
from voice.commands import COMMANDS, grammar, match_command, normalize
from voice.model import find_model, is_russian_model, model_language


class CommandTest(unittest.TestCase):
    def test_normalize(self) -> None:
        self.assertEqual(normalize("  Ну, СТАНЦУЙ!  "), "ну станцуй")
        self.assertEqual(normalize("Пойдём ёжик"), "пойдем ежик")
        self.assertEqual(normalize(""), "")

    def test_every_alias_maps_to_its_command(self) -> None:
        for command in COMMANDS:
            for alias in command.aliases:
                with self.subTest(alias=alias):
                    self.assertEqual(match_command(alias), command.name)

    def test_longest_phrase_wins(self) -> None:
        # «спать» — это сон, но «хватит спать» — уже пробуждение.
        self.assertEqual(match_command("спать"), "sleep")
        self.assertEqual(match_command("хватит спать"), "wake")
        self.assertEqual(match_command("ну хватит спать уже"), "wake")

    def test_alias_inside_sentence(self) -> None:
        self.assertEqual(match_command("ну пожалуйста танцуй"), "dance")
        self.assertEqual(match_command("Капри, слезь с окна!"), "perch_off")

    def test_similar_phrases_are_not_confused(self) -> None:
        self.assertEqual(match_command("включи звук"), "sound_on")
        self.assertEqual(match_command("выключи звук"), "sound_off")

    def test_unknown(self) -> None:
        self.assertIsNone(match_command("сделай мне кофе"))
        self.assertIsNone(match_command(""))

    def test_grammar_is_unique(self) -> None:
        phrases = grammar()
        self.assertEqual(len(phrases), len(set(phrases)))
        self.assertTrue(all(phrase == normalize(phrase) for phrase in phrases))

    def test_shortcut_commands_are_generated(self) -> None:
        from tools.app_shortcuts import APPS
        from tools.browser_shortcuts import SITES

        for command in SITES:
            with self.subTest(site=command):
                name = match_command(command)
                self.assertIsNotNone(name)
                self.assertTrue(name.startswith("launch_site:"))
        for command in APPS:
            with self.subTest(app=command):
                name = match_command(command)
                self.assertIsNotNone(name)
                self.assertTrue(name.startswith("launch_app:"))

    def test_short_launch_aliases(self) -> None:
        self.assertEqual(match_command("ютуб"), match_command("открой ютуб"))
        self.assertEqual(match_command("блокнот"), match_command("открой блокнот"))
        self.assertEqual(match_command("телеграм"), match_command("открой telegram"))

    def test_reminder_commands(self) -> None:
        self.assertEqual(match_command("напомни"), "remind_default")
        self.assertEqual(
            match_command("напомни через двадцать минут"), "remind_20"
        )
        self.assertEqual(match_command("отмени напоминания"), "remind_cancel")

    def test_file_commands(self) -> None:
        self.assertEqual(match_command("выбери файл"), "file_select")
        self.assertEqual(match_command("открой файл"), "file_select")
        self.assertEqual(match_command("покажи файл"), "file_info")
        self.assertEqual(match_command("прочитай файл"), "file_info")
        self.assertEqual(match_command("удали файл"), "file_delete")
        self.assertEqual(match_command("удалить файл"), "file_delete")
        self.assertEqual(match_command("переместить файл"), "file_move")
        self.assertEqual(match_command("перенеси файл"), "file_move")
        self.assertEqual(match_command("переименовать файл"), "file_rename")
        self.assertEqual(match_command("скопируй файл"), "file_copy")
        self.assertEqual(match_command("создай файл"), "file_create")
        self.assertEqual(match_command("открой рабочую папку"), "file_workspace")
        self.assertEqual(match_command("Капри, удали файл пожалуйста"), "file_delete")


class AudioTest(unittest.TestCase):
    def test_int16_16k_mono_passthrough(self) -> None:
        samples = array.array("h", [0, 1000, -1000, 32767])
        self.assertEqual(to_vosk_pcm(samples.tobytes(), 16000, 1, "int16"), samples.tobytes())

    def test_stereo_48k_to_mono_16k(self) -> None:
        samples = array.array("h")
        for value in range(4800):
            samples.extend((value, value))
        pcm = to_vosk_pcm(samples.tobytes(), 48000, 2, "int16")
        # 4800 кадров stereo 48k -> 1600 кадров mono 16k
        self.assertEqual(len(pcm), 1600 * 2)
        result = array.array("h")
        result.frombytes(pcm)
        self.assertAlmostEqual(result[0], 0, delta=1)
        self.assertAlmostEqual(result[-1], 4799, delta=5)

    def test_float_to_int16(self) -> None:
        samples = array.array("f", [0.0, 0.5, -0.5, 2.0, -2.0])
        pcm = to_vosk_pcm(samples.tobytes(), 16000, 1, "float")
        result = array.array("h")
        result.frombytes(pcm)
        self.assertEqual(result[0], 0)
        self.assertGreater(result[1], 16000)
        self.assertLess(result[2], -16000)
        self.assertEqual(result[3], 32767)
        self.assertEqual(result[4], -32768)

    def test_uint8_to_int16(self) -> None:
        pcm = to_vosk_pcm(bytes([128, 255, 0]), 16000, 1, "uint8")
        result = array.array("h")
        result.frombytes(pcm)
        self.assertEqual(list(result), [0, 32512, -32768])

    def test_int32_to_int16(self) -> None:
        samples = array.array("i", [0, 65536, -65536])
        pcm = to_vosk_pcm(samples.tobytes(), 16000, 1, "int32")
        result = array.array("h")
        result.frombytes(pcm)
        self.assertEqual(list(result), [0, 1, -1])

    def test_invalid_input(self) -> None:
        self.assertEqual(to_vosk_pcm(b"", 16000, 1, "int16"), b"")
        self.assertEqual(to_vosk_pcm(b"\x00\x00", 0, 1, "int16"), b"")
        self.assertEqual(to_vosk_pcm(b"\x00\x00", 16000, 0, "int16"), b"")

    def test_rms(self) -> None:
        silence = array.array("h", [0] * 100).tobytes()
        self.assertEqual(rms_int16(silence), 0.0)
        loud = array.array("h", [1000] * 100).tobytes()
        self.assertAlmostEqual(rms_int16(loud), 1000.0)
        self.assertEqual(rms_int16(b"\x00"), 0.0)


class ModelSearchTest(unittest.TestCase):
    def _make_model(self, folder: str, name: str) -> str:
        model = os.path.join(folder, name)
        os.makedirs(os.path.join(model, "am"))
        with open(os.path.join(model, "am", "final.mdl"), "wb") as f:
            f.write(b"x")
        return model

    def test_finds_model_by_marker_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            model = self._make_model(folder, "vosk-model-test")
            self.assertEqual(find_model(folder), os.path.abspath(model))

    def test_missing_model(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(find_model(folder))

    def test_model_language_from_folder_name(self) -> None:
        self.assertEqual(model_language("vosk-model-small-ru-0.22"), "ru")
        self.assertEqual(model_language("vosk-model-small-en-us-0.15"), "en")
        self.assertEqual(model_language("vosk-model-small-de-0.15"), "de")
        self.assertIsNone(model_language("my-custom-model"))

    def test_russian_model_check(self) -> None:
        self.assertTrue(is_russian_model("vosk-model-small-ru-0.22"))
        self.assertTrue(is_russian_model("my-custom-model"))
        self.assertFalse(is_russian_model("vosk-model-small-en-us-0.15"))
        self.assertFalse(is_russian_model("vosk-model-small-fr-0.22"))

    def test_find_model_skips_foreign_language(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self._make_model(folder, "vosk-model-small-en-us-0.15")
            self.assertIsNone(find_model(folder))

    def test_find_model_prefers_russian_over_foreign(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self._make_model(folder, "vosk-model-small-en-us-0.15")
            russian = self._make_model(folder, "vosk-model-small-ru-0.22")
            self.assertEqual(find_model(folder), os.path.abspath(russian))


class VoiceAvailabilityTest(unittest.TestCase):
    """Голоса может не быть в сборке (lite): это объясняется словами, а не падением."""

    def test_multimedia_available_matches_environment(self) -> None:
        from PyQt6.QtMultimedia import QAudioSource  # noqa: F401

        from voice.recorder import multimedia_available

        self.assertTrue(multimedia_available())

    def test_missing_multimedia_is_detected(self) -> None:
        from voice import recorder

        with patch.object(recorder.importlib.util, "find_spec", return_value=None):
            self.assertFalse(recorder.multimedia_available())

    def test_recorder_explains_missing_multimedia(self) -> None:
        from voice.recorder import PushToTalkRecorder
        from voice.model import NO_MULTIMEDIA

        recorder = PushToTalkRecorder()
        failures: list[str] = []
        recorder.failed.connect(failures.append)

        def no_multimedia():
            raise ImportError("No Qt Multimedia in this build")

        with patch("voice.recorder._multimedia", no_multimedia):
            self.assertFalse(recorder.start())
        self.assertEqual(failures, [NO_MULTIMEDIA])
        self.assertFalse(recorder.is_recording)

    def test_setup_hint_depends_on_build(self) -> None:
        from voice import model

        self.assertIn("pip install", model.setup_hint())
        with patch.object(model.paths, "FROZEN", True):
            hint = model.setup_hint()
        self.assertIn("build.bat", hint)
        self.assertNotIn("pip install", hint)


if __name__ == "__main__":
    unittest.main()
