"""Проверка голосового тракта без микрофона.

Примеры:

    python tools/test_voice.py --list
    python tools/test_voice.py --tts "танцуй"
    python tools/test_voice.py --wav my_command.wav
    python tools/test_voice.py --self-test
    python tools/test_voice.py --self-test --all

На Windows фраза синтезируется русским голосом SAPI (если он установлен),
поэтому можно проверить весь путь: WAV -> 16 кГц -> Vosk -> команда.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from voice.audio import to_vosk_pcm
from voice.commands import COMMANDS, grammar, match_command
from voice.model import find_model, setup_hint, vosk_available

SELF_TEST_ALIASES = [
    ("sleep", "иди спать"),
    ("wake", "проснись"),
    ("perch_on", "сядь на окно"),
    ("perch_off", "слезь с окна"),
    ("dance", "танцуй"),
    ("greet", "как дела"),
    ("size_up", "стань больше"),
    ("size_down", "стань меньше"),
    ("home", "домой"),
    ("metadata", "что за окно"),
    ("sound_off", "выключи звук"),
    ("sound_on", "включи звук"),
    ("pet", "молодец"),
    ("file_select", "выбери файл"),
    ("file_info", "покажи файл"),
    ("file_delete", "удали файл"),
    ("file_move", "перенеси файл"),
    ("file_rename", "переименовать файл"),
    ("file_copy", "скопируй файл"),
    ("file_create", "создай файл"),
    ("file_workspace", "рабочая папка"),
    ("launch_site:открой код", "открой код"),
    ("launch_app:открой чат", "открой чат"),
]


def synthesize(text: str, path: str) -> None:
    if platform.system() != "Windows":
        raise RuntimeError("TTS-проверка доступна только на Windows")
    import win32com.client

    voice = win32com.client.Dispatch("SAPI.SpVoice")
    voices = voice.GetVoices()
    for index in range(voices.Count):
        info = voices.Item(index)
        if "ru" in str(info.Id).lower():
            voice.Voice = info
            break
    stream = win32com.client.Dispatch("SAPI.SpFileStream")
    stream.Open(path, 3, False)
    try:
        voice.AudioOutputStream = stream
        voice.Speak(text)
    finally:
        stream.Close()


def read_pcm(path: str) -> bytes:
    with wave.open(path, "rb") as source:
        return to_vosk_pcm(
            source.readframes(source.getnframes()),
            source.getframerate(),
            source.getnchannels(),
            "int16",
        )


def recognize(model, pcm: bytes) -> str:
    from vosk import KaldiRecognizer

    try:
        recognizer = KaldiRecognizer(model, 16000, json.dumps(grammar(), ensure_ascii=False))
    except Exception:
        recognizer = KaldiRecognizer(model, 16000)
    recognizer.AcceptWaveform(pcm)
    result = json.loads(recognizer.FinalResult())
    return str(result.get("text") or "").strip()


def show(text: str, ascii_only: bool) -> str:
    return ascii(text) if ascii_only else text


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка голосовых команд Capri")
    parser.add_argument("--tts", metavar="ФРАЗА", help="синтезировать фразу и распознать")
    parser.add_argument("--wav", metavar="ФАЙЛ", help="распознать готовый WAV")
    parser.add_argument("--self-test", action="store_true", help="проверить по одной фразе на команду")
    parser.add_argument("--all", action="store_true", help="в self-test проверить все алиасы")
    parser.add_argument("--model", help="путь к модели Vosk")
    parser.add_argument("--ascii", action="store_true", help="печатать unicode-escape (для консоли)")
    parser.add_argument("--list", action="store_true", help="показать команды и алиасы")
    args = parser.parse_args()

    if args.list:
        for command in COMMANDS:
            print(f"{command.name:10s} {command.description}")
            print(f"           {', '.join(command.aliases)}")
        return 0

    if not vosk_available():
        print(setup_hint())
        return 1
    model_path = args.model or find_model(os.path.join(ROOT, "assets", "voice"))
    if not model_path:
        print(setup_hint())
        return 1

    from vosk import Model, SetLogLevel

    SetLogLevel(-1)
    model = Model(model_path)
    print(f"model: {model_path}")

    failures = 0

    def check(text: str, expected: str | None = None) -> None:
        nonlocal failures
        temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        temp.close()
        try:
            synthesize(text, temp.name)
            heard = recognize(model, read_pcm(temp.name))
        finally:
            try:
                os.unlink(temp.name)
            except OSError:
                pass
        command = match_command(heard)
        ok = (command == expected) if expected else bool(command)
        if not ok:
            failures += 1
        print(
            f"{'OK  ' if ok else 'FAIL'} exp={show(text, args.ascii)!r} "
            f"heard={show(heard, args.ascii)!r} command={command}"
        )

    if args.tts:
        check(args.tts)

    if args.wav:
        heard = recognize(model, read_pcm(args.wav))
        command = match_command(heard)
        print(f"heard={show(heard, args.ascii)!r} command={command}")
        if not command:
            failures += 1

    if args.self_test:
        cases = SELF_TEST_ALIASES
        if args.all:
            cases = [
                (command.name, alias)
                for command in COMMANDS
                for alias in command.aliases
            ]
        for name, alias in cases:
            check(alias, name)

    if not (args.tts or args.wav or args.self_test):
        parser.print_help()
        return 0

    print("FAILED" if failures else "ALL OK")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
