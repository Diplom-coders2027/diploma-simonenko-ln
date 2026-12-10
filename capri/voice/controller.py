"""Оркестратор голосовых команд: хоткей -> запись -> Vosk -> команда."""
from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from voice.commands import match_command
from voice.engine import VoskEngine
from voice.model import NO_MULTIMEDIA, find_model, setup_hint, vosk_available
from voice.hotkey import GlobalHotkey
from voice.recorder import PushToTalkRecorder, multimedia_available


class VoiceController(QObject):
    status = pyqtSignal(str)
    error = pyqtSignal(str)
    heard = pyqtSignal(str)
    command = pyqtSignal(str)
    listening = pyqtSignal()
    enabled_changed = pyqtSignal(bool)

    def __init__(self, state, voice_dir: str, app, parent=None):
        super().__init__(parent)
        self.state = state
        self.voice_dir = voice_dir
        self.recorder = PushToTalkRecorder(parent=self)
        self.hotkey = GlobalHotkey(app, self)
        self._engine: Optional[VoskEngine] = None
        self._enabled = bool(state.voice_enabled)
        self._pending_listen = False

        self.recorder.started.connect(self.listening)
        self.recorder.finished.connect(self._on_audio)
        self.recorder.failed.connect(self._on_recorder_error)
        self.hotkey.activated.connect(self.toggle)

    @property
    def hotkey_label(self) -> str:
        return self.hotkey.combo or "хоткей недоступен"

    def start(self) -> None:
        """Вызывается после подключения сигналов в main.py."""
        if self._enabled:
            self._activate()

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self.state.voice_enabled = enabled
        if enabled:
            self._activate()
        else:
            self._pending_listen = False
            if self.recorder.is_recording:
                self.recorder.stop()
            self.hotkey.unregister()
            self._stop_engine()
            self.status.emit("Голосовые команды выключены")
        self.enabled_changed.emit(enabled)

    def listen(self) -> None:
        """Начать запись. Повторный вызов во время записи — остановить."""
        if not self._enabled:
            self.set_enabled(True)
            if self._engine is None:
                # set_enabled уже попробовал подготовить движок и объяснил
                # причину; второй одинаковой подсказки не нужно.
                self._pending_listen = False
                return
        if self.recorder.is_recording:
            self.recorder.stop()
            return
        if self._engine is None or not self._engine.is_ready:
            self._pending_listen = True
            if not self._ensure_engine():
                self._pending_listen = False
            return
        self._pending_listen = False
        if not self.recorder.start():
            self._pending_listen = False

    def toggle(self) -> None:
        if not self._enabled:
            return
        if self.recorder.is_recording:
            self.recorder.stop()
        else:
            self.listen()

    def shutdown(self) -> None:
        self._enabled = False
        self._pending_listen = False
        if self.recorder.is_recording:
            self.recorder.stop()
        self.hotkey.unregister()
        self._stop_engine()

    # --- внутреннее ---------------------------------------------------
    def _activate(self) -> None:
        if not multimedia_available():
            # lite-сборка: хоткей под голос не занимаем, микрофона всё равно нет.
            self.error.emit(NO_MULTIMEDIA)
            return
        if not self.hotkey.is_supported:
            self.error.emit(
                "Глобальный хоткей доступен только в Windows. "
                "Используйте пункт «Слушать команду» в меню."
            )
        elif not self.hotkey.register():
            self.error.emit(
                "Не удалось назначить глобальный хоткей: комбинация занята. "
                "Пользуйтесь пунктом «Слушать команду» в меню."
            )
        self._ensure_engine()

    def _ensure_engine(self) -> bool:
        if self._engine is not None:
            return True
        if not multimedia_available():
            self.error.emit(NO_MULTIMEDIA)
            return False
        if not vosk_available():
            self.error.emit(setup_hint())
            return False
        model_path = find_model(self.voice_dir)
        if not model_path:
            self.error.emit(setup_hint())
            return False

        self._engine = VoskEngine(model_path, self)
        self._engine.ready.connect(self._on_ready)
        self._engine.recognized.connect(self._on_text)
        self._engine.failed.connect(self._on_engine_error)
        self._engine.start()
        self.status.emit("Загружаю голосовую модель…")
        return True

    def _stop_engine(self) -> None:
        if self._engine is not None:
            self._engine.stop()
            self._engine.deleteLater()
            self._engine = None

    def _on_ready(self) -> None:
        if self.sender() is not self._engine:
            return
        if self._pending_listen:
            # Не стартуем запись внутри слота загрузки модели: даём event loop
            # дорисовать статус и только потом включаем микрофон.
            QTimer.singleShot(0, self._start_pending_listen)

    def _start_pending_listen(self) -> None:
        if self._enabled and self._pending_listen:
            self.listen()

    def _on_audio(self, pcm: bytes) -> None:
        if not self._enabled:
            return
        if not pcm or len(pcm) < 4000:
            self.error.emit("Не расслышала. Попробуйте ещё раз.")
            return
        if self._engine is None:
            self.error.emit(setup_hint())
            return
        self.status.emit("Разбираю фразу…")
        self._engine.recognize(pcm)

    def _on_text(self, text: str) -> None:
        if not self._enabled:
            return
        if self.sender() is not self._engine:
            return
        text = (text or "").strip()
        if not text:
            self.error.emit("Не расслышала. Попробуйте ещё раз.")
            return
        self.heard.emit(text)
        name = match_command(text)
        if name:
            self.command.emit(name)
        else:
            self.error.emit(
                f"Не поняла: «{text}». Скажите, например, «танцуй» или «сядь на окно»."
            )

    def _on_engine_error(self, message: str) -> None:
        if self.sender() is not self._engine:
            return
        self._pending_listen = False
        # Следующая попытка должна создать движок заново, а не застрять
        # на объекте, который уже не загрузился.
        engine = self._engine
        self._engine = None
        if engine is not None:
            engine.stop()
            engine.deleteLater()
        self.error.emit(message)

    def _on_recorder_error(self, message: str) -> None:
        if not self._enabled:
            return
        self._pending_listen = False
        self.error.emit(message)
