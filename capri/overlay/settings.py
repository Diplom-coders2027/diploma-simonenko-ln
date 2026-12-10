"""Окно настроек Капри: перч, сон, реплики, напоминания, внешний вид, голос, файлы.

Диалог оформлен в стилистике оверлейного пузыря Капри (тёмный фон,
неоново-розовая рамка #ff2a6d, шрифт UI). Применяет значения
``CapriWindow.apply_settings``.
"""
from __future__ import annotations

from typing import Dict

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core import fonts
from core.state import SIZE_NAMES, CapriState
from colony.policy import MAX_MEMBERS
from events.mood_controller import mood_level
from files.settings_widget import FileSettingsWidget


def _build_stylesheet() -> str:
    ui_font = fonts.FONT_FAMILIES.get("ui", "Segoe UI")
    mono_font = fonts.FONT_FAMILIES.get("mono", "Consolas")
    return f"""
        QDialog {{
            background-color: #0e0a12;
            color: #f6ecff;
            font-family: '{ui_font}';
            font-size: 13px;
        }}
        QScrollArea, QWidget#settingsInner {{
            background-color: #0e0a12;
            color: #f6ecff;
            border: none;
        }}
        QLabel {{
            color: #f6ecff;
            background: transparent;
        }}
        QLabel#dialogHeader {{
            color: #ff2a6d;
            font-family: '{mono_font}';
            font-size: 15px;
            font-weight: bold;
            letter-spacing: 1px;
        }}
        QLabel#dialogSubheader {{
            color: rgba(246, 236, 255, 160);
            font-size: 11px;
        }}
        QFrame#headerLine {{
            background-color: rgba(255, 42, 109, 170);
            max-height: 1px;
            min-height: 1px;
            border: none;
        }}
        QGroupBox {{
            background-color: rgba(24, 17, 32, 220);
            border: 1px solid rgba(255, 42, 109, 130);
            border-radius: 10px;
            margin-top: 14px;
            padding: 14px 12px 10px 12px;
            font-weight: bold;
            color: #f6ecff;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            subcontrol-position: top left;
            left: 12px;
            top: 2px;
            padding: 0 6px;
            color: #ff2a6d;
            background-color: #0e0a12;
            border-radius: 4px;
            font-size: 12px;
        }}
        QCheckBox {{
            color: #f6ecff;
            spacing: 8px;
            padding: 2px 0;
        }}
        QCheckBox::indicator {{
            width: 16px;
            height: 16px;
            border-radius: 4px;
            border: 1px solid rgba(255, 42, 109, 180);
            background-color: rgba(14, 10, 18, 220);
        }}
        QCheckBox::indicator:hover {{
            border-color: #ff5c8d;
        }}
        QCheckBox::indicator:checked {{
            background-color: #ff2a6d;
            border-color: #ff2a6d;
        }}
        QSpinBox, QComboBox {{
            background-color: rgba(14, 10, 18, 230);
            color: #f6ecff;
            border: 1px solid rgba(255, 42, 109, 140);
            border-radius: 6px;
            padding: 4px 8px;
            min-height: 22px;
        }}
        QSpinBox:hover, QComboBox:hover, QSpinBox:focus, QComboBox:focus {{
            border-color: #ff2a6d;
        }}
        QComboBox::drop-down {{
            border: none;
            width: 22px;
        }}
        QComboBox QAbstractItemView {{
            background-color: #140e1c;
            color: #f6ecff;
            border: 1px solid rgba(255, 42, 109, 180);
            selection-background-color: rgba(255, 42, 109, 150);
            outline: none;
        }}
        QSlider::groove:horizontal {{
            height: 6px;
            background: rgba(14, 10, 18, 230);
            border: 1px solid rgba(255, 42, 109, 110);
            border-radius: 3px;
        }}
        QSlider::sub-page:horizontal {{
            background: rgba(255, 42, 109, 190);
            border-radius: 3px;
        }}
        QSlider::handle:horizontal {{
            background: #ff2a6d;
            border: 1px solid #f6ecff;
            width: 14px;
            height: 14px;
            margin: -5px 0;
            border-radius: 7px;
        }}
        QListWidget {{
            background-color: rgba(14, 10, 18, 230);
            color: #f6ecff;
            border: 1px solid rgba(255, 42, 109, 130);
            border-radius: 6px;
            padding: 4px;
            outline: none;
        }}
        QListWidget::item {{
            padding: 4px 6px;
            border-radius: 4px;
        }}
        QListWidget::item:selected {{
            background-color: rgba(255, 42, 109, 150);
        }}
        QPushButton {{
            background-color: rgba(255, 42, 109, 30);
            color: #f6ecff;
            border: 1px solid rgba(255, 42, 109, 170);
            border-radius: 7px;
            padding: 6px 14px;
            font-weight: 600;
        }}
        QPushButton:hover {{
            background-color: rgba(255, 42, 109, 140);
            border-color: #ff2a6d;
        }}
        QPushButton:pressed {{
            background-color: rgba(255, 42, 109, 200);
        }}
        QScrollBar:vertical {{
            background: #0e0a12;
            width: 8px;
            margin: 2px;
        }}
        QScrollBar::handle:vertical {{
            background: rgba(255, 42, 109, 140);
            border-radius: 4px;
            min-height: 24px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: rgba(255, 42, 109, 210);
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
            background: none;
            height: 0px;
        }}
    """


class SettingsDialog(QDialog):
    action_requested = pyqtSignal(str)

    def __init__(self, state: CapriState, colony=None, parent=None):
        super().__init__(parent)
        self.state = state
        self.colony = colony
        self.setWindowTitle("Настройки Капри")
        self.setModal(True)
        self.setStyleSheet(_build_stylesheet())

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(scroll.Shape.NoFrame)

        inner = QWidget()
        inner.setObjectName("settingsInner")
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)

        # --- Заголовок ---------------------------------------------------
        header = QLabel("CAPRI // НАСТРОЙКИ")
        header.setObjectName("dialogHeader")
        layout.addWidget(header)

        subheader = QLabel("Параметры поведения, интерфейса, голоса и доступа к файлам")
        subheader.setObjectName("dialogSubheader")
        layout.addWidget(subheader)

        line = QFrame()
        line.setObjectName("headerLine")
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)

        # --- Настроение (только чтение) --------------------------------
        mood_box = QGroupBox("Настроение")
        mood_form = QFormLayout(mood_box)

        level = mood_level(state.mood)
        emoji = {"good": "🟢", "neutral": "🟡", "bad": "🔴"}.get(level, "⚪")
        label_text = {"good": "Хорошее", "neutral": "Нейтральное", "bad": "Плохое"}.get(level, "?")
        self.mood_label = QLabel(f"{emoji} {label_text} ({state.mood}/100)")
        mood_form.addRow("Текущее:", self.mood_label)

        btn_pet = QPushButton("🐾 Погладить")
        btn_pet.clicked.connect(lambda: self.action_requested.emit("pet"))
        mood_form.addRow(btn_pet)

        layout.addWidget(mood_box)

        # --- Перч -------------------------------------------------------
        perch_box = QGroupBox("Перч")
        perch_form = QFormLayout(perch_box)

        self.perch_enabled = QCheckBox("Сидеть на окнах")
        self.perch_enabled.setChecked(bool(state.perch_enabled))
        perch_form.addRow(self.perch_enabled)

        self.taskbar_fallback = QCheckBox("Садиться на панель задач, если окно не подходит")
        self.taskbar_fallback.setChecked(bool(getattr(state, "taskbar_fallback", True)))
        perch_form.addRow(self.taskbar_fallback)

        self.perch_ratio = QSlider(Qt.Orientation.Horizontal)
        self.perch_ratio.setRange(21, 69)
        self.perch_ratio.setValue(int(round(state.perch_ratio * 100)))
        ratio_label = QLabel(f"{state.perch_ratio:.2f}")
        self.perch_ratio.valueChanged.connect(
            lambda v: ratio_label.setText(f"{v / 100:.2f}")
        )
        ratio_row = QHBoxLayout()
        ratio_row.addWidget(self.perch_ratio)
        ratio_row.addWidget(ratio_label)
        perch_form.addRow("Позиция по ширине окна:", ratio_row)

        layout.addWidget(perch_box)

        # --- Сон --------------------------------------------------------
        sleep_box = QGroupBox("Сон по простою")
        sleep_form = QFormLayout(sleep_box)

        self.sleep_threshold = QSpinBox()
        self.sleep_threshold.setRange(30, 3600)
        self.sleep_threshold.setSuffix(" с")
        self.sleep_threshold.setValue(int(getattr(state, "sleep_threshold", 180)))
        sleep_form.addRow("Засыпать через:", self.sleep_threshold)

        self.lie_down_enabled = QCheckBox("Ложиться на кромке, пока ждёт сна")
        self.lie_down_enabled.setChecked(bool(getattr(state, "lie_down_enabled", True)))
        sleep_form.addRow(self.lie_down_enabled)

        layout.addWidget(sleep_box)

        # --- Реплики и события ------------------------------------------
        chatter_box = QGroupBox("Случайные реплики и события")
        chatter_form = QFormLayout(chatter_box)

        self.chatter_enabled = QCheckBox("Случайные реплики")
        self.chatter_enabled.setChecked(bool(state.chatter_enabled))
        chatter_form.addRow(self.chatter_enabled)

        self.events_enabled = QCheckBox("Случайные события")
        self.events_enabled.setChecked(bool(state.events_enabled))
        chatter_form.addRow(self.events_enabled)

        self.system_reactions_enabled = QCheckBox(
            "Реакции на батарею и загрузку процессора"
        )
        self.system_reactions_enabled.setChecked(
            bool(getattr(state, "system_reactions_enabled", True))
        )
        chatter_form.addRow(self.system_reactions_enabled)

        layout.addWidget(chatter_box)

        # --- Напоминания ------------------------------------------------
        reminder_box = QGroupBox("Напоминания")
        reminder_form = QFormLayout(reminder_box)

        self.reminders_enabled = QCheckBox("Разрешить напоминания")
        self.reminders_enabled.setChecked(
            bool(getattr(state, "reminders_enabled", True))
        )
        reminder_form.addRow(self.reminders_enabled)

        self.reminder_minutes = QSpinBox()
        self.reminder_minutes.setRange(1, 1440)
        self.reminder_minutes.setSuffix(" мин")
        self.reminder_minutes.setValue(int(getattr(state, "reminder_minutes", 20)))
        reminder_form.addRow("Пауза по умолчанию:", self.reminder_minutes)

        layout.addWidget(reminder_box)

        # --- Внешний вид, звук и анимация -------------------------------
        media_box = QGroupBox("Внешний вид, звук и анимация")
        media_form = QFormLayout(media_box)

        self.size_combo = QComboBox()
        for size in sorted(SIZE_NAMES):
            self.size_combo.addItem(f"{SIZE_NAMES[size]} — {size}px", size)
        idx = self.size_combo.findData(int(state.size))
        if idx >= 0:
            self.size_combo.setCurrentIndex(idx)
        media_form.addRow("Размер Капри:", self.size_combo)

        self.sound_enabled = QCheckBox("Звук")
        self.sound_enabled.setChecked(bool(state.sound_enabled))
        media_form.addRow(self.sound_enabled)

        self.animation_enabled = QCheckBox("Анимация")
        self.animation_enabled.setChecked(bool(state.animation_enabled))
        media_form.addRow(self.animation_enabled)

        layout.addWidget(media_box)

        # --- Голос -------------------------------------------------------
        voice_box = QGroupBox("Голос")
        voice_form = QFormLayout(voice_box)

        self.voice_enabled = QCheckBox("Голосовые команды")
        self.voice_enabled.setChecked(bool(state.voice_enabled))
        voice_form.addRow(self.voice_enabled)

        layout.addWidget(voice_box)

        # --- Колония ------------------------------------------------------
        colony_box = QGroupBox("Колония")
        colony_form = QFormLayout(colony_box)

        colony_hint = QLabel(
            "Капри может создать копии себя в папках вашего профиля — не в системных,"
            " не в заблокированных и не в синхронизируемых с облаком."
            " Копии не запускаются сами и не размножаются дальше."
        )
        colony_hint.setWordWrap(True)
        colony_hint.setStyleSheet("color: rgba(246,236,255,160); font-size: 11px;")
        colony_form.addRow(colony_hint)

        count = len(colony.members) if colony is not None else 0
        limit = colony.max_members if colony is not None else MAX_MEMBERS
        self._colony_limit = limit
        self.colony_label = QLabel()
        self.btn_recall = QPushButton("🧹 Собрать колонию")
        self.btn_recall.clicked.connect(lambda: self.action_requested.emit("colony_recall"))
        colony_form.addRow("Особей:", self.colony_label)
        colony_form.addRow(self.btn_recall)
        if colony is not None:
            # Счётчик живой: «Собрать колонию» можно нажать прямо отсюда.
            colony.changed.connect(self._sync_colony)
        self._sync_colony(count)

        layout.addWidget(colony_box)

        # --- Файлы -------------------------------------------------------
        self.file_settings = FileSettingsWidget(state)
        layout.addWidget(self.file_settings)

        # --- Инструменты / Действия -------------------------------------
        actions_box = QGroupBox("Инструменты")
        actions_row = QHBoxLayout(actions_box)

        btn_center = QPushButton("🎯 Вернуть на место")
        btn_center.clicked.connect(lambda: self.action_requested.emit("center"))
        actions_row.addWidget(btn_center)

        btn_workspace = QPushButton("📁 Рабочая папка")
        btn_workspace.clicked.connect(lambda: self.action_requested.emit("workspace"))
        actions_row.addWidget(btn_workspace)

        btn_meta = QPushButton("ℹ️ Метаданные окна")
        btn_meta.clicked.connect(lambda: self.action_requested.emit("metadata"))
        actions_row.addWidget(btn_meta)

        layout.addWidget(actions_box)

        # --- Кнопки диалога ---------------------------------------------
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Сохранить")
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn is not None:
            cancel_btn.setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self.setMinimumWidth(500)
        self.setMinimumHeight(580)

    def _sync_colony(self, count: int | None = None) -> None:
        """Счётчик копий в группе «Колония»."""
        if self.colony is not None:
            count = len(self.colony.members)
            if self.colony.sterile:
                self.colony_label.setText("Это копия: размножается только оригинал")
                self.btn_recall.setEnabled(False)
                return
        self.colony_label.setText(f"{count or 0} из {self._colony_limit}")
        self.btn_recall.setEnabled(bool(count) and self.colony is not None)

    def values(self) -> Dict[str, object]:
        """Снимок значений диалога; состояние пока не меняется."""
        selected_size = self.size_combo.currentData()
        return {
            "perch_enabled": bool(self.perch_enabled.isChecked()),
            "taskbar_fallback": bool(self.taskbar_fallback.isChecked()),
            "perch_ratio": self.perch_ratio.value() / 100.0,
            "sleep_threshold": float(self.sleep_threshold.value()),
            "lie_down_enabled": bool(self.lie_down_enabled.isChecked()),
            "chatter_enabled": bool(self.chatter_enabled.isChecked()),
            "events_enabled": bool(self.events_enabled.isChecked()),
            "system_reactions_enabled": bool(
                self.system_reactions_enabled.isChecked()
            ),
            "reminders_enabled": bool(self.reminders_enabled.isChecked()),
            "reminder_minutes": int(self.reminder_minutes.value()),
            "size": int(selected_size) if selected_size is not None else int(self.state.size),
            "sound_enabled": bool(self.sound_enabled.isChecked()),
            "animation_enabled": bool(self.animation_enabled.isChecked()),
            "voice_enabled": bool(self.voice_enabled.isChecked()),
            "file_blocked_paths": self.file_settings.blocked_paths(),
        }
