"""Точка входа Capri Desktop Companion."""
import os
import sys
import getpass

# Корень проекта
ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
from PyQt6.QtGui import QIcon

from core.state import CapriState
from core.event_bus import EventBus
from overlay.window import CapriWindow
from audio.player import AudioPlayer
from events.window_tracker import WindowTracker
from events.idle_tracker import IdleTracker
from events.process_monitor import ProcessMonitor


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    assets_dir = os.path.join(ROOT, "assets")
    state_path = os.path.join(ROOT, "state.json")
    state = CapriState.load(state_path)
    if not state.user_name or state.user_name == "Лев":
        state.user_name = getpass.getuser()
    if state.x == 100 and state.y == 100:
        screen = app.primaryScreen().geometry()
        state.x = screen.width() // 2 - 120
        state.y = screen.height() // 2 - 120

    bus = EventBus()
    audio = AudioPlayer(assets_dir)
    bus.on("sound", lambda name: audio.play(name))

    window = CapriWindow(state, bus, assets_dir)

    # Трей-иконка
    tray = QSystemTrayIcon()
    icon_path = os.path.join(assets_dir, "capri.png")
    if os.path.exists(icon_path):
        tray.setIcon(QIcon(icon_path))
    tray.setToolTip("Капри")
    tray_menu = QMenu()
    act_show = tray_menu.addAction("Показать")
    act_show.triggered.connect(window.show)
    act_quit = tray_menu.addAction("Выход")
    act_quit.triggered.connect(app.quit)
    tray.setContextMenu(tray_menu)
    tray.show()

    # Трекеры
    def on_window_change(meta):
        title = (meta.get("Заголовок") or "").lower()
        proc = (meta.get("Процесс") or "").lower()
        if any(w in title or w in proc for w in ("steam",)):
            bus.emit("animation", "idle")
            bus.emit("say", "steam")
        elif any(w in title or w in proc for w in ("code", "visual studio", "pycharm", "idea", "terminal", "cmd", "powershell")):
            bus.emit("animation", "perch")
            bus.emit("say", "vscode")
        elif any(w in title or w in proc for w in ("telegram",)):
            bus.emit("animation", "idle")
            bus.emit("say", "telegram")
        elif any(w in title or w in proc for w in ("discord",)):
            bus.emit("animation", "idle")
            bus.emit("say", "discord")
        elif any(w in title for w in ("chrome", "firefox", "edge", "browser", "opera")):
            bus.emit("animation", "idle")
            bus.emit("say", "browser")

    # Трекеры работают в GUI-потоке через QTimer, поэтому колбэки
    # могут безопасно трогать виджеты без всяких «мостов».
    wt = WindowTracker(on_window_change, interval=3.0)
    wt.start()

    def on_idle(idle_sec):
        window.animator.load_clip("sleep")
        bus.emit("say", "sleep")

    def on_active(idle_sec):
        if window.animator.current_name in ("sleep", "laydown", "laydown_blink", "perch_sleep"):
            window.animator.load_clip("idle")

    it = IdleTracker(None, threshold=180.0, poll=10.0)
    it.idled.connect(on_idle)
    it.active.connect(on_active)
    it.start()
    # уведомляем о активности при кликах по питомцу
    window.petted.connect(it.notify_activity)

    # Мониторинг процессов (опционально, лёгкий)
    def on_procs(procs):
        pass
    pm = ProcessMonitor(on_procs, interval=30.0)
    pm.start()

    # Аккуратная остановка трекеров и сохранение состояния при выходе
    def _shutdown():
        wt.stop()
        it.stop()
        pm.stop()
        state.save(state_path)

    app.aboutToQuit.connect(_shutdown)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
