"""Скачать и распаковать офлайн-модель Vosk для русских команд.

Запуск из папки capri:

    python tools/setup_voice.py

Архив модели ~45 МБ, на диске ~87 МБ. После установки интернет не нужен.
По умолчанию кладётся в ``assets/voice/vosk-model-small-ru-0.22``.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_URL = "https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip"
TARGET = os.path.join(ROOT, "assets", "voice", "vosk-model-small-ru-0.22")


def looks_like_model(path: str) -> bool:
    return (
        os.path.isfile(os.path.join(path, "am", "final.mdl"))
        or os.path.isfile(os.path.join(path, "conf", "model.conf"))
    )


def download(url: str, destination: str) -> None:
    print(f"Скачиваю {url}")
    with urllib.request.urlopen(url, timeout=60) as response:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        last_report = -1
        with open(destination, "wb") as output:
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                output.write(chunk)
                done += len(chunk)
                if total:
                    percent = done * 100 // total
                    if percent >= last_report + 10:
                        last_report = percent
                        print(f"  {percent}% ({done // (1024 * 1024)} МБ)")
    print("Скачивание завершено.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Установка русской модели Vosk")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--force", action="store_true", help="переустановить модель")
    parser.add_argument("--check", action="store_true", help="только проверить наличие")
    args = parser.parse_args()

    if looks_like_model(TARGET) and not args.force:
        print(f"Модель уже установлена: {TARGET}")
        return 0
    if args.check:
        print(f"Модель не найдена: {TARGET}")
        return 1

    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    temp_dir = tempfile.mkdtemp(prefix="capri_vosk_")
    archive = os.path.join(temp_dir, "model.zip")
    try:
        download(args.url, archive)
        print("Распаковываю…")
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(temp_dir)
        extracted = [
            os.path.join(temp_dir, entry)
            for entry in os.listdir(temp_dir)
            if os.path.isdir(os.path.join(temp_dir, entry))
        ]
        if not extracted:
            print("В архиве нет папки модели.")
            return 1
        source = extracted[0]
        if os.path.isdir(TARGET):
            shutil.rmtree(TARGET)
        shutil.move(source, TARGET)
    except Exception as exc:  # noqa: BLE001
        print(f"Ошибка установки: {exc}")
        return 1
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    if not looks_like_model(TARGET):
        print(f"После распаковки модель не найдена: {TARGET}")
        return 1
    print(f"Готово: {TARGET}")
    print("Теперь: pip install -r requirements-voice.txt")
    print("Проверка: python tools/test_voice.py --tts \"танцуй\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())
