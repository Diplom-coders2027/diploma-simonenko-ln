"""Запись короткой фразы с микрофона по кнопке/хоткею.

Никакого «всегда слушаю»: запись начинается только после действия
пользователя и сама останавливается после паузы или по таймауту.
"""
from __future__ import annotations

import importlib.util
import os
import sys

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from voice.audio import TARGET_RATE, rms_int16, to_vosk_pcm
from voice.model import NO_MULTIMEDIA


def multimedia_available() -> bool:
    """Есть ли Qt Multimedia в этом окружении: в lite-сборке его нет."""
    try:
        return importlib.util.find_spec("PyQt6.QtMultimedia") is not None
    except (ImportError, ValueError):
        return False


def _multimedia():
    """Qt Multimedia импортируется только по надобности: его загрузка тянет
    за собой плагины записи, которые на старте не нужны."""
    if sys.platform == "win32":
        # Родной бэкенд Windows (Media Foundation) вместо FFmpeg: в сборке нет
        # ~20 МБ библиотек FFmpeg, а микрофон пишет в том же формате.
        os.environ.setdefault("QT_MEDIA_BACKEND", "windows")
    from PyQt6.QtMultimedia import (  # noqa: PLC0415
        QAudioFormat,
        QAudioSource,
        QMediaDevices,
    )

    return QAudioFormat, QAudioSource, QMediaDevices


class PushToTalkRecorder(QObject):
    started = pyqtSignal()
    finished = pyqtSignal(bytes)  # 16 кГц mono int16
    failed = pyqtSignal(str)

    def __init__(
        self,
        max_seconds: float = 6.0,
        silence_ms: int = 1200,
        parent=None,
    ):
        super().__init__(parent)
        self.max_seconds = max(1.0, float(max_seconds))
        self.silence_ms = max(300, int(silence_ms))
        self._source = None
        self._io = None
        self._format = None
        self._buffer = bytearray()
        self._speech_ms = 0.0
        self._quiet_ms = 0.0
        self._total_ms = 0.0
        self._finishing = False
        self._recording = False

        self._tick = QTimer(self)
        self._tick.setInterval(100)
        self._tick.timeout.connect(self._check_silence)

        self._limit = QTimer(self)
        self._limit.setSingleShot(True)
        self._limit.timeout.connect(self.stop)

    @property
    def is_recording(self) -> bool:
        return self._recording

    def start(self) -> bool:
        if self._recording:
            return True
        try:
            QAudioFormat, QAudioSource, QMediaDevices = _multimedia()
        except ImportError:
            self.failed.emit(NO_MULTIMEDIA)
            return False

        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            self.failed.emit("Микрофон не найден. Проверьте настройки звука Windows.")
            return False

        fmt = QAudioFormat()
        fmt.setSampleRate(TARGET_RATE)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            # Vosk всё равно получит 16 кГц mono: конвертация в voice/audio.py.
            fmt = device.preferredFormat()
            if fmt.channelCount() <= 0 or fmt.sampleRate() <= 0:
                self.failed.emit("Микрофон не поддерживает подходящий формат записи.")
                return False

        self._buffer.clear()
        self._speech_ms = 0.0
        self._quiet_ms = 0.0
        self._total_ms = 0.0
        self._finishing = False
        self._format = fmt

        try:
            self._source = QAudioSource(device, fmt, self)
            self._source.setVolume(1.0)
            self._io = self._source.start()
        except Exception as exc:  # noqa: BLE001 - микрофон не должен ронять GUI
            self._cleanup()
            self.failed.emit(f"Не удалось открыть микрофон: {exc}")
            return False
        if self._io is None:
            self._cleanup()
            self.failed.emit("Не удалось открыть микрофон. Проверьте доступ к нему в Windows.")
            return False

        self._io.readyRead.connect(self._read)
        self._recording = True
        self._tick.start()
        self._limit.start(int(self.max_seconds * 1000))
        self.started.emit()
        return True

    def stop(self) -> None:
        self._finish()

    def _read(self) -> None:
        if self._io is None:
            return
        chunk = bytes(self._io.readAll())
        if not chunk:
            return
        self._buffer.extend(chunk)
        if self._format is None:
            return
        fmt = self._format
        bytes_per_second = max(
            1,
            fmt.sampleRate() * fmt.channelCount() * fmt.bytesPerSample(),
        )
        duration_ms = len(chunk) * 1000.0 / bytes_per_second
        self._total_ms += duration_ms

        # Детектор тишины работает для int16 (самый частый формат).
        if fmt.sampleFormat() == _multimedia()[0].SampleFormat.Int16:
            level = rms_int16(chunk)
            if level >= 300.0:
                self._speech_ms += duration_ms
                self._quiet_ms = 0.0
            elif self._speech_ms >= 250.0:
                self._quiet_ms += duration_ms

    def _check_silence(self) -> None:
        if not self._recording:
            return
        if self._speech_ms >= 300.0 and self._quiet_ms >= self.silence_ms:
            self._finish()
        elif self._total_ms >= self.max_seconds * 1000.0:
            self._finish()

    def _finish(self) -> None:
        if not self._recording or self._finishing:
            return
        self._finishing = True
        if self._io is not None:
            self._buffer.extend(bytes(self._io.readAll()))
        fmt = self._format
        data = bytes(self._buffer)
        self._cleanup()

        if not data or fmt is None:
            self.finished.emit(b"")
            return

        # Модуль уже загружен: запись шла через QAudioSource.
        SampleFormat = _multimedia()[0].SampleFormat
        sample_format = fmt.sampleFormat()
        if sample_format == SampleFormat.Int16:
            fmt_name = "int16"
        elif sample_format == SampleFormat.Float:
            fmt_name = "float"
        elif sample_format == SampleFormat.Int32:
            fmt_name = "int32"
        elif sample_format == SampleFormat.UInt8:
            fmt_name = "uint8"
        else:
            fmt_name = ""

        pcm = to_vosk_pcm(
            data,
            fmt.sampleRate(),
            fmt.channelCount(),
            fmt_name,
        )
        self.finished.emit(pcm)

    def _cleanup(self) -> None:
        self._recording = False
        self._tick.stop()
        self._limit.stop()
        if self._io is not None:
            try:
                self._io.readyRead.disconnect(self._read)
            except Exception:
                pass
            self._io = None
        if self._source is not None:
            try:
                self._source.stop()
            except Exception:
                pass
            self._source.deleteLater()
            self._source = None
        self._format = None
