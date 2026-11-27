"""Локальный движок распознавания Vosk (только русский).

Модель загружается в отдельном QThread: это ~1 секунда и десятки мегабайт,
GUI в это время не должен замирать. Сам Vosk — офлайн-ASR, не LLM: он только
выдаёт текст, все решения принимает ``voice/commands.py``. Модель маленькая
русская (vosk-model-small-ru-0.22), поэтому голосовой ввод работает только
на русском языке.
"""
from __future__ import annotations

import json

from PyQt6.QtCore import QObject, QThread, pyqtSignal, pyqtSlot

from voice.commands import grammar


class VoskWorker(QObject):
    ready = pyqtSignal()
    recognized = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, model_path: str):
        super().__init__()
        self._model_path = model_path
        self._model = None
        self._grammar_json = json.dumps(grammar(), ensure_ascii=False)

    @pyqtSlot()
    def load(self) -> None:
        if self._model is not None:
            self.ready.emit()
            return
        try:
            from voice.model import is_russian_model

            if not is_russian_model(self._model_path):
                self.failed.emit(
                    "Голосовой ввод пока только на русском: "
                    "нужна модель vosk-model-small-ru-0.22."
                )
                return

            from vosk import Model, SetLogLevel

            SetLogLevel(-1)
            self._model = Model(self._model_path)
            self.ready.emit()
        except Exception as exc:  # noqa: BLE001 - сообщаем пользователю, не падаем
            self.failed.emit(f"Не удалось загрузить голосовую модель: {exc}")

    @pyqtSlot(bytes)
    def recognize(self, pcm: bytes) -> None:
        if self._model is None:
            self.load()
        if self._model is None:
            return
        if not pcm:
            self.recognized.emit("")
            return
        try:
            from vosk import KaldiRecognizer

            try:
                recognizer = KaldiRecognizer(self._model, 16000, self._grammar_json)
            except Exception:
                # Если конкретная модель не умеет грамматику — обычный режим.
                recognizer = KaldiRecognizer(self._model, 16000)
            recognizer.AcceptWaveform(pcm)
            result = json.loads(recognizer.FinalResult())
            self.recognized.emit(str(result.get("text") or "").strip())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"Ошибка распознавания: {exc}")


class VoskEngine(QObject):
    """Обёртка над worker'ом: поток, сигналы, аккуратное завершение."""

    ready = pyqtSignal()
    recognized = pyqtSignal(str)
    failed = pyqtSignal(str)
    _request = pyqtSignal(bytes)

    def __init__(self, model_path: str, parent=None):
        super().__init__(parent)
        self.model_path = model_path
        self._is_ready = False
        self._thread = QThread(self)
        self._worker = VoskWorker(model_path)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.load)
        self._thread.finished.connect(self._worker.deleteLater)
        self._request.connect(self._worker.recognize)
        self._worker.ready.connect(self._on_ready)
        self._worker.recognized.connect(self.recognized)
        self._worker.failed.connect(self.failed)

    @property
    def is_ready(self) -> bool:
        return self._is_ready

    def start(self) -> None:
        if not self._thread.isRunning():
            self._thread.start()

    def recognize(self, pcm: bytes) -> None:
        if self._thread.isRunning():
            self._request.emit(pcm)

    def stop(self) -> None:
        if self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(5000)

    def _on_ready(self) -> None:
        self._is_ready = True
        self.ready.emit()
