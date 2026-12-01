"""Приведение звука с микрофона к формату Vosk: 16 кГц, моно, int16.

Qt может отдать 48 кГц стерео float — Vosk ждёт ровно 16 кГц mono s16le.
Функции чистые (без Qt), поэтому их легко тестировать.
"""
from __future__ import annotations

import math
from array import array

TARGET_RATE = 16000


def _mono(samples: array, channels: int) -> array:
    if channels <= 1:
        return samples
    out = array("h")
    usable = len(samples) - (len(samples) % channels)
    for i in range(0, usable, channels):
        out.append(sum(samples[i:i + channels]) // channels)
    return out


def _to_int16(samples: array, sample_format: str) -> array:
    fmt = (sample_format or "").lower()
    if fmt in ("int16", "short"):
        return samples
    if fmt in ("float", "float32"):
        out = array("h")
        for value in samples:
            out.append(max(-32768, min(32767, int(value * 32767.0))))
        return out
    if fmt in ("int32", "int"):
        return array("h", [max(-32768, min(32767, value >> 16)) for value in samples])
    if fmt in ("uint8", "uchar"):
        return array("h", [(int(value) - 128) << 8 for value in samples])
    return array("h")


def _resample(samples: array, rate: int) -> array:
    if rate == TARGET_RATE or not samples:
        return samples
    count = max(1, int(round(len(samples) * TARGET_RATE / float(rate))))
    out = array("h", [0]) * count
    step = rate / float(TARGET_RATE)
    last = len(samples) - 1
    for i in range(count):
        position = i * step
        left = int(position)
        right = min(left + 1, last)
        fraction = position - left
        out[i] = int(samples[left] * (1.0 - fraction) + samples[right] * fraction)
    return out


def to_vosk_pcm(
    data: bytes,
    sample_rate: int,
    channels: int,
    sample_format: str,
) -> bytes:
    """bytes с микрофона -> 16 кГц mono int16 (сырой PCM для Vosk)."""
    if not data or sample_rate <= 0 or channels <= 0:
        return b""

    fmt = (sample_format or "").lower()
    if fmt in ("int16", "short"):
        samples = array("h")
        samples.frombytes(data[: len(data) - (len(data) % 2)])
    elif fmt in ("float", "float32"):
        samples = array("f")
        samples.frombytes(data[: len(data) - (len(data) % 4)])
    elif fmt in ("int32", "int"):
        samples = array("i")
        samples.frombytes(data[: len(data) - (len(data) % 4)])
    elif fmt in ("uint8", "uchar"):
        samples = array("B")
        samples.frombytes(data)
    else:
        return b""

    if not samples:
        return b""
    samples = _to_int16(samples, fmt)
    samples = _mono(samples, channels)
    samples = _resample(samples, sample_rate)
    return samples.tobytes()


def rms_int16(data: bytes) -> float:
    """Громкость куска int16 PCM: 0..32767. Для детектора тишины."""
    usable = len(data) - (len(data) % 2)
    if usable <= 0:
        return 0.0
    samples = array("h")
    samples.frombytes(data[:usable])
    if not samples:
        return 0.0
    return math.sqrt(sum(value * value for value in samples) / len(samples))
