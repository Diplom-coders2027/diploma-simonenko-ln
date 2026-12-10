"""Плеер звуков (PlaySoundW из памяти) и генератор WAV — без GUI и без реального звука."""
from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import unittest
import wave
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import winsound
except ImportError:  # не Windows: модуль есть только там
    winsound = None

import audio.player
from audio.player import AudioPlayer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOUNDS = os.path.join(ROOT, "assets", "sounds")
NAMES = ("say", "click", "pet", "glitch", "sleep", "wake", "step")
# Те же флаги, что у модуля winsound: вызываем тот же системный PlaySoundW.
MEMORY_FLAGS = (
    winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT if winsound else 0
)
PURGE = winsound.SND_PURGE if winsound else 0
ON_WINDOWS = winsound is not None


def played(call, size: int = 44) -> bytes:
    """Первые *size* байтов WAV, на которые указывает первый аргумент PlaySoundW."""
    address = ctypes.cast(call.args[0], ctypes.c_void_p).value
    return ctypes.string_at(address, size)


class AudioPlayerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.player = AudioPlayer(os.path.join(ROOT, "assets"))

    @unittest.skipUnless(ON_WINDOWS, "winsound есть только на Windows")
    def test_flags_match_winsound(self) -> None:
        # winsound не играет из памяти асинхронно, поэтому те же флаги уходят в winmm напрямую.
        self.assertEqual(audio.player._MEMORY_FLAGS, MEMORY_FLAGS)
        self.assertEqual(audio.player.SND_PURGE, PURGE)

    @unittest.skipIf(audio.player._winmm is None, "winmm есть только на Windows")
    def test_real_playback_from_memory_starts(self) -> None:
        # Настоящий системный вызов (звук «say» — 45 мс): без QtGui и без отказа системы.
        self.assertTrue(audio.player._play(ctypes.c_char_p(self.player.wav("say")), MEMORY_FLAGS))
        self.player.stop()

    def test_plays_wav_from_memory(self) -> None:
        # Не по пути к файлу: Capri с флешки не ходит на диск ради каждого звука.
        data = self.player.wav("step")
        with patch.object(audio.player, "_winmm") as winmm:
            self.player.play("step")
        winmm.PlaySoundW.assert_called_once()
        sound, module, flags = winmm.PlaySoundW.call_args.args
        self.assertTrue(sound is not None and module is None, "звук должен идти из памяти, не из файла")
        self.assertEqual(played(winmm.PlaySoundW.call_args, len(data)), data)
        self.assertEqual(flags, MEMORY_FLAGS)

    def test_reads_disk_once(self) -> None:
        with patch.object(audio.player, "_winmm"), patch("os.listdir", wraps=os.listdir) as listed:
            self.player.play("say")
            self.player.play("wake")
            self.player.play("say")
        self.assertEqual(listed.call_count, 1)

    def test_every_shipped_sound_is_found(self) -> None:
        with patch.object(audio.player, "_winmm") as winmm:
            for name in NAMES:
                self.player.play(name)
        self.assertEqual(winmm.PlaySoundW.call_count, len(NAMES))

    def test_disabled_player_is_silent_and_stops_sound(self) -> None:
        with patch.object(audio.player, "_winmm") as winmm:
            self.player.set_enabled(False)
            self.player.play("pet")
            self.player.set_enabled(True)
            self.player.play("pet")
        calls = [call.args for call in winmm.PlaySoundW.call_args_list]
        self.assertEqual(len(calls), 2, "выключенный плеер не должен играть")
        self.assertEqual(calls[0], (None, None, PURGE))
        self.assertEqual(calls[1][2], MEMORY_FLAGS)

    def test_missing_sound_or_folder_does_not_raise(self) -> None:
        with patch.object(audio.player, "_winmm") as winmm:
            self.player.play("нет такого звука")
            AudioPlayer(os.path.join(ROOT, "нет такой папки")).play("say")
        winmm.PlaySoundW.assert_not_called()

    def test_playback_error_or_refusal_does_not_raise(self) -> None:
        with patch.object(audio.player, "_winmm") as winmm, patch("builtins.print") as out:
            winmm.PlaySoundW.side_effect = OSError("boom")
            self.player.play("say")
            winmm.PlaySoundW.side_effect = None
            winmm.PlaySoundW.return_value = 0  # система отказала
            self.player.play("say")
        self.assertEqual(out.call_count, 2, "каждый отказ объясняется в лог один раз")

    def test_without_winmm_the_player_is_silent(self) -> None:
        with patch.object(audio.player, "_winmm", None), patch("builtins.print"):
            self.player.play("say")
            self.player.stop()

    def test_all_sounds_are_mono_16bit_wav(self) -> None:
        for name in NAMES:
            with wave.open(os.path.join(SOUNDS, name + ".wav"), "rb") as wav:
                self.assertEqual((wav.getnchannels(), wav.getsampwidth()), (1, 2), name)


class SoundsMatchScriptTest(unittest.TestCase):
    def test_generated_wavs_match_shipped_files(self) -> None:
        # Файлы пересоздаются скриптом байт в байт: усиление PLAY_GAIN (прежняя
        # громкость QSoundEffect) зашито в сами WAV — PlaySound громкость не меняет.
        from tools import make_sounds

        with tempfile.TemporaryDirectory() as folder, patch.object(make_sounds, "OUT", folder):
            with patch("builtins.print"):
                make_sounds.main()
            for name in NAMES:
                with open(os.path.join(SOUNDS, name + ".wav"), "rb") as f:
                    shipped = f.read()
                with open(os.path.join(folder, name + ".wav"), "rb") as f:
                    self.assertEqual(f.read(), shipped, name)


if __name__ == "__main__":
    unittest.main()
