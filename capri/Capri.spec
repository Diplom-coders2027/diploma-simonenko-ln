# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller-сборка Capri.

    build.bat        полная, с голосовыми командами  -> dist\\Capri\\
    build.bat lite   без голоса, для флешки         -> dist\\Capri-lite\\

Режим задаёт build.bat переменной окружения CAPRI_VOICE=1.

Capri живёт на флешке, поэтому из дистрибутива вырезается всё, что приложению
не нужно (списки excludes и DROP). Каждый пункт вырезанного закрывается
самопроверкой `Capri.exe --selfcheck`: она проверяет, что после чистки
sha256, спрайты, шрифты, звуки и голос по-прежнему работают.
"""
import fnmatch
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).resolve()  # папка capri/
ASSETS = ROOT / "assets"
VOICE = os.environ.get("CAPRI_VOICE") == "1"
NAME = "Capri" if VOICE else "Capri-lite"
ICON = os.environ.get("CAPRI_ICON") or None

# Папка проекта уже в sys.path: отсюда берётся имя папки модели, а Analysis
# наследует этот путь — отдельный pathex не нужен.
sys.path.insert(0, str(ROOT))
from voice.model import MODEL_DIR_NAME  # noqa: E402

MODEL = ASSETS / "voice" / MODEL_DIR_NAME
if VOICE and not MODEL.is_dir():
    raise SystemExit(
        f"Голосовая модель не найдена: {MODEL}\n"
        "Выполните python tools/setup_voice.py или соберите lite (build.bat lite)."
    )

# Всё из assets, кроме голоса: спрайты, шрифты, звуки, фразы, иконка.
# В исходниках рядом с моделью могут лежать архивы загрузки — они не попадают в сборку.
# Для папки назначение — её имя, для файла — папка, в которую он ложится (иначе
# PyInstaller сделает из файла пустую папку с его именем).
datas = []
for path in sorted(ASSETS.iterdir()):
    if path.name == "voice":
        continue
    if path.is_dir():
        datas.append((str(path), "assets/" + path.name))
    elif path.suffix.lower() in (".png", ".json", ".ico"):
        datas.append((str(path), "assets"))
binaries = []
hiddenimports = []
if VOICE:
    datas.append((str(MODEL), f"assets/voice/{MODEL_DIR_NAME}"))
    datas_v, binaries_v, hiddenimports_v = collect_all("vosk")
    datas += datas_v
    binaries += binaries_v
    hiddenimports += hiddenimports_v

# --- модули, которые в сборку не попадают --------------------------------
excludes = [
    # Pillow: Capri читает только PNG; остальные кодеки — 8 МБ.
    "PIL._avif",
    "PIL._webp",
    "PIL._imagingcms",
    "PIL._imagingtk",
    "PIL._imagingjpg2000",
    # OpenSSL: sha256 считается встроенным _sha2, сеть не используется.
    "_hashlib",
    "_ssl",
    # Инструменты сборки и тесты приложению не нужны.
    "setuptools",
    "pkg_resources",
    "_distutils_hack",
    "tkinter",
    "_tkinter",
]
if not VOICE:
    excludes += [
        "vosk",
        "cffi",
        "_cffi_backend",
        "PyQt6.QtMultimedia",
        "PyQt6.QtNetwork",
        # Хвост зависимостей vosk.
        "requests",
        "urllib3",
        "charset_normalizer",
        "idna",
        "certifi",
        "srt",
        "tqdm",
        "websockets",
    ]

# --- файлы, вырезаемые из результата анализа -----------------------------
# Шаблоны — по пути назначения внутри _internal.
DROP = [
    "pyqt6/qt6/bin/opengl32sw.dll",  # программный OpenGL: Capri рисует растром (20 МБ)
    "pyqt6/qt6/bin/qt6svg*.dll",     # SVG не используется
    # OpenSSL для QtNetwork (хук PyQt6 берёт его из папки Python): сеть не используется.
    "libcrypto*.dll",
    "libssl*.dll",
    "pyqt6/qt6/plugins/imageformats/*",  # PNG читает сам Qt, прочие форматы не нужны
    "pyqt6/qt6/plugins/iconengines/*",   # svg-иконки
    "pyqt6/qt6/plugins/tls/*",           # TLS
    "pyqt6/qt6/plugins/networkinformation/*",
    "pyqt6/qt6/plugins/generic/*",       # сенсорный ввод TUIO
    "pyqt6/qt6/plugins/platforms/qminimal.dll",
    "pyqt6/qt6/translations/*",  # QTranslator не загружается: 128 файлов, 7 МБ
]
if VOICE:
    # Микрофон пишет родной бэкенд Windows (QT_MEDIA_BACKEND=windows в
    # voice/recorder.py), FFmpeg в сборке не нужен (21 МБ).
    DROP += [
        "pyqt6/qt6/bin/av*.dll",
        "pyqt6/qt6/bin/sw*.dll",
        "pyqt6/qt6/bin/postproc*.dll",
        "pyqt6/qt6/plugins/multimedia/ffmpegmediaplugin.dll",
    ]
else:
    # Без голоса QtNetwork не нужен никому: его собирал только QtMultimedia.
    DROP += ["pyqt6/qt6/bin/qt6network.dll"]


def drop(entries, patterns):
    """Делит TOC на оставленное и вырезанное (путь назначения подходит под шаблон)."""
    kept, cut = [], []
    for entry in entries:
        name = entry[0].replace("\\", "/").lower()
        if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns):
            cut.append(entry)
        else:
            kept.append(entry)
    return kept, cut


a = Analysis(
    [str(ROOT / "main.py")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

a.binaries, cut_binaries = drop(a.binaries, DROP)
a.datas, cut_datas = drop(a.datas, DROP)
cut = cut_binaries + cut_datas
cut_mb = sum(os.path.getsize(entry[1]) for entry in cut if os.path.exists(entry[1])) / 1048576
print(f"[Capri.spec] {NAME}: вырезано {len(cut)} файлов, {cut_mb:.1f} МБ")

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Capri",  # Capri.exe в обоих случаях; папки различаются — см. NAME
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=NAME,
)
