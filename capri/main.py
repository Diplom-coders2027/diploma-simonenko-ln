"""Точка входа Capri Desktop Companion.

Никакого ИИ: только спрайты, таймеры, Win32-метаданные и заранее
написанные реплики. Всё работает локально и офлайн.
"""
from __future__ import annotations

import getpass
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from audio.player import AudioPlayer
from colony import actions as colony_actions
from colony.controller import ColonyController
from core import fonts, paths
from core.event_bus import EventBus
from core.state import CapriState
from dialogue.chatter import RandomChatter
from dialogue.random_events import RandomEventScheduler
from events.idle_tracker import IdleTracker
from events.perch_controller import PerchController
from events.reminders import REMINDER_CHOICES, ReminderManager
from events.system_status import SystemStatusWatcher
from events.mood_controller import MoodController
from events.window_tracker import WindowTracker
from overlay.glitch_overlay import GlitchOverlay
from overlay.window import SIZE_NAMES, CapriWindow
from voice.controller import VoiceController

# Какие приложения узнаём и что говорим. Порядок важен: первое совпадение
# выигрывает, поэтому терминалы/редакторы проверяются раньше браузеров.
WINDOW_REACTIONS = (
    (
        ("code", "pycharm", "webstorm", "idea64", "devenv", "terminal",
         "powershell", "cmd.exe", "windowsterminal", "sublime_text"),
        "vscode",
    ),
    (("telegram",), "telegram"),
    (("discord",), "discord"),
    (("steam",), "steam"),
    (("firefox", "chrome", "msedge", "opera", "brave", "browser"), "browser"),
)


def classify_window(title: str, process: str) -> str | None:
    """Возвращает категорию реплики для активного окна или None."""
    haystack = f"{title} {process}".lower()
    for needles, category in WINDOW_REACTIONS:
        if any(needle in haystack for needle in needles):
            return category
    return None


def install_error_log() -> None:
    """Падение не должно молча закрывать питомца: пишем traceback в файл."""
    log_path = os.path.join(paths.APP_DIR, "capri_error.log")

    def hook(exc_type, exc_value, exc_tb):
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        print(text, file=sys.stderr)
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass

    sys.excepthook = hook


def build_tray(
    app: QApplication,
    window: CapriWindow,
    voice: VoiceController,
    colony=None,
) -> QSystemTrayIcon | None:
    """Трей-иконка: те же действия, что в контекстном меню."""
    if not QSystemTrayIcon.isSystemTrayAvailable():
        return None

    tray = QSystemTrayIcon(QIcon(paths.asset("capri.png")), app)
    tray.setToolTip("Капри")
    menu = QMenu()

    act_show = menu.addAction("Показать")
    act_show.triggered.connect(window.show_window)

    act_talk = menu.addAction("Поговорить")
    act_talk.triggered.connect(window.greet)

    act_chatter = menu.addAction("Случайные реплики")
    act_chatter.setCheckable(True)
    act_chatter.triggered.connect(window.chatter_enabled_requested.emit)

    act_events = menu.addAction("Случайные события")
    act_events.setCheckable(True)
    act_events.triggered.connect(window.events_enabled_requested.emit)

    act_listen = menu.addAction("🎤 Слушать команду")
    act_listen.triggered.connect(voice.listen)

    act_voice = menu.addAction("Голосовые команды")
    act_voice.setCheckable(True)
    act_voice.triggered.connect(voice.set_enabled)

    act_perch = menu.addAction("Сидеть на окнах")
    act_perch.setCheckable(True)
    act_perch.triggered.connect(window.set_perch_enabled)

    act_sleep = menu.addAction("Спать")
    act_sleep.triggered.connect(window.toggle_sleep)

    act_lie = menu.addAction("Лечь")
    act_lie.triggered.connect(window.toggle_lie)

    remind_menu = menu.addMenu("⏰ Напомнить")
    for minutes, title in REMINDER_CHOICES:
        action = remind_menu.addAction(title)
        action.triggered.connect(
            lambda checked=False, value=minutes: window.reminder_requested.emit(value)
        )
    remind_menu.addSeparator()
    act_cancel_reminders = remind_menu.addAction("Отменить все напоминания")
    act_cancel_reminders.triggered.connect(
        lambda _checked=False: window.reminder_cancel_requested.emit()
    )

    # Колония появляется в трее, только если контроллер подключён.
    act_colony_spawn = act_colony_recall = None
    if colony is not None:
        colony_menu = menu.addMenu("🦠 Колония")
        act_colony_spawn = colony_menu.addAction("🦠 Размножиться здесь…")
        act_colony_spawn.triggered.connect(
            lambda _checked=False: colony_actions.pick_spawn_folder(window, colony)
        )
        act_colony_recall = colony_menu.addAction("🧹 Собрать колонию")
        act_colony_recall.triggered.connect(
            lambda _checked=False: colony_actions.confirm_recall(window, colony)
        )

    size_menu = menu.addMenu("Размер")
    for size in sorted(SIZE_NAMES):
        action = size_menu.addAction(f"{SIZE_NAMES[size]} — {size}px")
        action.triggered.connect(lambda checked=False, value=size: window.set_size(value))

    act_settings = menu.addAction("⚙️ Настройки")
    act_settings.triggered.connect(window.open_settings)

    menu.addSeparator()
    act_quit = menu.addAction("Выход")
    act_quit.triggered.connect(window.quit_app)

    def sync() -> None:
        act_perch.setChecked(bool(window.state.perch_enabled))
        act_voice.setChecked(bool(window.state.voice_enabled))
        act_chatter.setChecked(bool(window.state.chatter_enabled))
        act_events.setChecked(bool(window.state.events_enabled))
        hotkey = voice.hotkey_label
        act_listen.setText(
            "🎤 Слушать команду" if hotkey == "хоткей недоступен"
            else f"🎤 Слушать команду ({hotkey})"
        )
        act_sleep.setText("Разбудить" if window.sleeping else "Спать")
        act_lie.setText("Встать" if window.lying else "Лечь")
        act_lie.setEnabled(window.lying or (window.perched and not window.sleeping))
        act_perch.setEnabled(not window.dragging)
        if act_colony_spawn is not None:
            act_colony_spawn.setText(colony_actions.spawn_label(colony))
            act_colony_spawn.setEnabled(not colony.sterile and not colony.busy)
            act_colony_recall.setText(colony_actions.recall_label(colony))
            act_colony_recall.setEnabled(bool(colony.members) and not colony.busy)

    menu.aboutToShow.connect(sync)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: window.show_window()
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick
        else None
    )
    tray.show()
    return tray


def main() -> None:
    if "--selfcheck" in sys.argv:
        # Проверка сборки или флешки: окно питомца не запускается, результат — код выхода.
        from core.selfcheck import run_selfcheck  # noqa: PLC0415

        sys.exit(run_selfcheck(build_tray=build_tray))

    install_error_log()

    app = QApplication(sys.argv)
    app.setApplicationName("Capri")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(QIcon(paths.asset("capri.png")))

    # Шрифты регистрируем до создания пузыря: иначе Qt возьмёт системный.
    fonts.load_fonts(paths.ASSETS_DIR)

    state = CapriState.load(paths.STATE_PATH)
    user = getpass.getuser()
    if not state.user_name or state.user_name == "Лев":
        state.user_name = user

    bus = EventBus()
    audio = AudioPlayer(paths.ASSETS_DIR)
    audio.set_enabled(bool(state.sound_enabled))
    bus.on("sound", lambda name: audio.play(name))
    bus.on("sound_toggle", audio.set_enabled)

    window = CapriWindow(
        state,
        bus,
        paths.ASSETS_DIR,
        state_path=paths.STATE_PATH,
    )

    # --- настроение ----------------------------------------------------
    mood = MoodController(state, parent=app)
    glitch = GlitchOverlay()

    def _on_mood_level(level: str) -> None:
        """Реакция на смену уровня настроения."""
        glitch.set_active(level == "bad")
        if level == "bad":
            bus.emit("say", "mood_bad")
        elif level == "good":
            bus.emit("say", "mood_up")

    mood.level_changed.connect(_on_mood_level)
    bus.on("mood", mood.interact)
    # После перезапуска уровень не «меняется», сигнала не будет — синхронизируем сами.
    glitch.set_active(mood.level == "bad")

    # --- напоминания и реакции на состояние системы -------------------
    reminders = ReminderManager(state, parent=app)
    system_status = SystemStatusWatcher(state, parent=app)
    reminders.due.connect(window.show_reminder)

    def add_reminder(minutes: int) -> None:
        reminder_id = reminders.add_minutes(minutes)
        if reminder_id is None:
            window.show_notice("Напоминания выключены в настройках.", 3000)
            return
        window.show_notice(f"⏰ Напомню через {minutes} мин.", 2500)

    def cancel_reminders() -> None:
        count = reminders.cancel_all()
        window.show_notice(
            "Напоминания отменены." if count else "Активных напоминаний нет.",
            2500,
        )

    window.reminder_requested.connect(add_reminder)
    window.reminder_cancel_requested.connect(cancel_reminders)
    system_status.battery_low.connect(
        lambda _percent: bus.emit("say", "battery_low")
    )
    system_status.cpu_hot.connect(lambda _percent: bus.emit("say", "cpu_hot"))

    # --- голосовые команды -------------------------------------------
    voice = VoiceController(state, paths.VOICE_DIR, app)

    def on_voice_command(name: str) -> None:
        # Любая голосовая команда повышает настроение
        bus.emit("mood", 3)
        actions = {
            "sleep": window.go_to_sleep,
            "wake": window.wake_up,
            "perch_on": lambda: window.set_perch_enabled(True),
            "perch_off": window.leave_perch,
            "dance": window.dance,
            "greet": window.greet,
            "size_up": lambda: window.size_step(1),
            "size_down": lambda: window.size_step(-1),
            "home": window.center_on_screen,
            "metadata": window.show_window_meta,
            "sound_on": lambda: window.set_sound_enabled(True),
            "sound_off": lambda: window.set_sound_enabled(False),
            "pet": window.pet,
            "remind_default": lambda: add_reminder(state.reminder_minutes),
            "remind_5": lambda: add_reminder(5),
            "remind_10": lambda: add_reminder(10),
            "remind_20": lambda: add_reminder(20),
            "remind_30": lambda: add_reminder(30),
            "remind_60": lambda: add_reminder(60),
            "remind_cancel": cancel_reminders,
            "file_select": window.voice_file_select,
            "file_info": window.voice_file_info,
            "file_delete": window.voice_file_delete,
            "file_move": window.voice_file_move,
            "file_rename": window.voice_file_rename,
            "file_copy": window.voice_file_copy,
            "file_create": window.voice_file_create,
            "file_workspace": window.voice_open_workspace,
        }
        if name.startswith("launch_site:"):
            window.launch_site(name.split(":", 1)[1])
            return
        if name.startswith("launch_app:"):
            window.launch_app(name.split(":", 1)[1])
            return
        action = actions.get(name)
        if action is not None:
            action()

    def on_voice_status(text: str) -> None:
        if text:
            window.show_notice(f"🎤 {text}", 1800)

    def on_voice_error(text: str) -> None:
        window.show_notice(text, 6000)

    voice.status.connect(on_voice_status)
    voice.error.connect(on_voice_error)
    voice.command.connect(on_voice_command)
    voice.listening.connect(lambda: bus.emit("sound", "click"))
    voice.enabled_changed.connect(lambda _enabled: window.save_state())
    voice.enabled_changed.connect(lambda _enabled: window.refresh_menu())
    window.voice_listen_requested.connect(voice.listen)
    window.voice_enabled_requested.connect(voice.set_enabled)

    # --- случайные реплики и события ---------------------------------
    chatter = RandomChatter(window, state, parent=app)
    random_events = RandomEventScheduler(window, state, parent=app)
    chatter.remark.connect(window.say)
    random_events.triggered.connect(window.run_random_event)

    def on_random_toggle(_enabled: bool) -> None:
        window.save_state()
        window.refresh_menu()

    chatter.enabled_changed.connect(on_random_toggle)
    random_events.enabled_changed.connect(on_random_toggle)
    window.chatter_enabled_requested.connect(chatter.set_enabled)
    window.events_enabled_requested.connect(random_events.set_enabled)

    # --- колония: управляемое размножение в рамках профиля -----------
    colony = ColonyController(paths.APP_DIR, paths.COLONY_PATH, state, parent=app)
    window.attach_colony(colony)

    def on_colony_spawned(path: str) -> None:
        # Реплика в голосе Капри + где именно появилась копия.
        line = window.engine.pick("colony_spawn", state) or "Размножилась!"
        folder = os.path.dirname(path)
        window.show_notice(
            f"{line}\n🦠 {folder}  ({len(colony.members)} из {colony.max_members})",
            6500,
        )
        bus.emit("mood", 4)

    colony.spawned.connect(on_colony_spawned)
    colony.refused.connect(lambda reason: window.show_notice(f"🚫 {reason}", 4500))
    colony.recalled.connect(
        lambda count: bus.emit("say", "colony_recall") if count else None
    )
    colony.changed.connect(lambda _count: window.refresh_menu())

    tray = build_tray(app, window, voice, colony)

    # --- активное окно ------------------------------------------------
    def on_window_change(meta: dict) -> None:
        title = meta.get("Заголовок") or ""
        process = meta.get("Процесс") or ""
        category = classify_window(title, process)
        if category:
            bus.emit("say", category)

    tracker = WindowTracker(interval=3.0)
    tracker.changed.connect(on_window_change)
    tracker.start()

    # --- сон по системному простою -----------------------------------
    # Порог берём из state.json: apply_runtime_settings() вызывается только
    # при сохранении настроек, поэтому захардкоженные 180 с его не заменили бы.
    idle = IdleTracker(threshold=state.sleep_threshold, poll=5.0)
    # На половине пути ко сну Капри ложится на кромку; вернулся раньше — садится.
    idle.drowsy.connect(
        lambda _seconds: window.lie_down(say_it=False) if state.lie_down_enabled else None
    )
    idle.idled.connect(lambda _seconds: window.go_to_sleep())
    idle.active.connect(lambda _seconds: window.wake_up())
    idle.rested.connect(lambda _seconds: window.sit_up())
    window.activity.connect(idle.notify_activity)
    idle.start()

    def apply_runtime_settings() -> None:
        idle.set_threshold(state.sleep_threshold)
        reminders.set_enabled(state.reminders_enabled)
        system_status.set_enabled(state.system_reactions_enabled)

    window.settings_applied.connect(apply_runtime_settings)

    # --- перч на активное окно ---------------------------------------
    perch = PerchController(window, state, bus)
    perch.start()

    mood.start()
    chatter.start()
    random_events.start()
    system_status.start()
    voice.start()
    QTimer.singleShot(2000, lambda: window.say("greeting", force=True))
    if "--smoke" in sys.argv:
        QTimer.singleShot(6000, window.quit_app)

    def shutdown() -> None:
        window.save_state()
        mood.stop()
        glitch.set_active(False)
        tracker.stop()
        idle.stop()
        perch.stop()
        chatter.stop()
        random_events.stop()
        system_status.stop()
        reminders.cancel_all()
        voice.shutdown()
        # Фоновое копирование не рвём посреди файла: контроллер сам отменяет
        # работу и убирает временную папку.
        colony.shutdown()
        if tray is not None:
            tray.hide()

    app.aboutToQuit.connect(shutdown)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
