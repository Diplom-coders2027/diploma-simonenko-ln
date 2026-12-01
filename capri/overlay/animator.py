"""Спрайтовый аниматор Капри.

Геометрия повторяет оригинальный cross/Pet.cs:

* окно ``Fit()`` = ``0.77 * size + 16`` на ``1.16 * size + 16``;
* кадр рисуется в квадрат ``size x size`` с центром
  ``(size/2 - FrameX, size/2 - FrameY)``;
* ``FrameX = 0.08*size - 8``, ``FrameY = -0.06*size - 8``;
* бедро (точка посадки на окно) = ``(size*SitX, size*SitY)``.

Благодаря этому один и тот же ``size`` даёт одинаковый масштаб персонажа
на всех клипах, а перч садится ровно на кромку окна.
"""
from __future__ import annotations

import math
import os
import time
from typing import Dict, List, Optional, Tuple

from PIL import Image
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBitmap, QImage, QPainter, QPixmap, QRegion
from PyQt6.QtWidgets import QWidget

from core.paths import sprite
from core.state import MAX_SIZE, MIN_SIZE

# --- константы оригинала (cross/Pet.cs) --------------------------------
SIT_X = 0.30
SIT_Y = 0.79
PERCH_TOP = 0.17
FRAME_X_COEF = 0.08
FRAME_Y_COEF = -0.06
FRAME_PAD = 8.0
WINDOW_W_COEF = 0.77
WINDOW_H_COEF = 1.16

# 26 px влево и 36 px вниз в 384-пиксельном арте.
PERCH_SHIFT_X = -26.0 / 384.0
PERCH_SHIFT_Y = 36.0 / 384.0

# name -> (frames, fps, height_mult, shift_x, shift_y)
CLIP_TABLE: Dict[str, Tuple[int, float, float, float, float]] = {
    "idle": (60, 24, 1.11, 11.0 / 384 * 1.11, 0.0),
    "idle_blink": (8, 24, 1.11, 11.0 / 384 * 1.11, 0.0),
    "idle_blink_glitch": (8, 24, 1.11, 11.0 / 384 * 1.11, 0.0),
    "idle_mouth": (5, 12, 1.11, 11.0 / 384 * 1.11, 0.0),
    "idle_legacy": (16, 8, 1.11, 0.0, 0.0),
    "blink": (4, 8, 1.11, 0.0, 0.0),
    "blink_glitch": (4, 8, 1.11, 0.0, 0.0),
    "glitch": (10, 15, 1.11, 0.0, 0.0),
    "dangle": (24, 10, 1.11, 0.0, 0.0),
    "perch": (60, 30, 1.0, PERCH_SHIFT_X, PERCH_SHIFT_Y),
    "perch_blink": (8, 30, 1.0, PERCH_SHIFT_X, PERCH_SHIFT_Y),
    "perch_blink_glitch": (8, 30, 1.0, PERCH_SHIFT_X, PERCH_SHIFT_Y),
    "perch_glitch": (10, 15, 1.0, PERCH_SHIFT_X, PERCH_SHIFT_Y),
    "perch_sleep": (8, 2, 1.0, PERCH_SHIFT_X, PERCH_SHIFT_Y),
    "perch_music": (60, 30, 1.0, PERCH_SHIFT_X, PERCH_SHIFT_Y),
    "mouth": (5, 12, 1.11, 0.0, 0.0),
    "walk": (12, 12, 1.11, 0.0, 0.0),
    "dance": (16, 16, 1.11, 0.0, 0.0),
    "arrive": (14, 15, 1.11, 0.0, 0.0),
    "leave": (12, 15, 1.11, 0.0, 0.0),
    "perch_arrive": (14, 15, 1.0, PERCH_SHIFT_X, PERCH_SHIFT_Y),
    "perch_leave": (12, 15, 1.0, PERCH_SHIFT_X, PERCH_SHIFT_Y),
    "grin": (16, 8, 1.11, 0.0, 0.0),
    "sleep": (16, 6, 1.11, 0.0, 0.0),
    "wake": (13, 15, 1.11, 0.0, 0.0),
}

# Клипы, которые крутятся по кругу. Остальные проигрываются один раз
# и сообщают finished — окно возвращается к контекстной анимации.
LOOPING_CLIPS = {
    "idle",
    "idle_legacy",
    "dangle",
    "perch",
    "perch_music",
    "perch_sleep",
    "sleep",
    "dance",
    "walk",
}

# В оригинале perch_sleep — не отдельный файл, а кадр 4 из perch_blink.
# Держим его неподвижно, как C# (PerchSleepCell = 4).
HELD_FRAMES = {
    "perch_sleep": ("perch_blink", 4),
}

# Если файла нет — берём ближайший существующий клип.
CLIP_FALLBACK = {
    "perch_sleep": "perch",
    "perch_music": "perch",
    "perch_blink": "perch",
    "perch_blink_glitch": "perch",
    "perch_glitch": "perch",
    "perch_arrive": "perch",
    "perch_leave": "perch",
}

MAX_CACHED_CLIPS = 8

# Маску окна обновляем не чаще 15 раз в секунду: SetWindowRgn на Windows
# при 30 fps заметно дороже, чем сама отрисовка.
MASK_INTERVAL = 1.0 / 15.0


def pil_to_qpixmap(img: Image.Image) -> QPixmap:
    """PIL RGBA -> QPixmap без потери альфы."""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qimg = QImage(data, img.width, img.height, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimg.copy())


class Clip:
    """Один спрайт-лист: лист целиком + ленивая нарезка кадров."""

    def __init__(self, name: str, assets_dir: str):
        self.name = name
        self.held = name in HELD_FRAMES
        self.held_index = 0
        self.fps = 8.0
        self.height_mult = 1.0
        self.shift_x = 0.0
        self.shift_y = 0.0
        self.loops = name in LOOPING_CLIPS
        self.missing = False
        self.sheet: Optional[Image.Image] = None
        self.left_sheet: Optional[Image.Image] = None
        self.cell_w = 0
        self.cell_h = 0
        self.count = 1
        self.asset_name = "idle"

        # Неизвестный клип безопаснее показать как idle, чем растянуть
        # случайный лист на один кадр.
        spec_name = name if name in CLIP_TABLE else "idle"
        count, fps, height, shift_x, shift_y = CLIP_TABLE[spec_name]
        self.fps = float(fps)
        self.height_mult = float(height)
        self.shift_x = float(shift_x)
        self.shift_y = float(shift_y)

        asset = HELD_FRAMES[name][0] if self.held else spec_name
        self.held_index = HELD_FRAMES[name][1] if self.held else 0
        frames = int(count)
        if self.held:
            # Столько кадров в исходном листе, чтобы правильно нарезать.
            frames = CLIP_TABLE.get(asset, (8, 30.0, 1.0, 0.0, 0.0))[0]
            self.fps = 2.0

        sheet_path = sprite(asset)
        if not os.path.exists(sheet_path):
            asset = CLIP_FALLBACK.get(spec_name, "idle")
            frames = CLIP_TABLE.get(asset, (1, 8.0, 1.0, 0.0, 0.0))[0]
            sheet_path = sprite(asset)

        if not os.path.exists(sheet_path):
            asset = "idle"
            frames = CLIP_TABLE["idle"][0]
            sheet_path = sprite(asset)

        self.asset_name = asset
        try:
            with Image.open(sheet_path) as source:
                img = source.convert("RGBA")
        except Exception as exc:  # noqa: BLE001 - не роняем питомца из-за арта
            print(f"[Animator] не удалось открыть {sheet_path}: {exc}")
            img = Image.new("RGBA", (384, 384), (0, 0, 0, 0))
            frames = 1

        if frames < 1 or img.width % frames != 0:
            # Битый лист: показываем как один кадр.
            frames = 1
        self.sheet = img
        self.count = frames
        self.cell_w = img.width // frames
        self.cell_h = img.height
        self.held = self.held and self.count > self.held_index

        left_path = sprite(asset + "_flipped")
        self.left_path = left_path if os.path.exists(left_path) else None

    # --- ленивые кадры ------------------------------------------------
    def _left(self) -> Optional[Image.Image]:
        """Левосторонний лист грузится только когда реально понадобился."""
        if self.left_path is None:
            return None
        if self.left_sheet is None:
            try:
                with Image.open(self.left_path) as source:
                    self.left_sheet = source.convert("RGBA")
            except Exception:
                self.left_path = None
                return None
        return self.left_sheet

    def has_left(self) -> bool:
        return self.left_path is not None

    def frame(self, index: int, left: bool) -> Image.Image:
        if self.held:
            index = self.held_index
        else:
            index %= max(1, self.count)

        sheet = self._left() if left else None
        if sheet is None or sheet.width % self.count != 0:
            sheet = self.sheet
        width = sheet.width // max(1, self.count)
        return sheet.crop((index * width, 0, (index + 1) * width, sheet.height))

    @property
    def interval_ms(self) -> int:
        return max(16, int(1000.0 / max(0.1, self.fps)))


class Animator(QWidget):
    """Виджет с текущим кадром. Маску окна применяет CapriWindow."""

    size_changed = pyqtSignal(QPointF, QPointF)  # старое и новое бедро
    finished = pyqtSignal(str)
    frame_changed = pyqtSignal()

    def __init__(self, assets_dir: str, parent=None):
        super().__init__(parent)
        self.assets_dir = assets_dir
        self._clips: Dict[str, Clip] = {}
        self._clip_order: List[str] = []
        self._current_name = "idle"
        self._current: Optional[Clip] = None
        self._frame_index = 0
        self._playing = True
        self._finished_emitted = False
        self._base_size = 240
        self._facing_left = False
        self._left_art = False
        self._pix_cache: Dict[int, QPixmap] = {}
        self._mask_cache: Dict[int, QRegion] = {}
        self._region = QRegion()
        self._last_mask_at = 0.0
        self._mask_pending = False

        # Прозрачные поля не должны ловить мышь: события идут в CapriWindow.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._advance)

        self.load_clip("idle")
        self._apply_geometry()

    # --- свойства -----------------------------------------------------
    @property
    def base_size(self) -> int:
        return self._base_size

    @property
    def current_name(self) -> str:
        return self._current_name

    @property
    def facing_left(self) -> bool:
        return self._facing_left

    @property
    def playing(self) -> bool:
        return self._playing

    # --- геометрия из cross/Pet.cs -----------------------------------
    @staticmethod
    def frame_x(size: float) -> float:
        return size * FRAME_X_COEF - FRAME_PAD

    @staticmethod
    def frame_y(size: float) -> float:
        return size * FRAME_Y_COEF - FRAME_PAD

    @classmethod
    def window_size_for(cls, size: int) -> Tuple[int, int]:
        return (
            int(math.ceil(size * WINDOW_W_COEF + 2 * FRAME_PAD)),
            int(math.ceil(size * WINDOW_H_COEF + 2 * FRAME_PAD)),
        )

    @classmethod
    def centre_for(cls, size: float) -> QPointF:
        return QPointF(size / 2.0 - cls.frame_x(size), size / 2.0 - cls.frame_y(size))

    @classmethod
    def hip_for(cls, size: float, facing_left: bool) -> QPointF:
        across = (1.0 - SIT_X) if facing_left else SIT_X
        return QPointF(
            size * across - cls.frame_x(size),
            size * SIT_Y - cls.frame_y(size),
        )

    @classmethod
    def headroom_for(cls, size: float) -> int:
        """Сколько пикселей нужно над кромкой, чтобы не обрезало голову."""
        return int(math.ceil(size * (SIT_Y - PERCH_TOP)))

    def hip_offset(self) -> QPointF:
        return self.hip_for(self._base_size, self._facing_left)

    def body_rect(self) -> QRectF:
        if self._current is None or not self._current.cell_h:
            return QRectF()
        centre = self.centre_for(self._base_size)
        tall = self._base_size * self._current.height_mult
        wide = tall * self._current.cell_w / float(self._current.cell_h)
        return QRectF(
            centre.x() - wide / 2.0 + self._current.shift_x * self._base_size,
            centre.y() - tall / 2.0 + self._current.shift_y * self._base_size,
            wide,
            tall,
        )

    def draw_rect(self) -> QRectF:
        """Прямоугольник отрисовки; для правостороннего арта — зеркалим."""
        rect = self.body_rect()
        if rect.isNull() or not self._facing_left or self._left_art:
            return rect
        centre_x = self.centre_for(self._base_size).x()
        return QRectF(
            2.0 * centre_x - (rect.x() + rect.width()),
            rect.y(),
            rect.width(),
            rect.height(),
        )

    # --- размер и направление ----------------------------------------
    def set_base_size(self, size: int) -> None:
        size = max(MIN_SIZE, min(MAX_SIZE, int(size)))
        if size == self._base_size:
            self._apply_geometry()
            return
        old_hip = self.hip_offset()
        self._base_size = size
        self._clear_caches()
        self._apply_geometry()
        self.updateGeometry()
        self._apply_mask(force=True)
        self.update()
        self.size_changed.emit(old_hip, self.hip_offset())

    def _apply_geometry(self) -> None:
        width, height = self.window_size_for(self._base_size)
        if (self.width(), self.height()) != (width, height):
            self.setFixedSize(width, height)

    def set_facing_left(self, left: bool) -> None:
        left = bool(left)
        if left == self._facing_left:
            return
        self._facing_left = left
        self._clear_caches()
        self._apply_mask(force=True)
        self.update()

    def _clear_caches(self) -> None:
        self._pix_cache.clear()
        self._mask_cache.clear()
        self._left_art = bool(self._current and self._current.has_left())

    # --- клипы --------------------------------------------------------
    def _clip(self, name: str) -> Clip:
        if name not in self._clips:
            self._clips[name] = Clip(name, self.assets_dir)
            self._clip_order.append(name)
            while len(self._clip_order) > MAX_CACHED_CLIPS:
                for old in self._clip_order:
                    if old != name and old != self._current_name:
                        self._clip_order.remove(old)
                        self._clips.pop(old, None)
                        break
                else:
                    break
        return self._clips[name]

    def load_clip(self, name: str, restart: bool = True) -> None:
        logical = name[:-8] if name.endswith("_flipped") else name
        clip = self._clip(logical)
        if logical == self._current_name and not restart:
            return

        self._current_name = logical
        self._current = clip
        self._frame_index = 0
        self._finished_emitted = False
        self._clear_caches()
        if self._playing:
            self._timer.start(clip.interval_ms)
        self._apply_mask(force=True)
        self.update()

    def play(self) -> None:
        self._playing = True
        if self._current is not None:
            self._finished_emitted = False
            self._timer.start(self._current.interval_ms)
            self._apply_mask(force=True)

    def pause(self) -> None:
        self._playing = False
        self._timer.stop()

    def _advance(self) -> None:
        if self._current is None or not self._playing:
            return
        count = max(1, self._current.count)
        if self._current.held:
            return
        next_index = self._frame_index + 1
        if next_index >= count:
            if self._current.loops:
                next_index = 0
            else:
                self._frame_index = count - 1
                self._timer.stop()
                self.update()
                self._apply_mask(force=True)
                if not self._finished_emitted:
                    self._finished_emitted = True
                    self.finished.emit(self._current_name)
                return
        self._frame_index = next_index
        self.update()
        self._apply_mask()

    # --- отрисовка и маска --------------------------------------------
    def _scaled_pixmap(self, index: int) -> Optional[QPixmap]:
        if self._current is None:
            return None
        if index in self._pix_cache:
            return self._pix_cache[index]
        rect = self.draw_rect()
        if rect.isNull():
            return None
        width = max(1, int(round(rect.width())))
        height = max(1, int(round(rect.height())))
        scaled = self._current.frame(index, self._left_art)
        scaled = scaled.resize((width, height), Image.LANCZOS)
        if self._facing_left and not self._left_art:
            scaled = scaled.transpose(Image.FLIP_LEFT_RIGHT)
        pixmap = pil_to_qpixmap(scaled)
        self._pix_cache[index] = pixmap
        return pixmap

    def _mask_for(self, index: int) -> QRegion:
        if index in self._mask_cache:
            return self._mask_cache[index]
        pixmap = self._scaled_pixmap(index)
        rect = self.draw_rect()
        if pixmap is None or rect.isNull() or pixmap.isNull():
            return QRegion()
        alpha = pixmap.toImage().createAlphaMask()
        region = QRegion(QBitmap.fromImage(alpha))
        region.translate(int(round(rect.x())), int(round(rect.y())))
        self._mask_cache[index] = region
        return region

    def current_mask(self) -> QRegion:
        return self._region

    def _apply_mask(self, force: bool = False) -> None:
        region = self._mask_for(self._frame_index)
        if region.isEmpty():
            return
        now = time.monotonic()
        if not force and now - self._last_mask_at < MASK_INTERVAL:
            self._mask_pending = True
            return
        self._last_mask_at = now
        self._mask_pending = False
        self._region = region
        self.frame_changed.emit()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        pixmap = self._scaled_pixmap(self._frame_index)
        rect = self.draw_rect()
        if pixmap is None or rect.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(int(round(rect.x())), int(round(rect.y())), pixmap)
        painter.end()
