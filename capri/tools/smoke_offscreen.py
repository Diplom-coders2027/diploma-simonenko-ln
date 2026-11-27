"""Offscreen smoke-тест: окно, клипы, перч, реплики и голосовые методы.

Запуск из папки capri:

    python tools/smoke_offscreen.py

Тест не открывает реальное окно, не трогает микрофон и не пишет state.json
в проект: состояние сохраняется во временную папку.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QApplication

from core import fonts, paths
from core.event_bus import EventBus
from core.state import MAX_SIZE, MIN_SIZE, CapriState
from dialogue.chatter import RandomChatter
from dialogue.random_events import EVENTS, RandomEventScheduler
from overlay.animator import CLIP_TABLE, Animator
from overlay.window import CapriWindow
from voice.controller import VoiceController


def main() -> int:
    app = QApplication([])
    fonts.load_fonts(paths.ASSETS_DIR)

    temp_dir = tempfile.mkdtemp(prefix="capri_smoke_")
    state_path = os.path.join(temp_dir, "state.json")
    state = CapriState(size=240, placed=True, x=200, y=200, perch_enabled=False)
    window = CapriWindow(state, EventBus(), paths.ASSETS_DIR, state_path=state_path)
    window.show()
    app.processEvents()

    expected = Animator.window_size_for(240)
    assert (window.width(), window.height()) == expected, "неверный размер окна при 240 px"

    for size in (MIN_SIZE, 200, 240, 380, MAX_SIZE):
        window.set_size(size)
        app.processEvents()
        expected_size = Animator.window_size_for(size)
        assert (window.width(), window.height()) == expected_size, f"размер {size}"
        assert not window.animator.current_mask().isEmpty(), f"пустая маска при {size}"

    failed: list[tuple[str, Exception]] = []
    for name in list(CLIP_TABLE) + ["perch_sleep"]:
        try:
            window.animator.load_clip(name)
            app.processEvents()
            clip = window.animator._current
            assert clip is not None and clip.count >= 1, f"{name}: нет кадров"
            rect = window.animator.draw_rect()
            assert rect.width() > 0 and rect.height() > 0, f"{name}: пустой rect"
            assert not window.animator.current_mask().isEmpty(), f"{name}: пустая маска"
        except Exception as exc:  # noqa: BLE001
            failed.append((name, exc))
            traceback.print_exc()

    window.set_size(240)
    window.state.perch_enabled = True
    window.animator.load_clip("idle")
    rect = QRect(100, 400, 800, 600)
    screen = QRect(0, 0, 1920, 1080)
    window.perch_to(rect, screen)
    app.processEvents()
    hip = window.animator.hip_offset()
    hip_x, hip_y = window.x() + hip.x(), window.y() + hip.y()
    expected_x = rect.left() + rect.width() * window.state.perch_ratio
    assert window.perched, "перч не включился"
    assert abs(hip_y - rect.top()) <= 1, (hip_y, rect.top())
    assert abs(hip_x - expected_x) <= 2, (hip_x, expected_x)

    rect_top = QRect(100, 20, 800, 600)
    window.perch_to(rect_top, screen)
    app.processEvents()
    body_top = window.y() + window.animator.body_rect().top()
    assert body_top >= -1.5, body_top

    # Fallback: нижняя панель задач как кромка.
    taskbar = QRect(0, 1040, 1920, 40)
    window.perch_to(taskbar, screen)
    app.processEvents()
    hip = window.animator.hip_offset()
    assert abs(window.y() + hip.y() - taskbar.top()) <= 1, "посадка на панель задач"

    window.go_to_sleep()
    app.processEvents()
    assert window.animator.current_name == "perch_sleep", window.animator.current_name
    window.wake_up()
    app.processEvents()
    assert not window.sleeping

    before = window.animator.hip_offset().x()
    window.animator.set_facing_left(not window.animator.facing_left)
    app.processEvents()
    after = window.animator.hip_offset().x()
    assert abs(after - before) > 10

    for category in (
        "greeting", "idle", "pet", "vscode", "browser",
        "night", "morning", "perch", "size", "sleep", "wake",
        "joke", "comment", "observation", "thought", "tease",
        "self_irony", "stretch", "sigh", "look", "perch_taskbar",
    ):
        assert window.engine.pick(category, state), category

    state.save(state_path)
    loaded = CapriState.load(state_path)
    assert loaded.size == state.size
    assert loaded.voice_enabled == state.voice_enabled

    # Голосовой слой без включения микрофона: меню и публичные методы.
    voice = VoiceController(state, paths.VOICE_DIR, app)
    window.voice_listen_requested.connect(voice.listen)
    window.voice_enabled_requested.connect(voice.set_enabled)
    window.refresh_menu()
    assert not window.act_voice.isChecked()
    window.show_notice("тест", 300)
    window.size_step(1)
    window.set_sound_enabled(False)
    window.set_sound_enabled(True)
    window.dance()
    window.pet()
    window.show_window_meta()
    window.center_on_screen()

    # Случайные реплики и события: планировщики запускаются и переключаются.
    chatter = RandomChatter(window, state, quiet_check=lambda: False)
    events = RandomEventScheduler(window, state, quiet_check=lambda: False)
    window.chatter_enabled_requested.connect(chatter.set_enabled)
    window.events_enabled_requested.connect(events.set_enabled)
    chatter.start()
    events.start()
    chatter.set_enabled(False)
    events.set_enabled(False)
    assert not state.chatter_enabled and not state.events_enabled
    chatter.set_enabled(True)
    events.set_enabled(True)
    window.bubble.hide()
    assert window.can_chatter()
    window.run_random_event(EVENTS[0])
    app.processEvents()
    chatter.stop()
    events.stop()
    voice.shutdown()

    window.hide()
    shutil.rmtree(temp_dir, ignore_errors=True)
    if failed:
        print("FAILED CLIPS:", [name for name, _ in failed])
        return 1
    print("OFFSCREEN SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
