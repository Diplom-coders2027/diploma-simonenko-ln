"""Прозрачное overlay-окно Капри: анимации, перч, диалоги, файлы."""
from __future__ import annotations

import math
import os
import random
import time
from typing import Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QTimer,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import QActionGroup, QGuiApplication, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QLabel,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from core import fonts, paths
from core.event_bus import EventBus
from core.state import MAX_SIZE, MIN_SIZE, SIZE_NAMES, CapriState
from dialogue.engine import DialogueEngine
from overlay.animator import Animator
from overlay.settings import SettingsDialog

# Обычные клипы -> клипы для перча.
PERCH_MAP = {
    "idle": "perch",
    "idle_blink": "perch_blink",
    "idle_blink_glitch": "perch_blink_glitch",
    "glitch": "perch_glitch",
    "dance": "perch_music",
    "arrive": "perch_arrive",
    "grin": "perch_blink",
}

# Клипы, после которых возвращаемся к контекстной анимации.
TRANSIENT_CLIPS = {
    "idle_blink",
    "idle_blink_glitch",
    "blink",
    "blink_glitch",
    "glitch",
    "grin",
    "wake",
    "arrive",
    "leave",
    "perch_blink",
    "perch_blink_glitch",
    "perch_glitch",
    "perch_arrive",
    "perch_leave",
}

# Пауза между репликами: чаще — значит спам при переключении окон.
SAY_COOLDOWNS = {
    "greeting": 5.0,
    "pet": 4.0,
    "sleep": 8.0,
    "wake": 8.0,
    "dance": 6.0,
    "file": 4.0,
    "file_create": 4.0,
    "file_delete": 4.0,
    "file_move": 4.0,
    "size": 3.0,
    "perch": 6.0,
    "perch_leave": 5.0,
    "error": 5.0,
}
DEFAULT_SAY_COOLDOWN = 12.0
GLOBAL_SAY_GAP = 5.0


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


class CapriWindow(QWidget):
    """Главное окно. Геометрия кадра — в Animator."""

    petted = pyqtSignal()
    file_dropped = pyqtSignal(str)
    perch_changed = pyqtSignal(bool)
    activity = pyqtSignal()
    voice_listen_requested = pyqtSignal()
    voice_enabled_requested = pyqtSignal(bool)
    chatter_enabled_requested = pyqtSignal(bool)
    events_enabled_requested = pyqtSignal(bool)
    reminder_requested = pyqtSignal(int)
    reminder_cancel_requested = pyqtSignal()
    settings_applied = pyqtSignal()

    def __init__(
        self,
        state: CapriState,
        bus: EventBus,
        assets_dir: str,
        state_path: Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.state = state
        self.bus = bus
        self.assets_dir = assets_dir
        self.state_path = state_path
        self.engine = DialogueEngine(assets_dir)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAcceptDrops(True)
        self.setWindowTitle("Capri")
        icon_path = os.path.join(assets_dir, "capri.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.animator = Animator(assets_dir, self)
        self.animator.set_base_size(state.size)
        self.animator.set_facing_left(state.facing_left)
        self.animator.size_changed.connect(self._on_animator_size_changed)
        self.animator.finished.connect(self._on_clip_finished)
        self.animator.frame_changed.connect(self._sync_mask)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.animator)
        self.setFixedSize(self.animator.size())

        self.bubble = SpeechBubble()
        self.bubble.geometry_changed.connect(self._place_bubble)
        self.bubble.dismissed.connect(self._clear_bubble_state)

        self._ready = False
        self._rest_pos = QPoint(int(state.x), int(state.y))
        self._drag_offset: Optional[QPoint] = None
        self._drag_start = QPoint()
        self._press_time = 0.0
        self._moved = False
        self._dragging = False
        self._perched = False
        self._sleeping = False
        self._placing_bubble = False

        self._say_at: dict[str, float] = {}
        self._last_lines: dict[str, str] = {}
        self._last_say_any = 0.0

        self._build_context_menu()
        self.move(self._rest_pos)
        self._sync_mask()

        self._save_timer = QTimer(self)
        self._save_timer.timeout.connect(self._save_state)
        self._save_timer.start(10000)

        self._fidget_timer = QTimer(self)
        self._fidget_timer.setSingleShot(True)
        self._fidget_timer.timeout.connect(self._fidget)
        self._schedule_fidget()

        self._dance_timer = QTimer(self)
        self._dance_timer.setSingleShot(True)
        self._dance_timer.timeout.connect(lambda: self.play(self._context_clip(), restart=False))

        self.bus.on("say", self._on_say)
        self.bus.on("animation", self._on_animation)
        self.bus.on("mood", self._on_mood)

        # --- файловый drop-handler и голосовые файловые операции -----
        from files.drop_handler import FileDropHandler  # noqa: PLC0415
        from files.voice_actions import VoiceFileController  # noqa: PLC0415
        self._drop_handler = FileDropHandler(
            state=self.state,
            say_fn=self.say,
            notice_fn=self.show_notice,
        )
        self._voice_files = VoiceFileController(
            drop_handler=self._drop_handler,
            workspace=self._workspace_dir(),
            say_fn=self.say,
            notice_fn=self.show_notice,
            open_dir_fn=self._open_workspace,
            parent=self,
        )

        self.show()
        self._ready = True
        if not state.placed:
            self._center_window()
            state.placed = True

    # --- свойства для main/tray --------------------------------------
    @property
    def perched(self) -> bool:
        return self._perched

    @property
    def sleeping(self) -> bool:
        return self._sleeping

    @property
    def dragging(self) -> bool:
        return self._dragging

    # --- меню ---------------------------------------------------------
    def _build_context_menu(self) -> None:
        self.menu = QMenu(self)
        self.menu.setStyleSheet(
            "QMenu { background: rgba(14,10,18,240); color: #f6ecff;"
            " border: 1px solid rgba(255,42,109,170); border-radius: 8px; padding: 4px; }"
            "QMenu::item { padding: 6px 24px; border-radius: 4px; }"
            "QMenu::item:selected { background: rgba(255,42,109,150); }"
            "QMenu::item:disabled { color: rgba(246,236,255,90); }"
        )

        self.act_talk = self.menu.addAction("💬 Поговорить")
        self.act_talk.triggered.connect(self._greet)

        self.act_dance = self.menu.addAction("🎵 Потанцевать")
        self.act_dance.triggered.connect(self._dance)

        self.act_sleep = self.menu.addAction("😴 Спать")
        self.act_sleep.triggered.connect(self.toggle_sleep)

        self.act_perch = self.menu.addAction("🪟 Сидеть на окнах")
        self.act_perch.setCheckable(True)
        self.act_perch.triggered.connect(self.set_perch_enabled)

        self.act_down = self.menu.addAction("⬇️ Слезть с окна")
        self.act_down.triggered.connect(self.leave_perch)

        remind_menu = self.menu.addMenu("⏰ Напомнить")
        for minutes, title in (
            (5, "Через 5 минут"),
            (10, "Через 10 минут"),
            (20, "Через 20 минут"),
            (30, "Через полчаса"),
            (60, "Через час"),
        ):
            action = remind_menu.addAction(title)
            action.triggered.connect(
                lambda _checked=False, value=minutes: self.reminder_requested.emit(value)
            )
        remind_menu.addSeparator()
        act_cancel_reminders = remind_menu.addAction("Отменить все напоминания")
        act_cancel_reminders.triggered.connect(
            lambda _checked=False: self.reminder_cancel_requested.emit()
        )

        self.menu.addSeparator()

        self.act_listen = self.menu.addAction("🎙️ Слушать команду")
        self.act_listen.triggered.connect(lambda _checked=False: self.voice_listen_requested.emit())

        self.menu.addSeparator()
        self.act_settings = self.menu.addAction("⚙️ Настройки")
        self.act_settings.triggered.connect(self.open_settings)

        self.menu.addSeparator()
        self.act_quit = self.menu.addAction("❌ Выход")
        self.act_quit.triggered.connect(self.quit_app)
        self.menu.aboutToShow.connect(self._sync_menu)

    def _sync_menu(self) -> None:
        self.act_perch.setChecked(bool(self.state.perch_enabled))
        self.act_down.setEnabled(self._perched)
        self.act_sleep.setText("☀️ Разбудить" if self._sleeping else "😴 Спать")

    # --- размер и позиция --------------------------------------------
    def set_size(self, size: int) -> None:
        size = max(MIN_SIZE, min(MAX_SIZE, int(size)))
        if size == self.state.size:
            return
        self.state.size = size
        self.animator.set_base_size(size)
        self._sync_menu()
        self._save_state()
        if not self._sleeping:
            self.say("size")

    def size_step(self, delta: int) -> None:
        """Соседний размер: -1 меньше, +1 больше (для голосовых команд)."""
        sizes = sorted(SIZE_NAMES)
        try:
            index = sizes.index(self.state.size)
        except ValueError:
            index = min(range(len(sizes)), key=lambda i: abs(sizes[i] - self.state.size))
        target = max(0, min(len(sizes) - 1, index + int(delta)))
        if target == index:
            self.show_notice("Дальше некуда — это предел.", 1800)
            return
        self.set_size(sizes[target])

    def _on_animator_size_changed(self, old_hip: QPointF, new_hip: QPointF) -> None:
        self.setFixedSize(self.animator.size())
        self._sync_mask()
        if not self._ready:
            return
        if not self._perched:
            screen_point = self.pos() + old_hip.toPoint()
            self.move(screen_point - new_hip.toPoint())
            self._rest_pos = self.pos()
        self._place_bubble()

    def _center_window(self) -> None:
        screen = QGuiApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.move(
            area.center().x() - self.width() // 2,
            area.center().y() - self.height() // 2,
        )
        self._rest_pos = self.pos()

    def center_on_screen(self) -> None:
        # «Вернуть на место» — это осознанный уход с окна, а не временный детач.
        self.set_perch_enabled(False, quiet=True)
        self._center_window()
        self._rest_pos = self.pos()
        self._place_bubble()
        self._save_state()

    def _clear_bubble_state(self) -> None:
        self.state.bubble_text = None
        self.state.bubble_until = 0.0

    def _place_bubble(self) -> None:
        if self._placing_bubble or not self.bubble.isVisible():
            return
        self._placing_bubble = True
        try:
            self.bubble.place_above(self.frameGeometry())
        finally:
            self._placing_bubble = False

    def _sync_mask(self) -> None:
        region = self.animator.current_mask()
        if region.isEmpty():
            return
        self.setMask(region)

    # --- клипы --------------------------------------------------------
    def _context_clip(self) -> str:
        if self._sleeping:
            return "perch_sleep" if self._perched else "sleep"
        return "perch" if self._perched else "idle"

    def _map_for_context(self, name: str) -> str:
        if self._perched and not self._sleeping:
            return PERCH_MAP.get(name, name)
        return name

    def play(self, name: str, restart: bool = True) -> None:
        if not self.state.animation_enabled:
            return
        name = self._map_for_context(name)
        self.animator.load_clip(name, restart=restart)
        self.state.current_clip = self.animator.current_name
        self._place_bubble()

    def _on_clip_finished(self, name: str) -> None:
        if name in ("arrive", "perch_arrive"):
            self.play(self._context_clip(), restart=False)
        elif name in ("leave", "perch_leave"):
            self.play(self._context_clip(), restart=False)
        elif name == "wake":
            self.play(self._context_clip(), restart=False)
        elif name in TRANSIENT_CLIPS:
            self.play(self._context_clip(), restart=False)

    def _schedule_fidget(self) -> None:
        self._fidget_timer.start(random.randint(5000, 11000))

    def _fidget(self) -> None:
        try:
            if self._dragging or self._sleeping:
                return
            current = self.animator.current_name
            if not self._perched and current == "idle":
                roll = random.random()
                if roll < 0.06:
                    self.play("glitch")
                    self.bus.emit("sound", "glitch")
                elif roll < 0.42:
                    self.play("idle_blink")
            elif self._perched and current == "perch":
                roll = random.random()
                if roll < 0.05:
                    self.play("perch_glitch")
                    self.bus.emit("sound", "glitch")
                elif roll < 0.40:
                    self.play("perch_blink")
        finally:
            self._schedule_fidget()

    # --- перч ---------------------------------------------------------
    def set_perch_enabled(self, enabled: bool, quiet: bool = False) -> None:
        enabled = bool(enabled)
        if enabled == bool(self.state.perch_enabled) and not quiet:
            self._sync_menu()
            return
        was_perched = self._perched
        self.state.perch_enabled = enabled
        if not enabled:
            self.detach_perch()
        self._sync_menu()
        # detach_perch уже сообщил False; второй сигнал не нужен.
        if enabled or not was_perched:
            self.perch_changed.emit(enabled)
        self._save_state()
        if enabled and not quiet:
            self.say("perch")

    def detach_perch(self) -> None:
        """Внутренний детач: настройка perch_enabled не меняется."""
        if not self._perched:
            return
        self._perched = False
        self._rest_pos = self.pos()
        self.play("perch_leave")
        self._sync_menu()
        self.perch_changed.emit(False)

    def leave_perch(self) -> None:
        if not self._perched:
            self.state.perch_enabled = False
            self._sync_menu()
            self._save_state()
            return
        self.detach_perch()
        self.state.perch_enabled = False
        self._sync_menu()
        self._save_state()
        self.say("perch_leave")

    def perch_to(self, rect: QRect, screen_rect: QRect) -> None:
        """Сажает бедро на верхнюю кромку rect (координаты Qt, логические)."""
        if not self.state.perch_enabled or self._dragging:
            return

        first_time = not self._perched
        if first_time:
            self._perched = True
            self._rest_pos = self.pos()
            if not self._sleeping:
                self.play("perch_arrive")
            self.perch_changed.emit(True)

        ratio = max(0.21, min(0.69, float(self.state.perch_ratio)))
        hip_x = rect.left() + rect.width() * ratio
        # Гистерезис, чтобы Капри не дёргалась влево-вправо у центра экрана.
        centre = screen_rect.center().x()
        if hip_x > centre + 40:
            facing_left = True
        elif hip_x < centre - 40:
            facing_left = False
        else:
            facing_left = self.animator.facing_left
        if facing_left != self.animator.facing_left:
            self.animator.set_facing_left(facing_left)
            self.state.facing_left = facing_left

        hip = self.animator.hip_offset()
        # Верх головы в текущей позе: если окно у самого верха экрана, сдвигаем
        # посадку вниз, иначе голову обрежет край экрана (как Headroom в C#).
        headroom = max(0, int(math.ceil(hip.y() - self.animator.body_rect().top())))
        ledge_y = max(rect.top(), screen_rect.top() + headroom)
        target = QPoint(
            int(round(hip_x - hip.x())),
            int(round(ledge_y - hip.y())),
        )
        target.setX(
            max(screen_rect.left(), min(target.x(), screen_rect.right() - self.width() + 1))
        )
        if (target - self.pos()).manhattanLength() > 1:
            self.move(target)
            self._place_bubble()

        if self._sleeping:
            if self.animator.current_name != "perch_sleep":
                self.play("perch_sleep", restart=False)
            return
        if self.animator.current_name in (
            "idle",
            "idle_blink",
            "idle_blink_glitch",
            "sleep",
            "wake",
            "grin",
        ):
            self.play("perch", restart=False)

    # --- диалоги ------------------------------------------------------
    def _greeting_category(self) -> str:
        hour = time.localtime().tm_hour
        if hour < 5 or hour >= 23:
            return "night"
        if 5 <= hour < 11:
            return "morning"
        return "greeting"

    def _greet(self) -> None:
        self.play("arrive")
        self.say(self._greeting_category(), force=True)
        self.bus.emit("mood", 5)

    def say(self, category: str, force: bool = False) -> None:
        if not category:
            return
        if self._sleeping and category not in ("sleep", "wake"):
            return

        now = time.time()
        if not force:
            cooldown = SAY_COOLDOWNS.get(category, DEFAULT_SAY_COOLDOWN)
            if now - self._say_at.get(category, 0.0) < cooldown:
                return
            if now - self._last_say_any < GLOBAL_SAY_GAP:
                return

        text = None
        previous = self._last_lines.get(category)
        candidate = None
        for _ in range(3):
            candidate = self.engine.pick(category, self.state)
            if candidate and candidate != previous:
                text = candidate
                break
        if not text:
            text = candidate
        if not text:
            return

        self._say_at[category] = now
        self._last_say_any = now
        self._last_lines[category] = text
        self.state.bubble_text = text
        duration = max(2600, min(9500, len(text) * 55 + 1400))
        self.state.bubble_until = now + duration / 1000.0
        self.bubble.show_text(text, duration)
        self._place_bubble()
        if category != "sleep":
            self.bus.emit("sound", "say")

    def _on_say(self, category: str = "greeting") -> None:
        self.say(category)

    def _on_animation(self, name: str) -> None:
        if name == "sleep":
            self.go_to_sleep()
        elif name == "wake":
            self.wake_up()
        elif name in ("perch", "perch_blink", "perch_glitch"):
            if self._perched:
                self.play(name)
            else:
                self.play("idle")
        else:
            self.play(name)

    def _on_mood(self, delta: int) -> None:
        self.state.mood = max(0, min(100, self.state.mood + int(delta)))

    # --- сон и пробуждение -------------------------------------------
    def go_to_sleep(self) -> None:
        if self._sleeping:
            return
        self._sleeping = True
        self.play("perch_sleep" if self._perched else "sleep")
        self.say("sleep", force=True)
        self.bus.emit("sound", "sleep")
        self._sync_menu()

    def wake_up(self) -> None:
        if not self._sleeping:
            return
        self._sleeping = False
        # Отдельного perch_wake нет: на окне показываем короткое моргание.
        self.play("perch_blink" if self._perched else "wake")
        self.say("wake", force=True)
        self.bus.emit("sound", "wake")
        self._sync_menu()

    def toggle_sleep(self) -> None:
        if self._sleeping:
            self.wake_up()
        else:
            self.go_to_sleep()

    def _dance(self) -> None:
        self._sleeping = False
        self.play("dance")
        self.say("dance", force=True)
        self.bus.emit("sound", "click")
        self.bus.emit("mood", 3)
        self._sync_menu()
        self._dance_timer.start(5200)

    # --- публичные действия для голосовых команд ---------------------
    def dance(self) -> None:
        self._dance()

    def pet(self) -> None:
        self._pet()

    def show_window_meta(self) -> None:
        self._show_window_meta()

    def voice_file_select(self) -> bool:
        self.state.last_interaction = time.time()
        return self._voice_files.select_file()

    def voice_file_info(self) -> bool:
        self.state.last_interaction = time.time()
        return self._voice_files.show_info()

    def voice_file_delete(self) -> bool:
        self.state.last_interaction = time.time()
        return self._voice_files.delete_file()

    def voice_file_move(self) -> bool:
        self.state.last_interaction = time.time()
        return self._voice_files.move_file()

    def voice_file_rename(self) -> bool:
        self.state.last_interaction = time.time()
        return self._voice_files.rename_file()

    def voice_file_copy(self) -> bool:
        self.state.last_interaction = time.time()
        return self._voice_files.copy_file()

    def voice_file_create(self) -> bool:
        self.state.last_interaction = time.time()
        return self._voice_files.create_file()

    def voice_open_workspace(self) -> bool:
        self.state.last_interaction = time.time()
        return self._voice_files.open_workspace()

    def launch_site(self, command: str) -> Optional[str]:
        """Открыть вкладку браузера по команде (из tools/browser_shortcuts.py)."""
        try:
            from tools.browser_shortcuts import open_site

            name = open_site(command)
            if name:
                self.show_notice(f"Открываю «{name}»", 2500)
            return name
        except Exception as exc:  # noqa: BLE001
            self.show_notice(f"Не удалось открыть сайт: {exc}", 4000)
            return None

    def launch_app(self, command: str) -> Optional[str]:
        """Запустить приложение по команде (из tools/app_shortcuts.py)."""
        try:
            from tools.app_shortcuts import open_app

            name = open_app(command)
            if name:
                self.show_notice(f"Запускаю «{name}»", 2500)
            return name
        except Exception as exc:  # noqa: BLE001
            self.show_notice(f"Не удалось запустить приложение: {exc}", 4000)
            return None

    def _launch_shortcut(self) -> None:
        """Пункт контекстного меню: запрашивает команду и открывает сайт/приложение."""
        from PyQt6.QtWidgets import QInputDialog

        text, ok = QInputDialog.getText(
            self,
            "Открыть",
            "Команда сайта или приложения (например, «открой ютуб»):",
        )
        if not ok or not text.strip():
            return
        command = text.strip()
        if self.launch_site(command):
            return
        if self.launch_app(command):
            return
        self.show_notice(f"Не знаю команду «{command}»", 3000)

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.state, self)
        dlg.action_requested.connect(self._on_settings_action)
        if dlg.exec():
            self.apply_settings(dlg.values())

    def _on_settings_action(self, action: str) -> None:
        if action == "center":
            self.center_on_screen()
        elif action == "workspace":
            self._open_workspace()
        elif action == "metadata":
            self._show_window_meta()
        elif action == "pet":
            self._pet()

    def apply_settings(self, values: dict) -> None:
        """Применяет снимок из SettingsDialog (отдельно — для тестов)."""
        old = {
            "voice": bool(self.state.voice_enabled),
            "chatter": bool(self.state.chatter_enabled),
            "events": bool(self.state.events_enabled),
        }

        # Настройки, которыми владеет само окно.
        self.state.taskbar_fallback = bool(values["taskbar_fallback"])
        self.state.perch_ratio = float(values["perch_ratio"])
        self.state.sleep_threshold = float(values["sleep_threshold"])
        self.state.reminders_enabled = bool(values["reminders_enabled"])
        self.state.reminder_minutes = int(values["reminder_minutes"])
        self.state.system_reactions_enabled = bool(
            values["system_reactions_enabled"]
        )
        self.state.file_blocked_paths = list(values.get("file_blocked_paths") or [])
        if "size" in values and values["size"] is not None:
            self.set_size(int(values["size"]))
        self.set_perch_enabled(bool(values["perch_enabled"]), quiet=True)
        self.set_sound_enabled(bool(values["sound_enabled"]))
        self.set_animation_enabled(bool(values["animation_enabled"]))

        # Планировщики и голосовой контроллер сами обновят state и таймеры.
        if bool(values["chatter_enabled"]) != old["chatter"]:
            self.chatter_enabled_requested.emit(bool(values["chatter_enabled"]))
        if bool(values["events_enabled"]) != old["events"]:
            self.events_enabled_requested.emit(bool(values["events_enabled"]))
        if bool(values["voice_enabled"]) != old["voice"]:
            self.voice_enabled_requested.emit(bool(values["voice_enabled"]))

        self._sync_menu()
        self._save_state()
        self.settings_applied.emit()
        self.show_notice("Настройки сохранены", 2000)
        # Обновляем файловый блок-лист
        self._drop_handler.refresh_blocked()

    def refresh_menu(self) -> None:
        self._sync_menu()

    def show_notice(self, text: str, duration_ms: int = 2500) -> None:
        """Короткая служебная плашка без выбора реплики из phrases.json."""
        text = (text or "").strip()
        if not text:
            return
        now = time.time()
        self.state.bubble_text = text
        self.state.bubble_until = now + duration_ms / 1000.0
        self.bubble.show_text(text, duration_ms)
        self._place_bubble()

    def show_reminder(self, text: str) -> None:
        """Сработавшее напоминание: разбудить, показать и подать звук."""
        text = (text or "").strip()
        if not text:
            return
        if self._sleeping:
            self.wake_up()
        self.state.last_interaction = time.time()
        self.play("grin")
        self.bus.emit("sound", "say")
        self.show_notice(f"⏰ {text}", 9000)

    # --- случайные реплики и события ---------------------------------
    def can_chatter(self) -> bool:
        """Можно ли сейчас показать случайную реплику, не перебивая другую."""
        return (
            self.isVisible()
            and not self._sleeping
            and not self._dragging
            and not self.bubble.isVisible()
        )

    def run_random_event(self, event) -> None:
        """Проигрывает случайное событие: анимация/звук + реплика."""
        if not self.can_chatter():
            return
        key = getattr(event, "key", "")
        animation = getattr(event, "animation", None)
        sound = getattr(event, "sound", None)
        category = getattr(event, "category", None)

        if key == "look" and not self._perched:
            self.animator.set_facing_left(not self.animator.facing_left)
            self.state.facing_left = self.animator.facing_left

        if animation == "dance":
            # Танец зациклен: сами возвращаемся к контекстному клипу.
            self.play("dance")
            self._dance_timer.start(5200)
        elif animation:
            self.play(animation)
        if sound:
            self.bus.emit("sound", sound)
        if category:
            self.say(category, force=True)

    # --- звук и анимация ---------------------------------------------
    def set_sound_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(self.state.sound_enabled):
            return
        self.state.sound_enabled = enabled
        self.bus.emit("sound_toggle", enabled)
        self._sync_menu()
        self._save_state()
        if enabled:
            self.bus.emit("sound", "click")

    def _toggle_sound(self) -> None:
        self.set_sound_enabled(not self.state.sound_enabled)

    def set_animation_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(self.state.animation_enabled):
            return
        self.state.animation_enabled = enabled
        if enabled:
            self.animator.play()
        else:
            self.animator.pause()
        self._sync_menu()
        self._save_state()

    def _toggle_animation(self) -> None:
        self.set_animation_enabled(not self.state.animation_enabled)

    # --- файлы и метаданные ------------------------------------------
    def _workspace_dir(self) -> str:
        os.makedirs(paths.WORKSPACE_DIR, exist_ok=True)
        return paths.WORKSPACE_DIR

    def _open_workspace(self) -> None:
        workspace = self._workspace_dir()
        try:
            import sys

            if sys.platform == "win32":
                os.startfile(workspace)
            elif sys.platform == "darwin":
                import subprocess

                subprocess.run(["open", workspace], check=False)
            else:
                import subprocess

                subprocess.run(["xdg-open", workspace], check=False)
        except Exception as exc:  # noqa: BLE001
            self.say("error")
            print(f"Не удалось открыть папку: {exc}")

    def _show_window_meta(self) -> None:
        try:
            from events.window_metadata import get_active_window_metadata

            meta = get_active_window_metadata()
            if not meta.get("Заголовок"):
                self.bubble.show_text("Нет активного окна (или это окно Капри).", 4000)
                self._place_bubble()
                return
            lines = [
                f"Окно: {meta.get('Заголовок', '—')}",
                f"Процесс: {meta.get('Процесс', '—')} (PID {meta.get('PID', '—')})",
                f"CPU: {meta.get('CPU%', 0)}%   RAM: {meta.get('RAM (MB)', 0)} MB",
            ]
            exe = meta.get("Exe")
            if exe:
                lines.append(f"Exe: {exe}")
            self.bubble.show_text("\n".join(lines), 8000)
            self._place_bubble()
        except Exception as exc:  # noqa: BLE001
            self.bubble.show_text(f"Ошибка: {exc}", 4000)
            self._place_bubble()

    # --- мышь и перетаскивание ---------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.state.last_interaction = time.time()
            self.activity.emit()
            if self._sleeping:
                self.wake_up()
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._drag_start = self.pos()
            self._press_time = time.time()
            self._moved = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is None:
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        target = event.globalPosition().toPoint() - self._drag_offset
        if not self._moved and (target - self._drag_start).manhattanLength() > 4:
            self._moved = True
            self._dragging = True
            if self._perched:
                self._perched = False
                self.perch_changed.emit(False)
            self.state.perch_enabled = False
            self._sync_menu()
            self.play("dangle", restart=False)
        if self._moved:
            self.move(target)
            dx = target.x() - self._drag_start.x()
            if dx < -3 and not self.animator.facing_left:
                self.animator.set_facing_left(True)
            elif dx > 3 and self.animator.facing_left:
                self.animator.set_facing_left(False)
            self.state.facing_left = self.animator.facing_left
            self._place_bubble()
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._drag_offset is None:
            super().mouseReleaseEvent(event)
            return
        was_moved = self._moved
        self._drag_offset = None
        self._dragging = False
        self._moved = False
        if was_moved:
            self._rest_pos = self.pos()
            self.play(self._context_clip(), restart=False)
            self._save_state()
        elif time.time() - self._press_time < 0.45:
            self._pet()
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._greet()
            event.accept()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.state.last_interaction = time.time()
        self._sync_menu()
        self.menu.exec(event.globalPos())

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            event.ignore()
            return
        sizes = sorted(SIZE_NAMES)
        try:
            index = sizes.index(self.state.size)
        except ValueError:
            index = min(range(len(sizes)), key=lambda i: abs(sizes[i] - self.state.size))
        step = 1 if event.angleDelta().y() > 0 else -1
        self.set_size(sizes[max(0, min(len(sizes) - 1, index + step))])
        event.accept()

    def _pet(self) -> None:
        self.state.last_interaction = time.time()
        self._sleeping = False
        self.play("grin")
        self.say("pet")
        self.bus.emit("sound", "pet")
        self.bus.emit("mood", 8)
        self.petted.emit()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.state.last_interaction = time.time()
        self.activity.emit()
        if self._sleeping or self._dragging:
            return
        current = self.animator.current_name
        if current == "idle":
            self.play("idle_blink")
        elif self._perched and current == "perch":
            self.play("perch_blink")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        current = self.animator.current_name
        if current in ("idle_blink", "idle_blink_glitch", "perch_blink", "perch_blink_glitch"):
            self.play(self._context_clip(), restart=False)
        super().leaveEvent(event)

    # --- drag & drop --------------------------------------------------
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls() and self._drop_handler.can_accept(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        self.state.last_interaction = time.time()
        self._drop_handler.handle_drop(event.mimeData())
        self.play("glitch")
        self.bus.emit("sound", "click")
        self.bus.emit("mood", 2)
        event.acceptProposedAction()

    # --- состояние ----------------------------------------------------
    def _save_state(self) -> None:
        try:
            if not self._perched:
                self._rest_pos = self.pos()
            self.state.x = self._rest_pos.x()
            self.state.y = self._rest_pos.y()
            self.state.facing_left = self.animator.facing_left
            self.state.current_clip = self.animator.current_name
            if self.state_path:
                self.state.save(self.state_path)
        except Exception as exc:  # noqa: BLE001
            print(f"save state error: {exc}")

    def save_state(self) -> None:
        """Публичная обёртка для main/трея."""
        self._save_state()

    def greet(self) -> None:
        """Публичная обёртка: приветствие из трея."""
        self._greet()

    def show_window(self) -> None:
        self.show()
        self.raise_()

    def quit_app(self) -> None:
        self._save_state()
        self.bubble.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: N802
        # Alt+F4 и крестик не должны убивать питомца: только через меню.
        self._save_state()
        self.bubble.hide()
        self.hide()
        event.ignore()
