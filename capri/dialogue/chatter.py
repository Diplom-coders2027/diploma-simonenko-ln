"""Случайные реплики: редкие фразы с рандомной периодичностью.

Реплика выбирается из ``phrases.json`` по категории. Это не генерация
текста: набор фраз фиксирован, поэтому поведение предсказуемо и офлайн.
"""
from __future__ import annotations

import random
from typing import Optional, Sequence, Tuple

from PyQt6.QtCore import pyqtSignal

from dialogue.scheduler import RandomScheduler, weighted_pick
from events.window_metadata import is_fullscreen_foreground

# Категории «болтовни»: (ключ в phrases.json, вес).
CHATTER_CATEGORIES: Tuple[Tuple[str, float], ...] = (
    ("comment", 4),
    ("observation", 3),
    ("thought", 2),
    ("tease", 2),
    ("self_irony", 2),
)

MIN_INTERVAL = 60.0
MAX_INTERVAL = 150.0


def pick_category(
    categories: Sequence[Tuple[str, float]] = CHATTER_CATEGORIES,
    rng=random,
    last: Optional[str] = None,
) -> Optional[str]:
    """Категория по весам; по возможности не повторяет предыдущую."""
    pool = [(key, weight) for key, weight in categories if key != last]
    if not pool:
        pool = list(categories)
    return weighted_pick(pool, rng)


class RandomChatter(RandomScheduler):
    """Раз в 1–3 минуты выдаёт случайную реплику, если Капри не занята."""

    remark = pyqtSignal(str)

    def __init__(
        self,
        window,
        state,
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
            enabled_attr="chatter_enabled",
            rng=rng,
            quiet_check=quiet_check or is_fullscreen_foreground,
            parent=parent,
        )
        self._last_category: Optional[str] = None

    def _fire(self) -> None:
        category = pick_category(CHATTER_CATEGORIES, self._rng, self._last_category)
        if not category:
            return
        self._last_category = category
        self.remark.emit(category)
