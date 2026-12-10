"""Пути приложения: работают и из исходников, и из PyInstaller-сборки."""
from __future__ import annotations

import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))

if FROZEN:
    # В одинфайловой/однопапочной сборке resources лежат в _MEIPASS,
    # а state.json и capri_workspace должны жить рядом с .exe.
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    ASSETS_DIR = os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "assets")
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ASSETS_DIR = os.path.join(APP_DIR, "assets")

STATE_PATH = os.path.join(APP_DIR, "state.json")
WORKSPACE_DIR = os.path.join(APP_DIR, "capri_workspace")
VOICE_DIR = os.path.join(ASSETS_DIR, "voice")

# Колония: реестр копий лежит рядом с state.json, метка — внутри каждой копии.
COLONY_PATH = os.path.join(APP_DIR, "colony.json")
MEMBER_MARKER = "colony_member.json"


def asset(*parts: str) -> str:
    return os.path.join(ASSETS_DIR, *parts)


def sprite(name: str) -> str:
    return os.path.join(ASSETS_DIR, "sprites", name + ".png")
