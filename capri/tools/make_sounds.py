"""Генерирует короткие процедурные WAV-звуки для Capri.

Никаких внешних ассетов и зависимостей: только стандартный wave + math.
Запуск: python tools/make_sounds.py
"""
from __future__ import annotations

import math
import os
import random
import struct
import wave

RATE = 22050
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "sounds")

# Плеер (winsound) не умеет менять громкость, поэтому тот же множитель,
# с которым раньше играл QSoundEffect, зашит в сами WAV.
PLAY_GAIN = 0.6


def write(name: str, samples: list[float], volume: float = 0.22) -> None:
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name + ".wav")
    frames = bytearray()
    for value in samples:
        clipped = max(-1.0, min(1.0, value * volume * PLAY_GAIN))
        frames += struct.pack("<h", int(clipped * 32767))
    with wave.open(path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(bytes(frames))
    print("wrote", path, f"{len(samples) / RATE:.2f}s")


def tone(freq_from: float, freq_to: float, seconds: float, wave_type: str = "sine") -> list[float]:
    total = int(RATE * seconds)
    out = []
    phase = 0.0
    for i in range(total):
        t = i / max(1, total - 1)
        freq = freq_from + (freq_to - freq_from) * t
        phase += 2 * math.pi * freq / RATE
        if wave_type == "square":
            value = 1.0 if math.sin(phase) >= 0 else -1.0
        else:
            value = math.sin(phase)
        # мягкая атака/затухание, чтобы не щёлкало
        env = min(1.0, i / (RATE * 0.006)) * min(1.0, (total - i) / (RATE * 0.03))
        out.append(value * env)
    return out


def noise(seconds: float, seed: int = 7) -> list[float]:
    rng = random.Random(seed)
    total = int(RATE * seconds)
    out = []
    hold = 0.0
    for i in range(total):
        if i % 28 == 0:  # биткраш: держим значение несколько сэмплов
            hold = rng.uniform(-1.0, 1.0)
        env = 1.0 - i / total
        out.append(hold * env)
    return out


def mix(a: list[float], b: list[float]) -> list[float]:
    size = max(len(a), len(b))
    return [(a[i] if i < len(a) else 0.0) + (b[i] if i < len(b) else 0.0) for i in range(size)]


def step(seed: int = 11) -> list[float]:
    """Шаг: короткий шорох ступни и низкий удар пятки о кромку."""
    rng = random.Random(seed)
    total = int(RATE * 0.11)
    out = []
    hold = 0.0
    phase = 0.0
    for i in range(total):
        if i % 6 == 0:  # грубый шум: значение держится несколько сэмплов
            hold = rng.uniform(-1.0, 1.0)
        t = i / max(1, total - 1)
        # Шум гаснет быстро, удар пятки звучит чуть дольше.
        attack = min(1.0, i / (RATE * 0.003))
        env_noise = attack * math.exp(-28.0 * t)
        env_thud = attack * math.exp(-9.0 * t)
        freq = 180.0 - 90.0 * t
        phase += 2 * math.pi * freq / RATE
        out.append(0.55 * hold * env_noise + 0.6 * math.sin(phase) * env_thud)
    return out


def main() -> None:
    write("say", tone(1180, 1320, 0.045, "square"), 0.10)
    write("click", mix(tone(900, 1500, 0.055, "square"), noise(0.03)), 0.16)
    write("pet", tone(620, 980, 0.20), 0.20)
    write("glitch", mix(noise(0.14, seed=3), tone(180, 120, 0.14, "square")), 0.26)
    write("sleep", tone(440, 210, 0.38), 0.18)
    write("wake", tone(330, 700, 0.26), 0.20)
    # Шаги звучат два раза в секунду: тихо и коротко, чтобы не утомлять.
    write("step", step(), 0.15)


if __name__ == "__main__":
    main()
