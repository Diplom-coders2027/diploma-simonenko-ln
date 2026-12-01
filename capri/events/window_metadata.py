"""Сбор метаданных активного окна и системного простоя (Windows + fallback)."""
from __future__ import annotations

import datetime
import os
import platform
import subprocess
from typing import Optional

# Окна оболочки Windows: рабочий стол, панель задач, виджеты.
SHELL_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
}


def _dwm_frame_rect(hwnd: int):
    """Видимая рамка окна без невидимой тени DWM."""
    if platform.system() != "Windows":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        rect = RECT()
        result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            9,  # DWMWA_EXTENDED_FRAME_BOUNDS
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if result == 0:
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    return None


def get_active_window_rect() -> Optional[dict]:
    """Геометрия активного окна в физических пикселях.

    Возвращает None для рабочего стола, панели задач, свёрнутых окон и
    собственных окон Капри. Контроллер перча сам переводит пиксели в
    логические координаты Qt.
    """
    if platform.system() != "Windows":
        return None
    try:
        import win32con
        import win32gui
        import win32process

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return None

        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if int(pid) == os.getpid():
            # Это окно Капри: контроллер перча должен знать, что активной
            # Капри стала сама, а не потерять последнюю кромку.
            return {"own": True}

        title = win32gui.GetWindowText(hwnd) or ""
        cls = win32gui.GetClassName(hwnd) or ""
        if cls in SHELL_CLASSES or not title.strip():
            return None

        frame = _dwm_frame_rect(hwnd) or win32gui.GetWindowRect(hwnd)
        left, top, right, bottom = (int(v) for v in frame)
        width, height = right - left, bottom - top
        if width < 220 or height < 140:
            return None

        maximized = bool(win32gui.IsZoomed(hwnd))
        fullscreen = False
        try:
            style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
            has_caption = bool(style & win32con.WS_CAPTION)
            if not has_caption:
                import win32api

                monitor = win32api.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
                monitor_rect = win32api.GetMonitorInfo(monitor)["Monitor"]
                m_left, m_top, m_right, m_bottom = monitor_rect
                fullscreen = (
                    abs(left - m_left) < 4
                    and abs(top - m_top) < 4
                    and abs(right - m_right) < 4
                    and abs(bottom - m_bottom) < 4
                )
        except Exception:
            pass

        return {
            "hwnd": int(hwnd),
            "pid": int(pid),
            "title": title,
            "class": cls,
            "left": left,
            "top": top,
            "right": right,
            "bottom": bottom,
            "width": width,
            "height": height,
            "maximized": maximized,
            "fullscreen": fullscreen,
        }
    except Exception:
        return None


def get_taskbar_rects() -> list[dict]:
    """Прямоугольники панелей задач в физических пикселях.

    Основная панель — ``Shell_TrayWnd``, панели на других мониторах —
    ``Shell_SecondaryTrayWnd``. На не-Windows возвращается пустой список.
    """
    if platform.system() != "Windows":
        return []
    try:
        import win32gui

        handles: list[int] = []
        primary = win32gui.FindWindow("Shell_TrayWnd", None)
        if primary:
            handles.append(primary)

        def collect(hwnd, _extra):
            try:
                if win32gui.GetClassName(hwnd) == "Shell_SecondaryTrayWnd":
                    handles.append(hwnd)
            except Exception:
                pass
            return True

        win32gui.EnumWindows(collect, None)

        rects: list[dict] = []
        for hwnd in handles:
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    continue
                left, top, right, bottom = (int(v) for v in win32gui.GetWindowRect(hwnd))
                width, height = right - left, bottom - top
                if width <= 0 or height <= 0:
                    continue
                rects.append(
                    {
                        "hwnd": int(hwnd),
                        "left": left,
                        "top": top,
                        "right": right,
                        "bottom": bottom,
                        "width": width,
                        "height": height,
                    }
                )
            except Exception:
                continue
        return rects
    except Exception:
        return []


def is_fullscreen_foreground() -> bool:
    """Активное окно занимает весь монитор и не имеет заголовка.

    Так обычно выглядят игры и полноэкранное видео. В этом режиме
    случайные реплики лучше не показывать, чтобы не мешать.
    """
    if platform.system() != "Windows":
        return False
    try:
        import win32api
        import win32con
        import win32gui
        import win32process

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return False
        if win32gui.GetClassName(hwnd) in SHELL_CLASSES:
            return False
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if int(pid) == os.getpid():
            return False
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
        if style & win32con.WS_CAPTION:
            return False
        left, top, right, bottom = (int(v) for v in win32gui.GetWindowRect(hwnd))
        monitor = win32api.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        m_left, m_top, m_right, m_bottom = win32api.GetMonitorInfo(monitor)["Monitor"]
        return (
            abs(left - m_left) < 4
            and abs(top - m_top) < 4
            and abs(right - m_right) < 4
            and abs(bottom - m_bottom) < 4
        )
    except Exception:
        return False


def get_system_idle_seconds() -> Optional[float]:
    """Сколько секунд прошло с последнего ввода (мышь/клавиатура).

    None на не-Windows: IdleTracker использует собственный fallback.
    """
    if platform.system() != "Windows":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None

        get_tick_count = ctypes.windll.kernel32.GetTickCount64
        get_tick_count.restype = ctypes.c_ulonglong
        now = int(get_tick_count()) & 0xFFFFFFFF
        delta = (now - int(info.dwTime)) & 0xFFFFFFFF
        return delta / 1000.0
    except Exception:
        return None


def get_active_window_metadata() -> dict:
    """Заголовок, PID, процесс, exe, CPU/RAM активного окна."""
    meta: dict = {}
    system = platform.system()
    try:
        if system == "Windows":
            import psutil
            import win32con
            import win32gui
            import win32process

            hwnd = win32gui.GetForegroundWindow()
            # Пропускаем окна самого Капри и невидимые окна.
            def is_capri(handle) -> bool:
                try:
                    return "capri" in win32gui.GetWindowText(handle).lower()
                except Exception:
                    return False

            while hwnd and is_capri(hwnd):
                hwnd = win32gui.GetWindow(hwnd, win32con.GW_HWNDPREV)
            while hwnd and not win32gui.IsWindowVisible(hwnd):
                hwnd = win32gui.GetWindow(hwnd, win32con.GW_HWNDPREV)

            title = win32gui.GetWindowText(hwnd) if hwnd else ""
            _, pid = win32process.GetWindowThreadProcessId(hwnd) if hwnd else (0, 0)
            try:
                proc = psutil.Process(pid)
                name = proc.name()
                exe = proc.exe()
                # Не блокируем GUI: 0.0 при первом замере — нормально.
                cpu = proc.cpu_percent(interval=None)
                mem = proc.memory_info().rss // 1024 // 1024
            except Exception:
                name, exe, cpu, mem = "?", "?", 0, 0
            meta["Заголовок"] = title or "(без названия)"
            meta["PID"] = pid
            meta["Процесс"] = name
            meta["Exe"] = exe
            meta["CPU%"] = cpu
            meta["RAM (MB)"] = mem
            try:
                meta["Класс"] = win32gui.GetClassName(hwnd) if hwnd else ""
            except Exception:
                meta["Класс"] = ""
            rect = _dwm_frame_rect(hwnd) if hwnd else None
            if rect:
                meta["Позиция"] = f"{rect[0]},{rect[1]}–{rect[2]},{rect[3]}"
        elif system == "Linux":
            try:
                wid = subprocess.check_output(["xdotool", "getactivewindow"], text=True).strip()
                title = subprocess.check_output(["xdotool", "getwindowname", wid], text=True).strip()
            except Exception:
                wid, title = "", "(xdotool не установлен)"
            pid = ""
            try:
                out = subprocess.check_output(["xprop", "-id", wid, "_NET_WM_PID"], text=True)
                pid = out.split()[-1]
            except Exception:
                pid = ""
            meta["Заголовок"] = title
            meta["Window ID"] = wid
            if pid:
                meta["PID"] = pid
                try:
                    import psutil

                    proc = psutil.Process(int(pid))
                    meta["Процесс"] = proc.name()
                    meta["Exe"] = proc.exe()
                    meta["RAM (MB)"] = proc.memory_info().rss // 1024 // 1024
                except Exception:
                    pass
        elif system == "Darwin":
            meta["Система"] = "macOS (не реализовано)"
        else:
            meta["Система"] = system
    except Exception as exc:  # noqa: BLE001
        meta["Ошибка"] = str(exc)
    meta["Время"] = datetime.datetime.now().strftime("%H:%M:%S")
    return meta


def get_process_list(limit: int = 20) -> list:
    """Список запущенных процессов (имя, pid, ram)."""
    try:
        import psutil

        procs = []
        for proc in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                info = proc.info
                memory = info.get("memory_info")
                ram = memory.rss // 1024 // 1024 if memory else 0
                procs.append({"pid": info["pid"], "name": info["name"], "ram_mb": ram})
            except Exception:
                continue
        procs.sort(key=lambda item: item["ram_mb"], reverse=True)
        return procs[:limit]
    except Exception:
        return []


def get_system_info() -> dict:
    """Базовая информация о системе."""
    info: dict = {}
    try:
        import psutil

        info["CPU%"] = psutil.cpu_percent(interval=0.2)
        vm = psutil.virtual_memory()
        info["RAM всего (MB)"] = vm.total // 1024 // 1024
        info["RAM свободно (MB)"] = vm.available // 1024 // 1024
        info["RAM использовано (%)"] = vm.percent
        info["Диски"] = []
        for part in psutil.disk_partitions():
            try:
                usage = psutil.disk_usage(part.mountpoint)
                info["Диски"].append(
                    f"{part.device}: {usage.percent}% ({usage.free // 1024 // 1024} MB свободно)"
                )
            except Exception:
                pass
    except Exception as exc:  # noqa: BLE001
        info["Ошибка"] = str(exc)
    return info
