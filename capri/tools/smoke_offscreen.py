"""Offscreen smoke-тест: окно, клипы, перч, реплики и голосовые методы.

Запуск из папки capri:

    python tools/smoke_offscreen.py

Тест не открывает реальное окно, не трогает микрофон и не пишет state.json
в проект: состояние сохраняется во временную папку.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt6.QtCore import QEvent, QPointF, QRect, Qt
from PyQt6.QtGui import QImage, QMouseEvent
from PyQt6.QtWidgets import QApplication

from colony.controller import ColonyController
from core import fonts, paths
from core.event_bus import EventBus
from core.state import MAX_SIZE, MIN_SIZE, CapriState
from dialogue.chatter import RandomChatter
from dialogue.random_events import EVENTS, RandomEventScheduler
from events.mood_controller import MoodController, mood_level
from events.reminders import REMINDER_CHOICES, ReminderManager
from events.system_status import SystemStatusWatcher
from overlay.animator import CLIP_TABLE, Animator
from overlay.glitch_overlay import GlitchOverlay
from overlay.settings import SettingsDialog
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

    # Контекстное меню (overlay/context_menu.py) синхронизируется с окном
    # и его пункты действительно подключены к действиям.
    window.menu.sync()
    assert window.menu.act_down.isEnabled() == window.perched
    assert window.menu.act_perch.isChecked() == bool(state.perch_enabled)
    assert ("Разбудить" in window.menu.act_sleep.text()) == window.sleeping
    window.menu.act_sleep.trigger()
    assert window.sleeping, "пункт «Спать» не усыпил"
    window.menu.act_sleep.trigger()
    assert not window.sleeping, "пункт «Разбудить» не разбудил"
    requested = []
    window.reminder_requested.connect(requested.append)
    menu_reminders = ReminderManager(state)
    window.reminder_requested.connect(menu_reminders.add_minutes)
    window.reminder_cancel_requested.connect(menu_reminders.cancel_all)
    remind_actions = next(
        action.menu().actions()
        for action in window.menu.actions()
        if action.menu() is not None and "Напомнить" in action.text()
    )
    remind_actions[0].trigger()
    assert requested == [REMINDER_CHOICES[0][0]], requested
    assert menu_reminders.pending == 1, "пункт «Напомнить» не поставил напоминание"
    remind_actions[-1].trigger()
    assert menu_reminders.pending == 0, "пункт «Отменить все напоминания» не отменил"

    before = window.animator.hip_offset().x()
    window.animator.set_facing_left(not window.animator.facing_left)
    app.processEvents()
    after = window.animator.hip_offset().x()
    assert abs(after - before) > 10

    # Разворот меняет и сам рисунок: влево Капри показывается зеркально
    # (лист _flipped — та же поза, он зеркалится вместе с телом), а не одним и тем же артом.
    def art_centre_x() -> float:
        image = window.animator.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        ptr = image.constBits()
        ptr.setsize(image.sizeInBytes())
        raw = bytes(ptr)
        total = weighted = 0
        for x in range(image.width()):
            column = sum(raw[(y * image.width() + x) * 4 + 3] for y in range(image.height()))
            total += column
            weighted += column * x
        return weighted / max(1, total)

    window.play("perch")
    window.animator.set_facing_left(False)
    right_centre = art_centre_x()
    assert not window.animator._left_art
    window.animator.set_facing_left(True)
    left_centre = art_centre_x()
    assert window.animator._left_art, "лист perch_flipped не выбран для взгляда влево"
    # Зеркало идёт вокруг центра кадра (FrameX), а не вокруг середины окна.
    middle = Animator.centre_for(window.animator.base_size).x()
    # Грива — слева у правостороннего арта и справа у зеркального.
    assert right_centre < middle < left_centre, (right_centre, middle, left_centre)
    assert abs((left_centre - middle) - (middle - right_centre)) < 2.0, "зеркало неровное"
    window.animator.set_facing_left(False)

    # Ходьба по кромке (overlay/walker.py). Другая кромка — по-прежнему мгновенно.
    window.perch_to(QRect(100, 400, 800, 600), screen)
    assert not window.walking, "посадка на новую кромку должна быть мгновенной"
    hip = window.animator.hip_offset()
    assert abs(window.x() + hip.x() - (100 + 800 * state.perch_ratio)) <= 1

    # Та же кромка, окно уехало вправо: Капри встаёт и идёт, а не телепортируется.
    seat_x = window.x()
    moved = QRect(400, 400, 800, 600)
    window.perch_to(moved, screen)
    assert window.walking and window.animator.current_name == "walk"
    assert window.x() == seat_x, "первый сдвиг не должен быть телепортом"
    assert not window.can_chatter(), "во время ходьбы случайные реплики молчат"

    # Шаги звучат по кадрам walk (ступня на кромке — кадры 0 и 6), а не по таймеру.
    sounds: list = []
    window.bus.on("sound", sounds.append)
    for _ in range(7):
        window.animator._advance()
    assert sounds.count("step") == 1, sounds

    xs = []
    for _ in range(1000):
        if not window._walk.step():
            break
        xs.append(window.x())
    assert not window.walking and window.animator.current_name == "perch"
    assert len(xs) > 20, len(xs)
    # Ровные шаги ~7 px (240 px/с за 30 мс), без рывков и откатов.
    steps = [b - a for a, b in zip([seat_x] + xs, xs)]
    assert all(6 <= step <= 9 for step in steps), steps[:5]
    hip = window.animator.hip_offset()
    assert abs(window.x() + hip.x() - (moved.left() + moved.width() * state.perch_ratio)) <= 1
    # Пришла и села: дальше кадры идут без шагов.
    sounds.clear()
    for _ in range(12):
        window.animator._advance()
    assert "step" not in sounds, sounds

    # Сон посреди ходьбы: дотягивает до места и не остаётся в зацикленном walk.
    window.perch_to(rect, screen)
    assert window.walking
    window.go_to_sleep()
    app.processEvents()
    assert not window.walking and window.animator.current_name == "perch_sleep"
    hip = window.animator.hip_offset()
    assert abs(window.x() + hip.x() - (rect.left() + rect.width() * state.perch_ratio)) <= 1
    window.wake_up()
    app.processEvents()

    def bubble_gone() -> None:
        window.bubble._hide_after_fade()

    # Разговор на окне: пока показан пузырь, идёт perch_talk; погас — снова perch.
    window.play("perch")
    window.say("pet", force=True)
    assert window.animator.current_name == "perch_talk", window.animator.current_name
    # Короткий клип перебил реплику (моргание) — разговор продолжается.
    window.play("perch_blink")
    for _ in range(8):
        window.animator._advance()  # моргание до конца
    assert window.animator.current_name == "perch_talk", "разговор не продолжился"
    bubble_gone()
    assert window.animator.current_name == "perch", window.animator.current_name
    # Пузырь скрыли без реплики — разговорная поза не застревает.
    window.say("pet", force=True)
    window.bubble.hide()
    window.play("perch_blink")
    for _ in range(8):
        window.animator._advance()
    assert window.animator.current_name == "perch", "разговорная поза осталась без пузыря"

    # Лёжа (laydown*): на кромке Капри ложится, окно становится шире, точка опоры
    # остаётся на кромке. Отдельной анимации «лечь» нет — переход закрывает глитч.
    window._face(False)
    narrow = window.width()
    assert window.lie_down(say_it=False)
    assert window.lying and window.animator.current_name == "laydown_glitch"
    assert window.width() == Animator.window_size_for(240, lying=True)[0] > narrow
    hip = window.animator.hip_offset()
    assert abs(window.y() + hip.y() - rect.top()) <= 1
    assert abs(window.x() + hip.x() - (rect.left() + rect.width() * state.perch_ratio)) <= 1
    # Глитч-переход разговор не перебивает, покой — перебивает (laydown_talk).
    window.say("pet", force=True)
    assert window.animator.current_name == "laydown_glitch"
    bubble_gone()
    window.play("laydown")
    window.say("pet", force=True)
    assert window.animator.current_name == "laydown_talk", window.animator.current_name
    bubble_gone()
    assert window.animator.current_name == "laydown", window.animator.current_name

    # Та же кромка — лежит на месте; другое окно — мгновенно, не вставая.
    spot = window.pos()
    window.perch_to(rect, screen)
    assert window.pos() == spot and not window.walking
    other = QRect(600, 400, 700, 600)
    window.perch_to(other, screen)
    assert window.lying and window.pos() != spot and not window.walking
    window.perch_to(rect, screen)

    # Спит лёжа; проснувшись — садится, окно снова узкое, бедро на кромке.
    window.go_to_sleep()
    assert window.animator.current_name == "laydown_sleep" and window.lying
    window.wake_up()
    assert not window.lying and not window.sleeping and window.width() == narrow
    hip = window.animator.hip_offset()
    assert abs(window.y() + hip.y() - rect.top()) <= 1

    # Клип другой позы (танец) сначала поднимает Капри.
    assert window.lie_down(say_it=False)
    window.play("laydown")
    window.dance()
    assert not window.lying and window.animator.current_name == "perch_music"
    window._dance_timer.stop()
    window.play("perch")

    # Меню: «Лечь» доступно только на окне и бодрствуя; «Встать» — пока лежит.
    window.menu.sync()
    assert "Лечь" in window.menu.act_lie.text() and window.menu.act_lie.isEnabled()
    window.menu.act_lie.trigger()
    assert window.lying and window.animator.current_name == "laydown_glitch"
    assert "Встать" in window.menu.act_lie.text() and window.menu.act_lie.isEnabled()
    # Реплика «ложусь» звучит во время глитча, а после него продолжается laydown_talk.
    for _ in range(10):
        window.animator._advance()  # глитч до конца
    assert window.animator.current_name == "laydown_talk", window.animator.current_name
    bubble_gone()
    assert window.animator.current_name == "laydown", window.animator.current_name
    window.menu.act_lie.trigger()
    assert not window.lying
    assert window.engine.pick("lie_down", state), "нет фраз для lie_down"
    # Служебная плашка — не речь: разговорной позы она не включает.
    window.play("perch")
    window.show_notice("тест", 300)
    assert window.animator.current_name == "perch", "плашка включила разговорную позу"
    window.play("perch_blink")
    for _ in range(8):
        window.animator._advance()  # моргание до конца
    assert window.animator.current_name == "perch", "после плашки разговорная поза не нужна"
    window.bubble.hide()
    window.set_perch_enabled(False)
    window.menu.sync()
    assert not window.menu.act_lie.isEnabled(), "лечь без окна нельзя"
    assert not window.lie_down()
    window.set_perch_enabled(True)
    window.perch_to(rect, screen)
    window.play("perch")

    # Лежащую берут мышью: окно сужается, Капри висит dangle, курсор держит то же место.
    assert window.lie_down(say_it=False)
    window.play("laydown")
    origin = window.frameGeometry().topLeft()

    def mouse(kind, local_x, button, buttons):
        local = QPointF(local_x, 150)
        globe = QPointF(origin.x() + local_x, origin.y() + 150)
        return QMouseEvent(kind, local, globe, button, buttons, Qt.KeyboardModifier.NoModifier)

    window.mousePressEvent(
        mouse(QEvent.Type.MouseButtonPress, 150, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    )
    window.mouseMoveEvent(
        mouse(QEvent.Type.MouseMove, 165, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    )
    assert window.dragging and not window.lying and window.width() == narrow
    assert window.animator.current_name == "dangle"
    assert 0 <= window._drag_offset.x() < window.width(), window._drag_offset
    window.mouseReleaseEvent(
        mouse(QEvent.Type.MouseButtonRelease, 165, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    )
    assert not window.dragging and not window.perched
    # Возвращаем перча: дальше smoke идёт по прежнему сценарию.
    window.state.perch_enabled = True
    window.perch_to(rect, screen)
    window.play("perch")
    window.menu.sync()

    # Поза лёжа при выключенной анимации: Капри не остаётся с лежачим артом
    # в узком окне — «Встать», перетаскивание и уход с кромки снимают позу сразу.
    window.lie_down(say_it=False)
    window.set_animation_enabled(False)
    assert window.lying, "выключенная анимация не должна дёргать лежащую Капри"
    window.toggle_lie()
    assert not window.lying and window.width() == narrow
    assert window.animator.current_name in ("perch", "idle", "perch_sleep")
    assert not window.lie_down(), "без анимации клипы не меняются — лечь нельзя"
    window.set_animation_enabled(True)
    assert window.lie_down(say_it=False)
    window.set_animation_enabled(False)
    window.set_perch_enabled(False)
    assert not window.lying and not window.perched and window.width() == narrow
    window.set_animation_enabled(True)
    assert not window.lying, "поза снялась, а не дождала клипа"
    window.state.perch_enabled = True
    window.perch_to(rect, screen)
    window.play("perch")

    for category in (
        "greeting", "idle", "pet", "vscode", "browser",
        "night", "morning", "perch", "size", "sleep", "wake",
        "joke", "comment", "observation", "thought", "tease",
        "self_irony", "stretch", "sigh", "look", "perch_taskbar",
        "battery_low", "cpu_hot",
    ):
        assert window.engine.pick(category, state), category

    # Напоминания, реакции на систему и диалог настроек.
    reminders = ReminderManager(state)
    reminder_id = reminders.add_minutes(1)
    assert reminder_id is not None and reminders.pending == 1
    reminders.cancel_all()
    assert reminders.pending == 0
    state.reminders_enabled = False
    assert reminders.add_minutes(1) is None
    state.reminders_enabled = True

    status = SystemStatusWatcher(state)
    status.set_enabled(False)
    assert not status.enabled
    status.set_enabled(True)
    assert status.enabled
    status.stop()

    settings = SettingsDialog(state)
    values = settings.values()
    assert values["perch_ratio"] == state.perch_ratio
    assert values["reminder_minutes"] == state.reminder_minutes
    assert values["voice_enabled"] == state.voice_enabled
    assert values["lie_down_enabled"] is True, "«ложиться перед сном» включено по умолчанию"
    settings.close()

    applied = []
    window.settings_applied.connect(lambda: applied.append(True))
    values["reminder_minutes"] = 15
    values["sleep_threshold"] = 240.0
    window.apply_settings(values)
    app.processEvents()
    assert applied, "settings_applied не сработал"
    assert state.reminder_minutes == 15
    assert state.sleep_threshold == 240.0
    window.show_reminder("Проверка напоминания")
    app.processEvents()

    state.save(state_path)
    loaded = CapriState.load(state_path)
    assert loaded.size == state.size
    assert loaded.voice_enabled == state.voice_enabled

    # Записи на диск: state.json перезаписывается, только когда состояние
    # изменилось. Для флешки это главное — иначе файл пишется каждые 10 секунд.
    def stamp() -> int:
        return os.stat(state_path).st_mtime_ns

    window._save_state()  # в файл попадает всё, что сценарий уже поменял
    written = stamp()
    window._save_state()
    window._flush_state()  # тик таймера без изменений
    assert stamp() == written, "state.json перезаписан без изменений"

    # Настроение затухает само: фоновый тик его не пишет, явное сохранение — да.
    state.mood = 5 if state.mood != 5 else 6
    window._flush_state()
    assert stamp() == written, "фоновый тик записал настроение"
    window._save_state()
    assert stamp() != written, "явное сохранение не записало настроение"
    assert CapriState.load(state_path).mood == state.mood
    written = stamp()

    # Взгляд меняется без явного сохранения: такую перемену фоновый тик ловит.
    window.animator.set_facing_left(not window.animator.facing_left)
    window._flush_state()
    assert stamp() != written, "фоновый тик не записал изменение"
    assert CapriState.load(state_path).facing_left == window.animator.facing_left
    window.animator.set_facing_left(False)
    window._save_state()

    # Носитель «только чтение»: Capri стартует и работает, а невозможная запись
    # заканчивается одной плашкой — не падением и не потоком ошибок в лог.
    blocker = os.path.join(temp_dir, "not-a-folder")
    with open(blocker, "w", encoding="utf-8") as f:
        f.write("файл на месте папки")
    notices: list[str] = []
    with patch.object(paths, "WORKSPACE_DIR", os.path.join(blocker, "capri_workspace")):
        readonly = CapriWindow(
            CapriState(size=200, placed=True),
            EventBus(),
            paths.ASSETS_DIR,
            state_path=os.path.join(blocker, "state.json"),
        )
    readonly.show_notice = lambda text, duration_ms=2500: notices.append(text)  # type: ignore[method-assign]
    readonly.set_size(240)
    for _ in range(3):
        readonly._save_state()
        readonly._flush_state()
    assert readonly._save_failed, "запись в недоступное место должна окончиться ошибкой"
    assert len(notices) == 1 and "защищён от записи" in notices[0], notices
    assert not os.path.exists(os.path.join(blocker, "state.json"))
    assert readonly.state.size == 240, "без записи на диск Капри всё равно меняет размер"
    readonly.hide()

    # Система настроения: MoodController и GlitchOverlay
    mood = MoodController(state)
    assert mood.value == state.mood
    old_mood = state.mood
    mood.interact(10)
    assert state.mood == min(100, old_mood + 10)
    mood.interact(-200)
    assert state.mood == 0
    assert mood.level == "bad"
    mood.interact(80)
    assert mood.level == "good"

    glitch = GlitchOverlay()
    glitch.set_active(True)
    assert glitch.active
    glitch.set_active(False)
    assert not glitch.active

    # Событие "mood" учитывается один раз: state.mood меняет только MoodController.
    # Если окно тоже подпишется на шину, поглаживание даст +16 вместо +8.
    window.bus.on("mood", MoodController(state).interact)
    before_mood = state.mood
    window.pet()
    assert state.mood == min(100, before_mood + 8), (before_mood, state.mood)

    # Фразы настроения и файловых голосовых операций
    for category in (
        "mood_good", "mood_neutral", "mood_bad",
        "file_bad_mood", "mood_up", "mood_down",
        "file_delete", "file_move",
    ):
        assert window.engine.pick(category, state), f"нет фраз для {category}"

    # Голосовые команды работы с файлами (проверяем маппинг и контроллер)
    from voice.commands import match_command

    assert match_command("удали файл") == "file_delete"
    assert match_command("перенеси файл") == "file_move"
    assert match_command("скопируй файл") == "file_copy"
    # «открой гитхаб» в грамматике быть не должно: слова «гитхаб» нет в
    # словаре модели, и фраза распознавалась как «открой хабр».
    assert match_command("открой код") == "launch_site:открой код"
    assert match_command("открой чат") == "launch_app:открой чат"
    assert match_command("открой гитхаб") is None
    assert match_command("открой дискорд") is None
    assert match_command("открой хабр") == "launch_site:открой хабр"
    assert hasattr(window, "_voice_files")
    assert callable(window.voice_file_delete)
    assert callable(window.voice_file_move)

    # Голосовой слой без включения микрофона: меню и публичные методы.
    voice = VoiceController(state, paths.VOICE_DIR, app)
    window.voice_listen_requested.connect(voice.listen)
    window.voice_enabled_requested.connect(voice.set_enabled)
    window.refresh_menu()
    assert not state.voice_enabled
    settings2 = SettingsDialog(state)
    assert not settings2.voice_enabled.isChecked()
    settings2.close()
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

    # Голоса нет в сборке (lite): включение команд объясняет причину, а хоткей не занимается.
    lite_errors: list[str] = []
    lite_state = CapriState()
    with patch("voice.controller.multimedia_available", return_value=False):
        lite_voice = VoiceController(lite_state, paths.VOICE_DIR, app)
        lite_voice.error.connect(lite_errors.append)
        lite_voice.set_enabled(True)
        assert lite_state.voice_enabled, "переключатель голоса не включился"
        assert lite_voice.hotkey.combo is None, "хоткей занят, хотя записывать нечем"
        lite_voice.listen()
        lite_voice.shutdown()
    assert len(lite_errors) == 2 and "lite" in lite_errors[0], lite_errors

    # Сохранённое «Анимация: выкл» действует сразу после старта, а не после
    # первого захода в настройки: Animator сам всегда стартует играющим.
    frozen = CapriWindow(
        CapriState(size=200, placed=True, animation_enabled=False),
        EventBus(),
        paths.ASSETS_DIR,
        state_path=None,
    )
    assert not frozen.animator.playing, "анимация идёт при animation_enabled=False"
    frozen.set_animation_enabled(True)
    assert frozen.animator.playing
    frozen.hide()

    # Колония (colony/): копирование идёт в отдельном QThread (unit-тесты
    # подменяют его синхронным исполнителем), меню и настройки знают о контроллере.
    # «Приложение» крошечное и лежит во временной папке внутри профиля.
    fake_app = os.path.join(temp_dir, "app")
    model = os.path.join(fake_app, "assets", "voice", "vosk-model-small-ru-0.22")
    os.makedirs(os.path.join(fake_app, "core"), exist_ok=True)
    os.makedirs(model, exist_ok=True)
    for rel in ("main.py", os.path.join("core", "state.py"), "state.json"):
        with open(os.path.join(fake_app, rel), "w", encoding="utf-8") as f:
            f.write("# app\n")
    with open(os.path.join(model, "final.mdl"), "w") as f:
        f.write("model\n")

    def wait_colony(controller) -> None:
        deadline = time.time() + 20
        while controller.busy and time.time() < deadline:
            app.processEvents()
            time.sleep(0.01)
        app.processEvents()
        assert not controller.busy, "фоновая операция колонии не завершилась"

    colony_registry = os.path.join(temp_dir, "colony.json")
    colony = ColonyController(fake_app, colony_registry, state, parent=app)
    window.attach_colony(colony)
    window.menu.sync()
    assert window.menu.act_spawn.isEnabled(), "оригинал должен уметь размножаться"
    assert not window.menu.act_recall.isEnabled(), "собирать нечего при пустой колонии"

    target_parent = os.path.join(temp_dir, "colony_target")
    os.makedirs(target_parent, exist_ok=True)
    assert colony.spawn(target_parent)
    wait_colony(colony)
    member = os.path.join(target_parent, "Capri")
    assert len(colony.members) == 1
    assert os.path.isfile(os.path.join(member, "main.py"))
    assert os.path.isfile(os.path.join(member, paths.MEMBER_MARKER))
    # Голосовая модель и состояние оригинала в копию не попадают.
    assert not os.path.exists(os.path.join(member, "assets", "voice", "vosk-model-small-ru-0.22"))
    assert not os.path.exists(os.path.join(member, "state.json"))
    window.menu.sync()
    assert "(1)" in window.menu.act_recall.text() and window.menu.act_recall.isEnabled()
    settings_colony = SettingsDialog(state, colony=colony)
    assert settings_colony.colony_label.text() == "1 из 5"
    assert settings_colony.btn_recall.isEnabled()
    settings_colony.close()

    # Копия стерильна: размножается только оригинал.
    copy_view = ColonyController(member, os.path.join(member, "colony.json"), state)
    assert copy_view.sterile and copy_view.check(target_parent).code == "sterile"

    # Копию убрали руками — и.Capri об этом не сообщали. Сперва проверяем сам
    # «Размножиться» без единого обращения к списку копий: колония заполнена,
    # но освободившийся слот должен достаться новой копии.
    from colony.replicator import remove_tree

    overflow = os.path.join(temp_dir, "colony_overflow")
    os.makedirs(overflow, exist_ok=True)
    # Одно место уже занято копией member, поэтому дополнительных мест на 1 меньше.
    for index in range(colony.max_members - 1):
        parent = os.path.join(temp_dir, f"colony_extra_{index}")
        os.makedirs(parent, exist_ok=True)
        if not os.path.isdir(os.path.join(parent, "Capri")):
            assert colony.spawn(parent), parent
            wait_colony(colony)
    assert len(colony.members) == colony.max_members
    assert not colony.spawn(overflow), "колония полная — новая копия не нужна"
    removed = os.path.join(temp_dir, "colony_extra_0", "Capri")
    assert remove_tree(removed)
    assert colony.spawn(overflow), "место убранной копии так и числится занятым"
    wait_colony(colony)
    assert len(colony.members) == colony.max_members
    assert not os.path.exists(removed)
    assert colony.recall_all()
    wait_colony(colony)
    assert len(colony.members) == 0 and not os.path.exists(os.path.join(overflow, "Capri"))
    with open(colony_registry, encoding="utf-8") as f:
        assert json.load(f)["members"] == []

    # Теперь то же через интерфейс: меню больше не показывает «(1)», реестр на диске пуст,
    # «Собрать» нечего, а освободившийся слот снова можно занять.
    assert colony.spawn(target_parent)
    wait_colony(colony)
    assert remove_tree(member)
    window.menu.sync()
    assert "(1)" not in window.menu.act_recall.text() and not window.menu.act_recall.isEnabled()
    assert len(colony.members) == 0
    with open(colony_registry, encoding="utf-8") as f:
        assert json.load(f)["members"] == []
    assert not colony.recall_all() and not colony.busy
    assert colony.spawn(target_parent)
    wait_colony(colony)
    assert len(colony.members) == 1 and os.path.isdir(member)

    assert colony.recall_all()
    wait_colony(colony)
    assert not os.path.exists(member) and len(colony.members) == 0
    with open(colony_registry, encoding="utf-8") as f:  # реестр на диске пуст
        assert json.load(f)["members"] == []
    colony.shutdown()

    window.hide()
    shutil.rmtree(temp_dir, ignore_errors=True)
    if failed:
        print("FAILED CLIPS:", [name for name, _ in failed])
        return 1
    print("OFFSCREEN SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
