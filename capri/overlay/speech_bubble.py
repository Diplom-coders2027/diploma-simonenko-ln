"""Пузырь с репликой Капри: печатная машинка, fade-in/out, размещение над окном."""
from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QRect,
    QTimer,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (
    QGraphicsOpacityEffect,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core import fonts


class SpeechBubble(QWidget):
    """Пузырь с репликой и эффектом печатной машинки."""

    geometry_changed = pyqtSignal()
    dismissed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        # Пузырь никогда не должен перехватывать клики у Капри и у окон под ней.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.label.setStyleSheet(
            "QLabel {"
            "  background: rgba(14, 10, 18, 236);"
            "  color: #f6ecff;"
            "  border: 1px solid rgba(255, 42, 109, 200);"
            "  border-radius: 12px;"
            "  padding: 9px 13px;"
            f"  font-family: '{fonts.FONT_FAMILIES['ui']}';"
            "  font-size: 13px;"
            "}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)

        self._opacity = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._opacity)
        self._opacity.setOpacity(0.0)
        self._anim = QPropertyAnimation(self._opacity, b"opacity")
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutQuad)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._fade_out)

        self._type_timer = QTimer(self)
        self._type_timer.setInterval(16)
        self._type_timer.timeout.connect(self._type_step)

        self._full_text = ""
        self._shown = 0
        self.hide()

    def show_text(self, text: str, duration_ms: Optional[int] = None) -> None:
        text = (text or "").strip()
        if not text:
            return
        self._hide_timer.stop()
        self._type_timer.stop()
        self._full_text = text
        self._shown = 0

        width = 300 if len(text) > 42 else max(150, min(300, 24 + len(text) * 7))
        self.label.setFixedWidth(width)
        self.label.setText("")
        self.adjustSize()

        self._anim.stop()
        # Если предыдущая реплика ещё гасла, у анимации остался подключён
        # _hide_after_fade. Без отключения он сработает после нового
        # появления и мгновенно спрячет пузырь.
        try:
            self._anim.finished.disconnect(self._hide_after_fade)
        except Exception:
            pass
        self._anim.setStartValue(self._opacity.opacity())
        self._anim.setEndValue(1.0)
        self.show()
        self.raise_()
        self._anim.start()

        if len(text) > 240:
            self.label.setText(text)
            self._shown = len(text)
            self.adjustSize()
            self.geometry_changed.emit()
        else:
            self._type_timer.start()

        if duration_ms is None:
            duration_ms = max(2600, min(9500, len(text) * 55 + 1400))
        self._hide_timer.start(duration_ms)

    def _type_step(self) -> None:
        if self._shown >= len(self._full_text):
            self._type_timer.stop()
            return
        self._shown = min(len(self._full_text), self._shown + 2)
        self.label.setText(self._full_text[: self._shown])
        self.adjustSize()
        self.geometry_changed.emit()

    def _fade_out(self) -> None:
        self._hide_timer.stop()
        self._type_timer.stop()
        self._anim.stop()
        self._anim.setStartValue(self._opacity.opacity())
        self._anim.setEndValue(0.0)
        try:
            self._anim.finished.disconnect(self._hide_after_fade)
        except Exception:
            pass
        self._anim.finished.connect(self._hide_after_fade)
        self._anim.start()

    def _hide_after_fade(self) -> None:
        try:
            self._anim.finished.disconnect(self._hide_after_fade)
        except Exception:
            pass
        self.hide()
        self.dismissed.emit()

    def place_above(self, anchor: QRect) -> None:
        """Над Капри; если сверху нет места — под ней."""
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        x = anchor.center().x() - self.width() // 2
        y = anchor.top() - self.height() - 8
        if y < area.top() + 6:
            y = anchor.bottom() + 8
        x = max(area.left() + 6, min(x, area.right() - self.width() - 6))
        y = max(area.top() + 6, min(y, area.bottom() - self.height() - 6))
        self.move(x, y)
        self.raise_()
