"""Воспроизведение коротких WAV-звуков (системный PlaySoundW, без Qt Multimedia).

Qt Multimedia для звуков не нужен: он тянет за собой плагины записи и FFmpeg и
грузил бы их с диска при каждом старте. Qt Multimedia остаётся только записи
голоса (voice/recorder.py) и импортируется лениво.

WAV читаются с диска один раз, при первом обращении (их всего ~70 КБ), и
дальше играют из памяти: ради звука Capri не ходит на диск — на флешке это
важно. Модуль ``winsound`` для этого не годится: он не играет из памяти
асинхронно (``SND_MEMORY | SND_ASYNC`` даёт RuntimeError), поэтому вызывается
тот же системный ``winmm!PlaySoundW`` напрямую.
"""
import ctypes
import os

SND_ASYNC = 0x0001
SND_NODEFAULT = 0x0002  # нет звука — молчим, а не системный «динь»
SND_MEMORY = 0x0004
SND_PURGE = 0x0040

# Не Windows: звуков нет, остальное работает.
try:
    _winmm = ctypes.WinDLL("winmm")
except (AttributeError, OSError):
    _winmm = None
else:
    _winmm.PlaySoundW.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint)
    _winmm.PlaySoundW.restype = ctypes.c_int

# Из памяти, не дожидаясь конца.
_MEMORY_FLAGS = SND_MEMORY | SND_ASYNC | SND_NODEFAULT


def _play(sound, flags: int) -> bool:
    """winmm!PlaySoundW. False — звук не запущен (нет winmm или система отказала)."""
    if _winmm is None:
        return False
    return bool(_winmm.PlaySoundW(sound, None, flags))


class AudioPlayer:
    def __init__(self, assets_dir: str):
        self.assets_dir = assets_dir
        self.sounds_dir = os.path.join(assets_dir, "sounds")
        self._sounds: dict[str, bytes] = {}  # имя без расширения -> содержимое WAV
        self._loaded = False
        self.enabled = True

    def play(self, name: str) -> None:
        if not self.enabled:
            return
        data = self.wav(name)
        if not data:
            return
        try:
            # Буфер живёт в self._sounds всё время воспроизведения — этого требует SND_MEMORY.
            if not _play(ctypes.c_char_p(data), _MEMORY_FLAGS):
                print(f"[Audio] звук {name} не запустился")
        except Exception as e:  # noqa: BLE001 - звук не должен ронять питомца
            print(f"[Audio] ошибка воспроизведения {name}: {e}")

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        if not enabled:
            self.stop()

    def stop(self) -> None:
        """Оборвать текущий звук (если играет)."""
        _play(None, SND_PURGE)

    def wav(self, name: str) -> bytes:
        """Содержимое sounds/<name>.wav; пусто, если файла нет."""
        if not self._loaded:
            self._loaded = True
            try:
                entries = os.listdir(self.sounds_dir)
            except OSError:
                entries = []
            for entry in entries:
                if not entry.lower().endswith(".wav"):
                    continue
                try:
                    with open(os.path.join(self.sounds_dir, entry), "rb") as f:
                        self._sounds[entry[:-4]] = f.read()
                except OSError:
                    continue
        return self._sounds.get(name, b"")


__all__ = ["AudioPlayer"]
