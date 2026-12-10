"""Самопроверка собранного Capri: ``Capri.exe --selfcheck [отчёт.json]``.

Сборка без консоли, поэтому результат — код выхода (0 — всё в порядке) и,
если задан путь, отчёт JSON. Проверяется то, что могла сломать чистка сборки
или копирование на флешку: ассеты, шрифты, звуки, спрайты, sha256 без OpenSSL,
Win32-вызовы, окно целиком; в полной сборке — ещё голос.

Из исходников запускается так же: ``python main.py --selfcheck``.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Callable

# hashlib.sha256(b"capri"): должно считаться и без OpenSSL — встроенным _sha2.
SHA256_OF_CAPRI = "56616ae0a91285159d0198d176ab3dae37996b5f1f4cb81d7d45f2aa99bdf565"
SOUNDS = ("say", "click", "pet", "glitch", "sleep", "wake", "step")


def check_hash() -> str:
    import hashlib  # noqa: PLC0415

    digest = hashlib.sha256(b"capri").hexdigest()
    if digest != SHA256_OF_CAPRI:
        raise RuntimeError(f"sha256 считается неправильно: {digest}")
    return "sha256 работает без OpenSSL"


def check_clips(assets_dir: str) -> str:
    from overlay.animator import CLIP_TABLE, HELD_FRAMES, Clip

    names = sorted(CLIP_TABLE) + ["perch_sleep"]
    flipped = 0
    for name in names:
        clip = Clip(name, assets_dir)
        expected = HELD_FRAMES[name][0] if name in HELD_FRAMES else name
        if clip.asset_name != expected:
            raise RuntimeError(f"у клипа {name} нет листа {expected}.png")
        sides = [False] + ([True] if clip.has_left() else [])
        flipped += int(clip.has_left())
        for left in sides:
            if not any(clip.frame(index, left).getbbox() for index in range(clip.count)):
                raise RuntimeError(f"{name}{'_flipped' if left else ''}: все кадры пусты")
    return f"{len(names)} клипов, у {flipped} есть лист _flipped"


def check_fonts(assets_dir: str) -> str:
    from core import fonts

    families = fonts.load_fonts(assets_dir)
    if "Barlow" not in families["ui"]:
        raise RuntimeError(f"шрифт Barlow не зарегистрировался: {families['ui']}")
    return f"пузырь: {families['ui']}, настройки: {families['mono']}"


def check_sounds(assets_dir: str) -> str:
    from audio.player import AudioPlayer

    player = AudioPlayer(assets_dir)
    missing = [name for name in SOUNDS if not player.wav(name)]
    if missing:
        raise RuntimeError(f"нет звуков: {', '.join(missing)}")
    player.play("say")  # короткий «динь»: проверяет воспроизведение из памяти
    return f"{len(SOUNDS)} звуков читаются и играют"


def check_phrases(assets_dir: str) -> str:
    from dialogue.engine import DialogueEngine

    engine = DialogueEngine(assets_dir)
    categories = engine.categories()
    if not categories or not engine.pick("greeting"):
        raise RuntimeError("phrases.json не читается")
    return f"{len(categories)} категорий реплик"


def check_win32() -> str:
    from events.window_metadata import get_active_window_metadata, get_system_idle_seconds

    meta = get_active_window_metadata()
    if "Время" not in meta:
        raise RuntimeError(f"метаданные активного окна не получены: {meta}")
    idle = get_system_idle_seconds()
    idle_text = "неизвестен" if idle is None else f"{idle:.0f} с"
    return f"активное окно: {meta.get('Процесс') or '?'}, системный простой {idle_text}"


def check_window(app, assets_dir: str) -> str:
    from core.event_bus import EventBus
    from core.state import CapriState
    from overlay.window import CapriWindow

    state = CapriState(placed=True, perch_enabled=False)
    window = CapriWindow(state, EventBus(), assets_dir, state_path=None)
    window.show()
    app.processEvents()
    try:
        if window.animator.current_mask().isEmpty():
            raise RuntimeError("маска окна пустая — спрайт не нарисовался")
        window.set_size(320)
        app.processEvents()
        frame = window.animator.size()
        if (window.width(), window.height()) != (frame.width(), frame.height()):
            raise RuntimeError("размер окна не следует за размером Капри")
    finally:
        window.hide()
    return "окно, маска и смена размера работают"


def check_tray(app, assets_dir: str, build_tray) -> str:
    """Трей и контроллеры (голос, колония) собираются без ошибок."""
    from colony.controller import ColonyController
    from core import paths
    from core.event_bus import EventBus
    from core.state import CapriState
    from overlay.window import CapriWindow
    from voice.controller import VoiceController

    state = CapriState(placed=True, perch_enabled=False)
    window = CapriWindow(state, EventBus(), assets_dir, state_path=None)
    voice = VoiceController(state, paths.VOICE_DIR, app)
    colony = ColonyController(paths.APP_DIR, paths.COLONY_PATH, state, parent=app)
    window.attach_colony(colony)
    tray = build_tray(app, window, voice, colony)
    menu_text = ""
    if tray is not None:
        tray.show()
        app.processEvents()
        menu_text = ", иконка в трее показана" if tray.isVisible() else ", иконка в трее не показана"
        tray.hide()
    window.hide()
    voice.shutdown()
    colony.shutdown()
    return f"трей и меню построены{menu_text}"


def check_voice(app) -> tuple[str, bool]:
    """Голос: в собранном exe он либо есть целиком, либо его нет целиком."""
    from core import paths
    from voice.model import find_model, vosk_available
    from voice.recorder import multimedia_available

    multimedia = multimedia_available()
    vosk = vosk_available()
    model = find_model(paths.VOICE_DIR)
    yes_no = {True: "есть", False: "нет"}
    parts = [
        f"Qt Multimedia: {yes_no[multimedia]}",
        f"vosk: {yes_no[vosk]}",
        f"модель: {yes_no[bool(model)]}",
    ]
    complete = multimedia and vosk and bool(model)
    if paths.FROZEN and len({multimedia, vosk, bool(model)}) > 1:
        raise RuntimeError("сборка неполная: голос есть только наполовину. Пересоберите build.bat")
    if not complete:
        note = (
            "lite-сборка: голосовых команд нет, так и задумано"
            if paths.FROZEN
            else "из исходников голос необязателен"
        )
        if not multimedia:
            note += "; " + _lite_voice_notice(app)
        return "; ".join(parts + [note]), paths.FROZEN

    # Полная сборка: модель должна не только лежать, но и загружаться.
    try:
        from vosk import KaldiRecognizer, Model  # noqa: PLC0415

        recognizer = KaldiRecognizer(Model(model), 16000)
        recognizer.AcceptWaveform(b"\x00" * 16000)  # полсекунды тишины
        parts.append("модель загрузилась")
        parts.append(_probe_recording())
    except Exception as exc:  # noqa: BLE001 - из исходников это не провал сборки
        parts.append(f"голос не заработал: {type(exc).__name__}: {exc}")
        if paths.FROZEN:
            raise
    return "; ".join(parts), True


def _lite_voice_notice(app) -> str:
    """Без Qt Multimedia включение голоса объясняет причину и не занимает хоткей."""
    from core import paths
    from core.state import CapriState
    from voice.controller import VoiceController
    from voice.model import NO_MULTIMEDIA

    state = CapriState(voice_enabled=True)
    voice = VoiceController(state, paths.VOICE_DIR, app)
    errors: list[str] = []
    voice.error.connect(errors.append)
    try:
        voice.start()
        if errors != [NO_MULTIMEDIA] or voice.hotkey.combo is not None:
            raise RuntimeError(f"сборка без голоса объясняет это неправильно: {errors}")
    finally:
        voice.shutdown()
    return "включение голоса объясняется, хоткей не занимается"


def _probe_recording() -> str:
    """Полсекунды записи с микрофона: проверяет бэкенд записи на этой машине."""
    from PyQt6.QtCore import QEventLoop, QTimer
    from voice.recorder import PushToTalkRecorder

    recorder = PushToTalkRecorder()
    result: dict = {}
    loop = QEventLoop()

    def on_finish(pcm: bytes) -> None:
        result["pcm"] = len(pcm)
        loop.quit()

    def on_fail(text: str) -> None:
        result["error"] = text
        loop.quit()

    recorder.finished.connect(on_finish)
    recorder.failed.connect(on_fail)
    if not recorder.start():  # отказ приходит сразу, через сигнал failed
        error = result.get("error", "")
        if "Микрофон не найден" in error:
            return "микрофона нет — запись не проверялась"
        raise RuntimeError(f"запись с микрофона не удалась: {error or 'неизвестная ошибка'}")
    QTimer.singleShot(6000, loop.quit)  # предохранитель: запись сама длится ≤ 6 с
    QTimer.singleShot(500, recorder.stop)
    loop.exec()
    if "pcm" not in result:
        raise RuntimeError(f"запись с микрофона не удалась: {result.get('error')}")
    if result["pcm"] < 9600:  # минимум треть секунды (таймер стопа бьёт на ~0,49 с)
        raise RuntimeError(f"микрофон записал слишком мало: {result['pcm']} байт")
    return f"микрофон пишет ({result['pcm']} байт PCM за 0,5 с)"


def check_writable() -> tuple[str, bool]:
    """Можно ли писать рядом с exe. «Только чтение» — не ошибка: Capri об этом предупредит."""
    from core import paths

    probe = os.path.join(paths.APP_DIR, ".capri_write_test")
    try:
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
    except OSError as exc:
        return f"носитель только для чтения: настройки не сохранятся ({exc.strerror or exc})", False
    return f"state.json пишется рядом с программой: {paths.APP_DIR}", True


def report_path(argv: list[str]) -> str | None:
    if "--selfcheck" not in argv:
        return None
    index = argv.index("--selfcheck") + 1
    if index < len(argv) and not argv[index].startswith("--"):
        return argv[index]
    return None


def run_selfcheck(argv: list[str] | None = None, build_tray=None) -> int:
    """Код выхода 0 — все обязательные проверки пройдены; 1 — что-то сломалось.

    ``build_tray`` передаёт main.py: в собранном exe модуль main нельзя импортировать.
    """
    from core import paths

    argv = list(sys.argv if argv is None else argv)
    out_path = report_path(argv)
    checks_log: list[str] = []
    # Сборка без консоли: stdout отсутствует, полный отчёт пишется в файл.

    def say(text: str) -> None:
        checks_log.append(text)
        print(text)

    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(argv[:1])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Capri")

    critical: list[tuple[str, Callable]] = [
        ("sha256", check_hash),
        ("клипы", lambda: check_clips(paths.ASSETS_DIR)),
        ("шрифты", lambda: check_fonts(paths.ASSETS_DIR)),
        ("звуки", lambda: check_sounds(paths.ASSETS_DIR)),
        ("реплики", lambda: check_phrases(paths.ASSETS_DIR)),
        ("Win32", check_win32),
        ("окно", lambda: check_window(app, paths.ASSETS_DIR)),
    ]
    if build_tray is not None:
        critical.append(("трей", lambda: check_tray(app, paths.ASSETS_DIR, build_tray)))

    checks = []
    failed = False
    for name, check in critical:
        try:
            detail = check()
            status = "ok"
        except Exception as exc:  # noqa: BLE001 - любая непойманная ошибка и есть провал
            detail = f"{type(exc).__name__}: {exc}"
            status = "fail"
            failed = True
        checks.append({"name": name, "status": status, "detail": detail})
        say(f"[{status.upper():4}] {name}: {detail}")

    for name, check in (("голос", lambda: check_voice(app)), ("носитель", check_writable)):
        try:
            detail, ok = check()
        except Exception as exc:  # noqa: BLE001
            detail, ok = f"{type(exc).__name__}: {exc}", False
            failed = True
        status = "ok" if ok else "info"
        checks.append({"name": name, "status": status, "detail": detail})
        say(f"[{status.upper():4}] {name}: {detail}")

    report = {
        "ok": not failed,
        "frozen": paths.FROZEN,
        "python": sys.version.split()[0],
        "app_dir": paths.APP_DIR,
        "checks": checks,
        "log": checks_log,
    }
    say("SELFCHECK OK" if not failed else "SELFCHECK FAILED")
    if out_path:
        try:
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            print(f"не удалось записать отчёт {out_path}: {exc}")
    return 1 if failed else 0


__all__ = ["run_selfcheck"]
