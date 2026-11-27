"""HUD pieces laid over the TARS stage: voice meter, transcript, control drawer."""
from __future__ import annotations

import math
from collections import deque

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider,
    QVBoxLayout, QWidget,
)

from aura.ui import style


class Glass(QFrame):
    """A dark translucent panel with a hairline border."""

    def __init__(self, parent=None, radius: int = 8) -> None:
        super().__init__(parent)
        self._radius = radius
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self._radius, self._radius)
        p.fillPath(path, QColor(12, 14, 17, 200))
        p.setPen(QColor(160, 180, 195, 38))
        p.drawPath(path)


class VoiceMeter(QWidget):
    """Symmetric bars: the microphone while listening, TARS's voice while speaking."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(34)
        self._levels: deque[float] = deque([0.0] * 40, maxlen=40)
        self._level = 0.0
        self._color = QColor(style.STATE_COLORS["idle"])
        self._t = 0.0
        timer = QTimer(self)
        timer.timeout.connect(self._tick)
        timer.start(33)

    def set_level(self, level: float) -> None:
        self._level = max(self._level * 0.6, max(0.0, min(1.0, level)))

    def set_state(self, state: str) -> None:
        self._color = QColor(style.STATE_COLORS.get(state, style.STATE_COLORS["idle"]))

    def _tick(self) -> None:
        self._t += 0.033
        idle = 0.04 + 0.03 * (math.sin(self._t * 2.0) + 1) / 2
        self._levels.append(max(idle, self._level))
        self._level *= 0.82
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n = len(self._levels)
        w, h = self.width(), self.height()
        bar = w / (n * 1.6)
        for k in range(n):
            x = w / 2 + (k - n / 2) * bar * 1.6
            # Newest sample in the middle, older ones ripple outwards on both sides.
            level = self._levels[max(0, n - 1 - int(abs(k - (n - 1) / 2) * 2))]
            bh = max(2.0, level * (h - 4))
            c = QColor(self._color)
            c.setAlpha(int(90 + 165 * min(1.0, level * 1.5)))
            p.fillRect(QRectF(x, (h - bh) / 2, bar, bh), c)


class Transcript(Glass):
    """The conversation, newest at the bottom."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 6, 12)
        title = QLabel("CONVERSATION")
        title.setProperty("role", "caps")
        layout.addWidget(title)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self._list = QVBoxLayout(body)
        self._list.setContentsMargins(0, 6, 8, 0)
        self._list.setSpacing(10)
        self._list.addStretch()
        self._scroll.setWidget(body)
        layout.addWidget(self._scroll)

    def add(self, who: str, text: str) -> None:
        tars = who == "aura"
        entry = QWidget()
        col = QVBoxLayout(entry)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        label = QLabel("TARS" if tars else "YOU")
        label.setProperty("role", "caps")
        msg = QLabel(text)
        msg.setWordWrap(True)
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        msg.setStyleSheet(f"color: {style.TEXT if tars else '#A9B6C0'}; font-size: 10pt;")
        align = Qt.AlignmentFlag.AlignLeft if tars else Qt.AlignmentFlag.AlignRight
        label.setAlignment(align)
        msg.setAlignment(align)
        col.addWidget(label)
        col.addWidget(msg)
        self._list.insertWidget(self._list.count(), entry)
        while self._list.count() > 81:            # keep the last 80 lines
            old = self._list.takeAt(1).widget()
            if old:
                old.deleteLater()
        QTimer.singleShot(30, lambda: self._scroll.verticalScrollBar().setValue(self._scroll.verticalScrollBar().maximum()))


class _Dial(QWidget):
    """Labelled 0..100 slider with a live percentage."""

    changed = Signal(int)

    def __init__(self, name: str, value: int, tip: str, lo: int = 0, hi: int = 100, suffix: str = "%") -> None:
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(2)
        label = QLabel(name.upper())
        label.setProperty("role", "caps")
        self._value = QLabel()
        self._value.setStyleSheet(f"font-family: {style.MONO}; color: {style.TEXT};")
        self._suffix = suffix
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi)
        self.slider.setValue(value)
        self.slider.setToolTip(tip)
        grid.addWidget(label, 0, 0)
        grid.addWidget(self._value, 0, 1, Qt.AlignmentFlag.AlignRight)
        grid.addWidget(self.slider, 1, 0, 1, 2)
        self.slider.valueChanged.connect(self._on_change)
        self._on_change(value, emit=False)

    def _on_change(self, value: int, emit: bool = True) -> None:
        self._value.setText(f"{value}{self._suffix}")
        if emit:
            self.changed.emit(value)

    def set_value(self, value: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self._on_change(value, emit=False)


class ControlDrawer(Glass):
    """Personality, voice and stage controls. Every change applies immediately."""

    personality_changed = Signal()
    voice_changed = Signal()
    stage_changed = Signal()
    test_voice = Signal()
    stage_action = Signal(str)     # "walk", "back", "wheel", "camera"
    open_settings = Signal()

    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 10, 14)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(12)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        col.addWidget(self._heading("PERSONALITY"))
        self.dials: dict[str, _Dial] = {}
        tips = {
            "humor": "How often TARS jokes. 75% is the factory setting.",
            "sarcasm": "Dry sarcasm. Kept good-natured.",
            "honesty": "How blunt the answers are. Never permission to make things up.",
            "professionalism": "Reins in jokes and sarcasm; keeps it mission-focused.",
        }
        for trait in ("humor", "sarcasm", "honesty", "professionalism"):
            dial = _Dial(trait, int(settings.get(trait, 50)), tips[trait])
            dial.changed.connect(lambda v, t=trait: self._set(t, v, self.personality_changed))
            self.dials[trait] = dial
            col.addWidget(dial)
        row = QHBoxLayout()
        lbl = QLabel("RESPONSES")
        lbl.setProperty("role", "caps")
        self.length = QComboBox()
        for value in ("brief", "balanced", "detailed"):
            self.length.addItem(value.capitalize(), value)
        self.length.setCurrentIndex(max(0, self.length.findData(settings.get("response_length", "brief"))))
        self.length.currentIndexChanged.connect(
            lambda _i: self._set("response_length", self.length.currentData(), self.personality_changed))
        row.addWidget(lbl)
        row.addStretch()
        row.addWidget(self.length)
        col.addLayout(row)

        col.addWidget(self._heading("VOICE"))
        self.pitch = _Dial("pitch", int(settings.get("voice_pitch", -4)), "Lower is deeper.", -10, 10, "")
        self.character = _Dial("mechanical", int(settings.get("voice_character", 45)),
                               "How much robotic processing is applied to the voice.")
        self.rate = _Dial("pace", int(settings.get("tts_rate", -1)), "Speaking rate.", -10, 10, "")
        for key, dial in (("voice_pitch", self.pitch), ("voice_character", self.character), ("tts_rate", self.rate)):
            dial.changed.connect(lambda v, k=key: self._set(k, v, self.voice_changed))
            col.addWidget(dial)
        test = QPushButton("Test voice")
        test.clicked.connect(self.test_voice.emit)
        col.addWidget(test)

        col.addWidget(self._heading("STAGE"))
        for key, text in (("stage_auto_orbit", "Cinematic camera drift"), ("stage_reflections", "Floor reflections"),
                          ("stage_floor_grid", "Deck plating")):
            box = QCheckBox(text)
            box.setChecked(bool(settings.get(key, True)))
            box.toggled.connect(lambda v, k=key: self._set(k, v, self.stage_changed))
            col.addWidget(box)
        grid = QGridLayout()
        for n, (action, text) in enumerate((("walk", "Walk forward"), ("back", "Step back"),
                                            ("wheel", "Wheel mode"), ("camera", "Reset camera"))):
            button = QPushButton(text)
            button.clicked.connect(lambda _c=False, a=action: self.stage_action.emit(a))
            grid.addWidget(button, n // 2, n % 2)
        col.addLayout(grid)

        col.addStretch()
        more = QPushButton("All settings…")
        more.clicked.connect(self.open_settings.emit)
        col.addWidget(more)

    @staticmethod
    def _heading(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet(f"color: {style.ACCENT}; font-family: {style.MONO}; font-size: 8pt; letter-spacing: 3px;")
        return label

    def _set(self, key: str, value, signal) -> None:
        self.settings.set(key, value)
        signal.emit()

    def refresh(self) -> None:
        """Pick up changes made by voice ("set humor to 40")."""
        for trait, dial in self.dials.items():
            dial.set_value(int(self.settings.get(trait, 50)))
        self.length.blockSignals(True)
        self.length.setCurrentIndex(max(0, self.length.findData(self.settings.get("response_length", "brief"))))
        self.length.blockSignals(False)
