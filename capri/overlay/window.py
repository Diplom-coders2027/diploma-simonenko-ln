"""Прозрачное overlay-окно Капри: анимации, перч, диалоги, файлы."""
from __future__ import annotations

import os
import random
import time
from typing import Optional

from PyQt6.QtCore import (
    QPoint,
    QPointF,
    QRect,
    QTimer,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QVBoxLayout,
    QWidget,
)

from colony.actions import confirm_recall
from core import paths
from core.event_bus import EventBus
from core.state import MAX_SIZE, MIN_SIZE, SIZE_NAMES, CapriState, needs_save
from dialogue.engine import DialogueEngine
from overlay.animator import LYING_CLIPS, Animator, lie_spot
from overlay.context_menu import CapriContextMenu
from overlay.settings import SettingsDialog
from overlay.speech_bubble import SpeechBubble
from overlay.walker import EdgeWalker, is_footstep

# Обычные клипы -> клипы для перча.
PERCH_MAP = {
    "idle": "perch",
    "idle_blink": "perch_blink",
    "glitch": "perch_glitch",
    "dance": "perch_music",
    "arrive": "perch_arrive",
    "grin": "perch_blink",
}

# Обычные клипы -> их варианты для позы лёжа.
LYING_MAP = {
    "idle": "laydown",
    "idle_blink": "laydown_blink",
    "glitch": "laydown_glitch",
    "grin": "laydown_blink",
    "perch": "laydown",
    "perch_blink": "laydown_blink",
    "perch_glitch": "laydown_glitch",
    "perch_sleep": "laydown_sleep",
    "perch_leave": "laydown_leave",
}

# Клипы, после которых возвращаемся к контекстной анимации.
TRANSIENT_CLIPS = {
    "idle_blink",
    "glitch",
    "grin",
    "wake",
    "arrive",
    "perch_blink",
    "perch_glitch",
    "perch_arrive",
    "perch_leave",
    "laydown_blink",
    "laydown_blink_glitch",
    "laydown_glitch",
    "laydown_leave",
}

# Пауза между репликами: чаще — значит спам при переключении окон.
SAY_COOLDOWNS = {
    "greeting": 5.0,
    "pet": 4.0,
    "sleep": 8.0,
    "wake": 8.0,
    "dance": 6.0,
    "lie_down": 4.0,
    "file": 4.0,
    "file_create": 4.0,
    "file_delete": 4.0,
    "file_move": 4.0,
    "size": 3.0,
    "perch": 6.0,
    "perch_leave": 5.0,
    "error": 5.0,
    "colony_recall": 4.0,
}
DEFAULT_SAY_COOLDOWN = 12.0
GLOBAL_SAY_GAP = 5.0

# Ходьба по кромке: сдвиги меньше этого остаются мгновенными, чтобы не
# дёргаться на округлении; допуск «Капри стоит над окном».
WALK_MIN_PX = 24
LEDGE_TOLERANCE = 8


def _neighbor_size(size: int, step: int) -> int:
    """Соседний пресет относительно *size* (-1 — меньше, +1 — больше).

    Если size не совпадает ни с одним пресетом, отсчёт идёт от ближайшего.
    """
    sizes = sorted(SIZE_NAMES)
    index = min(range(len(sizes)), key=lambda i: abs(sizes[i] - size))
    return sizes[max(0, min(len(sizes) - 1, index + int(step)))]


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
        # Animator всегда стартует играющим: сохранённое «Анимация: выкл»
        # применяем сами, иначе после перезапуска кадры снова идут.
        if not state.animation_enabled:
            self.animator.pause()
        self.animator.size_changed.connect(self._on_animator_size_changed)
        self.animator.finished.connect(self._on_clip_finished)
        self.animator.frame_changed.connect(self._sync_mask)
        self.animator.frame_advanced.connect(self._on_frame_advanced)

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
        # Кромка, на которой Капри сидит: (rect окна, rect экрана). Пока она та же,
        # переезд идёт пешком; для любой другой кромки — мгновенно.
        self._ledge: Optional[tuple[QRect, QRect]] = None
        # Лежит на кромке (геометрия окна при этом шире — см. Animator.set_lying).
        self._lying = False

        self._say_at: dict[str, float] = {}
        self._last_lines: dict[str, str] = {}
        self._last_say_any = 0.0
        # В пузыре реплика Капри (а не служебная плашка): ей соответствует разговорная поза.
        self._speech = False
        # Что уже лежит в state.json (снимок без летучих полей). None — ещё не писали.
        # Пока состояние не изменилось, файл не трогаем: Capri живёт на флешке,
        # а лишние записи изнашивают её и не дают безопасно извлечь.
        self._saved_state: Optional[dict] = None
        self._save_failed = False
        # Контроллер колонии подключается из main.py (attach_colony).
        self.colony = None

        self.menu = CapriContextMenu(self)
        self._walk = EdgeWalker(self)
        self.move(self._rest_pos)
        self._sync_mask()

        # Фоновая проверка «не изменилось ли что-то»: позиция взгляда при переезде
        # с окна на окно меняется без явного сохранения. Сама по себе она файл не пишет.
        self._save_timer = QTimer(self)
        self._save_timer.timeout.connect(self._flush_state)
        self._save_timer.start(30000)

        self._fidget_timer = QTimer(self)
        self._fidget_timer.setSingleShot(True)
        self._fidget_timer.timeout.connect(self._fidget)
        self._schedule_fidget()

        self._dance_timer = QTimer(self)
        self._dance_timer.setSingleShot(True)
        self._dance_timer.timeout.connect(lambda: self.play(self._context_clip(), restart=False))

        self.bus.on("say", self._on_say)
        # Настроение считает только MoodController (main.py): если окно тоже
        # меняет state.mood, каждое событие "mood" учитывается дважды.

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
            self._save_state()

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

    @property
    def walking(self) -> bool:
        return self._walk.is_walking

    @property
    def lying(self) -> bool:
        return self._lying

    # --- размер и позиция --------------------------------------------
    def set_size(self, size: int) -> None:
        size = max(MIN_SIZE, min(MAX_SIZE, int(size)))
        if size == self.state.size:
            return
        # Геометрия меняется: идти дальше бессмысленно, следующая посадка — мгновенная.
        walking = self._walk.is_walking
        self._leave_ledge()
        lying = self._lying
        if lying:
            # Поза лёжа привязана к размеру: при смене размера Капри садится.
            self._set_lying(False)
        self.state.size = size
        self.animator.set_base_size(size)
        if lying:
            self._restore_pose()
        elif walking and self._perched and not self._sleeping:
            self.play(self._context_clip(), restart=False)
        self.menu.sync()
        self._save_state()
        if not self._sleeping:
            self.say("size")

    def size_step(self, delta: int) -> None:
        """Соседний размер: -1 меньше, +1 больше (для голосовых команд)."""
        target = _neighbor_size(self.state.size, delta)
        if target == self.state.size:
            self.show_notice("Дальше некуда — это предел.", 1800)
            return
        self.set_size(target)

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
        self._speech = False
        # Пузырь погас — разговорная поза заканчивается.
        if self.animator.current_name in ("perch_talk", "laydown_talk"):
            self.play(self._context_clip(), restart=False)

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
        if self._lying:
            return "laydown_sleep" if self._sleeping else "laydown"
        if self._sleeping:
            return "perch_sleep" if self._perched else "sleep"
        if self._walk.is_walking:
            return "walk"
        return "perch" if self._perched else "idle"

    def _map_for_context(self, name: str) -> str:
        if self._lying:
            return name if name in LYING_CLIPS else LYING_MAP.get(name, name)
        if self._perched and not self._sleeping:
            return PERCH_MAP.get(name, name)
        return name

    def play(self, name: str, restart: bool = True) -> None:
        if not self.state.animation_enabled:
            return
        if self._lying and name not in LYING_CLIPS and name not in LYING_MAP:
            # Клип нарисован для другой позы: сначала Капри садится.
            self.sit_up()
        name = self._map_for_context(name)
        self.animator.load_clip(name, restart=restart)
        self.state.current_clip = self.animator.current_name
        self._place_bubble()

    def _on_clip_finished(self, name: str) -> None:
        if name == "laydown_leave":
            # Последний кадр пуст: геометрию «лёжа» снимаем, пока Капри не видно.
            self._set_lying(False)
        if name in ("arrive", "perch_arrive", "perch_leave", "wake") or name in TRANSIENT_CLIPS:
            self.play(self._context_clip(), restart=False)
            # Реплику перебил короткий клип (глитч, моргание): разговор продолжается.
            if self._speech:
                self._talk()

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
            elif self._lying and current == "laydown":
                roll = random.random()
                if roll < 0.05:
                    self.play("laydown_glitch")
                    self.bus.emit("sound", "glitch")
                elif roll < 0.40:
                    self.play("laydown_blink")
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
            self.menu.sync()
            return
        was_perched = self._perched
        self.state.perch_enabled = enabled
        if not enabled:
            self.detach_perch()
        self.menu.sync()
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
        self._leave_ledge()
        self._perched = False
        self._rest_pos = self.pos()
        if self._lying and not self.state.animation_enabled:
            # Растворяться некому (анимация выключена): позу снимаем сразу.
            self._set_lying(False)
            self._restore_pose()
        else:
            self.play("perch_leave")
        self.menu.sync()
        self.perch_changed.emit(False)

    def leave_perch(self) -> None:
        if not self._perched:
            self.state.perch_enabled = False
            self.menu.sync()
            self._save_state()
            return
        self.detach_perch()
        self.state.perch_enabled = False
        self.menu.sync()
        self._save_state()
        self.say("perch_leave")

    def perch_to(self, rect: QRect, screen_rect: QRect) -> None:
        """Сажает бедро на верхнюю кромку rect (координаты Qt, логические).

        Если под ногами та же кромка, Капри идёт к новой позиции пешком;
        на любую другую кромку переезжает мгновенно.
        """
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

        if self._lying:
            # Лёжа не ходит: на той же кромке лежит на месте, на другую
            # ложится мгновенно.
            self._lie_on(rect, screen_rect, hip_x)
            return

        seat = self._pos_for(rect, screen_rect, hip_x)
        if (seat - self.pos()).manhattanLength() > 1:
            if self._can_walk(rect, screen_rect, hip_x):
                # Идём в сторону цели и после ходьбы смотрим туда же.
                self._face(hip_x < self._hip_screen_x())
                self._walk.retarget(
                    self._pos_for(rect, screen_rect, hip_x, pose="walk"),
                    self._pos_for(rect, screen_rect, hip_x),
                )
            else:
                was_walking = self._walk.is_walking
                self._walk.cancel()
                # Гистерезис, чтобы Капри не дёргалась влево-вправо у центра экрана.
                # Применяем только когда переезжать нужно: без переезда взгляд не трогаем.
                centre = screen_rect.center().x()
                if hip_x > centre + 40:
                    self._face(True)
                elif hip_x < centre - 40:
                    self._face(False)
                self.move(self._pos_for(rect, screen_rect, hip_x))
                self._place_bubble()
                if was_walking:
                    self.play(self._context_clip(), restart=False)
        self._ledge = (rect, screen_rect)

        if self._sleeping:
            if self.animator.current_name != "perch_sleep":
                self.play("perch_sleep", restart=False)
            return
        if self.animator.current_name in ("idle", "idle_blink", "sleep", "wake", "grin"):
            self.play("perch", restart=False)

    def _pos_for(
        self, rect: QRect, screen_rect: QRect, hip_x: float, pose: str = "perch"
    ) -> QPoint:
        """Позиция окна, при которой бедро стоит на кромке rect в позе *pose*."""
        hip = self.animator.hip_offset()
        # Верх головы в позе: если окно у самого верха экрана, сдвигаем посадку
        # вниз, иначе голову обрежет край экрана (как Headroom в C#).
        headroom = Animator.pose_headroom(self.animator.base_size, pose)
        ledge_y = max(rect.top(), screen_rect.top() + headroom)
        x = max(
            screen_rect.left(),
            min(int(round(hip_x - hip.x())), screen_rect.right() - self.width() + 1),
        )
        return QPoint(x, int(round(ledge_y - hip.y())))

    def _can_walk(self, rect: QRect, screen_rect: QRect, hip_x: float) -> bool:
        """Идти можно только по опоре: та же кромка, тот же экран, и Капри
        сейчас стоит над прямоугольником нового окна."""
        if self._ledge is None or self._sleeping or not self.animator.playing:
            return False
        last_rect, last_screen = self._ledge
        if abs(rect.top() - last_rect.top()) > 1 or screen_rect != last_screen:
            return False
        here = self._hip_screen_x()
        if not (rect.left() - LEDGE_TOLERANCE <= here <= rect.right() + LEDGE_TOLERANCE):
            return False
        # Начинаем идти только за заметный сдвиг, но уже начатую ходьбу доводим.
        return abs(hip_x - here) >= WALK_MIN_PX or self._walk.is_walking

    def _face(self, facing_left: bool) -> None:
        if facing_left != self.animator.facing_left:
            self.animator.set_facing_left(facing_left)
            self.state.facing_left = facing_left

    def _hip_screen_x(self) -> float:
        return self.x() + self.animator.hip_offset().x()

    def _leave_ledge(self) -> None:
        """Кромка осталась позади: остановить ходьбу и забыть опору."""
        self._walk.cancel()
        self._ledge = None

    # --- лёжа ---------------------------------------------------------
    def _anchor_point(self) -> QPointF:
        """Точка Капри, которая стоит на кромке (бедро сидя, опора лёжа)."""
        return QPointF(self.x(), self.y()) + self.animator.hip_offset()

    def _lie_target(self, rect: QRect, screen_rect: QRect, hip_x: float) -> QPoint:
        """Позиция окна для позы лёжа: сторона, где есть место, и точка опоры.

        Вызывать при уже переключённой геометрии лёжа: бедро и ширина окна другие.
        """
        spot = lie_spot(
            hip_x, rect, screen_rect, self.animator.base_size, self.animator.facing_left
        )
        if spot is not None:
            self._face(spot[0])
            hip_x = spot[1]
        return self._pos_for(rect, screen_rect, hip_x, pose="laydown")

    def _set_lying(self, lying: bool) -> None:
        if lying == self._lying:
            return
        self._lying = lying
        self.animator.set_lying(lying)
        self.menu.sync()

    def _lie_on(self, rect: QRect, screen_rect: QRect, hip_x: float) -> None:
        """Пересадить лежащую Капри на кромку; на той же кромке не трогаем."""
        same = (
            self._ledge is not None
            and self._ledge[0] == rect
            and self._ledge[1] == screen_rect
        )
        self._ledge = (rect, screen_rect)
        if same:
            return
        self.move(self._lie_target(rect, screen_rect, hip_x))
        self._place_bubble()

    def lie_down(self, say_it: bool = True) -> bool:
        """Лечь на кромку, где сидит. False — лечь сейчас нельзя.

        Спящая, перетаскиваемая или сидящая не на окне Капри не ложится;
        без анимации клипы не меняются, поэтому тоже остаётся сидеть.
        """
        if self._lying:
            return True
        if self._sleeping or self._dragging or not self._perched or self._ledge is None:
            return False
        if not self.state.animation_enabled:
            return False
        # Шла — дотягиваем до места: ложатся из позы сидя.
        self._walk.finish_now()
        rect, screen_rect = self._ledge
        ratio = max(0.21, min(0.69, float(self.state.perch_ratio)))
        self._set_lying(True)
        self.move(
            self._lie_target(rect, screen_rect, rect.left() + rect.width() * ratio)
        )
        # Отдельной анимации «лечь» нет: переход закрывает глитч, как в оригинале.
        self.play("laydown_glitch")
        if say_it:
            self.say("lie_down", force=True)
        return True

    def sit_up(self) -> None:
        """Сесть с лёжа; спящая при этом просыпается."""
        if not self._lying:
            return
        self._sleeping = False
        anchor = self._anchor_point()
        self._set_lying(False)
        if self._perched and self._ledge is not None:
            # Точка опоры остаётся на кромке; сидя на ней стоит бедро.
            self.move(self._pos_for(self._ledge[0], self._ledge[1], anchor.x()))
        if self.state.animation_enabled:
            self.play("perch_glitch" if self._perched else "idle")
        else:
            self._restore_pose()
        self.menu.sync()

    def _restore_pose(self) -> None:
        """Показать контекстный клип после смены геометрии — даже без анимации.

        Лежачий арт не помещается в окно сидя, поэтому статичный кадр нужной
        позы ставится в любом случае: ``play()`` при выключенной анимации
        клип не меняет.
        """
        if self.state.animation_enabled:
            self.play(self._context_clip(), restart=False)
        else:
            self.animator.load_clip(self._context_clip(), restart=False)
            self.state.current_clip = self.animator.current_name

    def toggle_lie(self) -> None:
        """«Лечь / Встать» из меню и трея."""
        if self._lying:
            self.sit_up()
        elif not self.lie_down():
            self.show_notice("Лечь можно только на кромке окна — и не во сне.", 3000)

    # --- диалоги ------------------------------------------------------
    def _greeting_category(self) -> str:
        hour = time.localtime().tm_hour
        if hour < 5 or hour >= 23:
            return "night"
        if 5 <= hour < 11:
            return "morning"
        return "greeting"

    def _greet(self) -> None:
        # Лёжа не приветствует: сначала садится.
        self.sit_up()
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
        self._speech = True
        self.bubble.show_text(text, duration)
        self._place_bubble()
        if category != "sleep":
            self.bus.emit("sound", "say")
        self._talk()

    def _talk(self) -> None:
        """Пока показана реплика, Капри играет «говорящую» позу — на окне и лёжа.

        Перебиваем только покой: танец, появление, глитч и ходьбу не трогаем.
        """
        if (
            self._sleeping
            or self._walk.is_walking
            or self._dragging
            or not self._speech
            or not self.bubble.isVisible()
        ):
            return
        current = self.animator.current_name
        if self._lying:
            if current in ("laydown", "laydown_talk", "laydown_blink"):
                self.play("laydown_talk", restart=False)
        elif self._perched and current in ("perch", "perch_talk", "perch_blink"):
            self.play("perch_talk", restart=False)

    def _on_say(self, category: str = "greeting") -> None:
        self.say(category)

    # --- сон и пробуждение -------------------------------------------
    def go_to_sleep(self) -> None:
        if self._sleeping:
            return
        self._sleeping = True
        # Шла — дотягиваем до места посадки: спящая Капри не идёт.
        self._walk.finish_now()
        # Лёжа спит в позе лёжа, на окне — perch_sleep, без окна — sleep.
        self.play(self._context_clip())
        self.say("sleep", force=True)
        self.bus.emit("sound", "sleep")
        self.menu.sync()

    def wake_up(self) -> None:
        if not self._sleeping:
            return
        was_lying = self._lying
        self._sleeping = False
        if was_lying:
            # Проснувшись, Капри садится; переход (глитч) показывает sit_up.
            self.sit_up()
        else:
            # Отдельного perch_wake нет: на окне показываем короткое моргание.
            self.play("perch_blink" if self._perched else "wake")
        self.say("wake", force=True)
        self.bus.emit("sound", "wake")
        self.menu.sync()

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
        self.menu.sync()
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

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.state, colony=self.colony, parent=self)
        dlg.action_requested.connect(self._on_settings_action)
        if dlg.exec():
            self.apply_settings(dlg.values())

    def attach_colony(self, colony) -> None:
        """Подключает контроллер колонии (main.py): о нём узнают меню и настройки."""
        self.colony = colony
        self.menu.add_colony(colony)

    def _on_settings_action(self, action: str) -> None:
        if action == "center":
            self.center_on_screen()
        elif action == "workspace":
            self._open_workspace()
        elif action == "metadata":
            self._show_window_meta()
        elif action == "pet":
            self._pet()
        elif action == "colony_recall" and self.colony is not None:
            confirm_recall(self, self.colony)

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
        self.state.lie_down_enabled = bool(values.get("lie_down_enabled", True))
        if not self.state.lie_down_enabled and not self._sleeping:
            # Выключили — незачем лежать в ожидании сна.
            self.sit_up()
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

        self.menu.sync()
        self._save_state()
        self.settings_applied.emit()
        self.show_notice("Настройки сохранены", 2000)
        # Обновляем файловый блок-лист
        self._drop_handler.refresh_blocked()

    def refresh_menu(self) -> None:
        self.menu.sync()

    def show_notice(self, text: str, duration_ms: int = 2500) -> None:
        """Короткая служебная плашка без выбора реплики из phrases.json."""
        text = (text or "").strip()
        if not text:
            return
        now = time.time()
        self.state.bubble_text = text
        self.state.bubble_until = now + duration_ms / 1000.0
        # Плашка — не речь: разговорную позу она не включает.
        self._speech = False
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
            and not self._walk.is_walking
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
    def _on_frame_advanced(self, name: str, index: int) -> None:
        """Шаг звучит на тех кадрах walk, когда ступня касается кромки."""
        if self._walk.is_walking and is_footstep(name, index):
            self.bus.emit("sound", "step")

    def set_sound_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(self.state.sound_enabled):
            return
        self.state.sound_enabled = enabled
        self.bus.emit("sound_toggle", enabled)
        self.menu.sync()
        self._save_state()
        if enabled:
            self.bus.emit("sound", "click")

    def set_animation_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(self.state.animation_enabled):
            return
        if not enabled:
            # До сброса флага: play() при выключенной анимации не меняет клип.
            self._walk.finish_now()
        self.state.animation_enabled = enabled
        if enabled:
            self.animator.play()
        else:
            self.animator.pause()
        self.menu.sync()
        self._save_state()

    # --- файлы и метаданные ------------------------------------------
    def _workspace_dir(self) -> str:
        # На носителе «только чтение» папку создать нельзя. Путь всё равно
        # возвращаем: работа с файлами закончится понятной ошибкой в момент
        # записи, а не падением на старте.
        try:
            os.makedirs(paths.WORKSPACE_DIR, exist_ok=True)
        except OSError:
            pass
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
            self._leave_ledge()
            if self._perched:
                self._perched = False
                self.perch_changed.emit(False)
            self.state.perch_enabled = False
            self.menu.sync()
            was_lying = self._lying
            if was_lying:
                # Лёжа сначала садится: dangle нарисован для другого окна.
                self.sit_up()
            self.play("dangle", restart=False)
            if was_lying:
                # Окно сузилось и сдвинулось: курсор держит ту же точку тела.
                self._drag_offset = (self._drag_start + self._drag_offset) - self.pos()
                target = event.globalPosition().toPoint() - self._drag_offset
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
        self.menu.sync()
        self.menu.exec(event.globalPos())

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            event.ignore()
            return
        step = 1 if event.angleDelta().y() > 0 else -1
        self.set_size(_neighbor_size(self.state.size, step))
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
        elif self._lying and current == "laydown":
            self.play("laydown_blink")
        elif self._perched and current == "perch":
            self.play("perch_blink")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        current = self.animator.current_name
        if current in ("idle_blink", "perch_blink", "laydown_blink", "laydown_blink_glitch"):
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
        """Явное сохранение (действие пользователя, выход): пишем, если что-то изменилось."""
        self._write_state(background=False)

    def _flush_state(self) -> None:
        """Тик таймера: то же, но настроение, которое затухает само, не считается."""
        self._write_state(background=True)

    def _write_state(self, background: bool) -> None:
        try:
            if not self._perched:
                self._rest_pos = self.pos()
            self.state.x = self._rest_pos.x()
            self.state.y = self._rest_pos.y()
            self.state.facing_left = self.animator.facing_left
            self.state.current_clip = self.animator.current_name
            if not self.state_path:
                return
            view = self.state.persistent()
            if not needs_save(view, self._saved_state, background=background):
                return  # на диске то же самое
            self.state.save(self.state_path)
            self._saved_state = view
            self._save_failed = False
        except Exception as exc:  # noqa: BLE001
            # «Только чтение» будет падать на каждом тике: ругаемся один раз —
            # до первой удавшейся записи.
            if self._save_failed:
                return
            self._save_failed = True
            print(f"save state error: {exc}")
            if self._ready:
                self.show_notice(
                    "Не получается сохранить настройки: диск защищён от записи?", 4500
                )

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
