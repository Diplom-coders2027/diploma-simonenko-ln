"""Случайные события: шутки, глитчи, спонтанный танец и прочие мелочи.

Событие — это реплика плюс необязательная анимация и звук. Таблица
декларативная, поэтому новые события добавляются одной строкой и не
требуют правок в окне.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Dict, Iterable, Optional, Sequence, Tuple

from PyQt6.QtCore import pyqtSignal

from dialogue.scheduler import RandomScheduler, weighted_pick
from events.window_metadata import is_fullscreen_foreground


@dataclass(frozen=True)
class RandomEvent:
    key: str
    category: str
    weight: float = 1.0
    cooldown: float = 120.0
    animation: Optional[str] = None
    sound: Optional[str] = None


EVENTS: Tuple[RandomEvent, ...] = (
    RandomEvent("joke", "joke", weight=4, cooldown=150, animation="grin"),
    RandomEvent("tease", "tease", weight=3, cooldown=180, animation="grin"),
    RandomEvent("glitch", "glitch", weight=1, cooldown=300,
                animation="glitch", sound="glitch"),
    RandomEvent("dance", "dance", weight=1, cooldown=420,
                animation="dance", sound="click"),
    RandomEvent("stretch", "stretch", weight=2, cooldown=240, animation="idle_blink"),
    RandomEvent("sigh", "sigh", weight=2, cooldown=200, animation="idle_blink"),
    RandomEvent("look", "look", weight=1, cooldown=240, animation="idle_blink"),
)

MIN_INTERVAL = 120.0
MAX_INTERVAL = 300.0


def available_events(
    events: Sequence[RandomEvent],
    last_fired: Dict[str, float],
    now: float,
) -> list[RandomEvent]:
    """События, чей персональный кулдаун уже истёк."""
    result = []
    for event in events:
        fired = last_fired.get(event.key)
        if fired is None or now - fired >= event.cooldown:
            result.append(event)
    return result


def pick_event(
    events: Sequence[RandomEvent] = EVENTS,
    last_fired: Optional[Dict[str, float]] = None,
    now: Optional[float] = None,
    rng=random,
) -> Optional[RandomEvent]:
    """Случайное доступное событие по весам или None, если все на кулдауне."""
    last_fired = last_fired or {}
    if now is None:
        now = time.monotonic()
    candidates = available_events(events, last_fired, now)
    if not candidates:
        return None
    return weighted_pick([(event, event.weight) for event in candidates], rng)


class RandomEventScheduler(RandomScheduler):
    """Раз в 2–5 минут запускает случайное событие, если Капри не занята."""

    triggered = pyqtSignal(object)

    def __init__(
        self,
        window,
        state,
        events: Iterable[RandomEvent] = EVENTS,
        min_interval: float = MIN_INTERVAL,
        max_interval: float = MAX_INTERVAL,
        rng=random,
        quiet_check=None,
        parent=None,
    ):
        super().__init__(
            window,
            state,
            min_interval=min_interval,
            max_interval=max_interval,
            enabled_attr="events_enabled",
            rng=rng,
            quiet_check=quiet_check or is_fullscreen_foreground,
            parent=parent,
        )
        self.events = tuple(events)
        self._last_fired: Dict[str, float] = {}

    def _fire(self) -> None:
        now = time.monotonic()
        event = pick_event(self.events, self._last_fired, now, self._rng)
        if event is None:
            return
        self._last_fired[event.key] = now
        self.triggered.emit(event)
