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

from tars.ui import style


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

    def add(self, who: str, text: str) -> QLabel:
        """Add a message; returns its label so a streamed reply can grow in place."""
        tars = who == "tars"
        entry = QWidget()
        col = QVBoxLayout(entry)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        label = QLabel("TARS" if tars else "YOU")
        label.setProperty("role", "caps")
        msg = QLabel()
        msg.setWordWrap(True)
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        msg.setOpenExternalLinks(True)
        msg.setStyleSheet(f"color: {style.TEXT if tars else '#A9B6C0'}; font-size: 10pt;")
        align = Qt.AlignmentFlag.AlignLeft if tars else Qt.AlignmentFlag.AlignRight
        label.setAlignment(align)
        msg.setAlignment(align)
        col.addWidget(label)
        col.addWidget(msg)
        self.update_text(msg, text, markdown=tars)
        self._append(entry)
        return msg

    def update_text(self, msg: QLabel, text: str, *, markdown: bool = True) -> None:
        msg.setTextFormat(Qt.TextFormat.MarkdownText if markdown else Qt.TextFormat.PlainText)
        msg.setText(text)
        self._scroll_down()

    def note(self, text: str) -> None:
        """A small activity line (a tool that ran)."""
        line = QLabel(text)
        line.setWordWrap(True)
        line.setStyleSheet(f"color: {style.DIM}; font-family: {style.MONO}; font-size: 8pt;")
        self._append(line)

    def clear(self) -> None:
        while self._list.count() > 1:
            old = self._list.takeAt(1).widget()
            if old:
                old.deleteLater()

    def _append(self, widget: QWidget) -> None:
        self._list.insertWidget(self._list.count(), widget)
        while self._list.count() > 121:            # keep the last 120 entries
            old = self._list.takeAt(1).widget()
            if old:
                old.deleteLater()
        self._scroll_down()

    def _scroll_down(self) -> None:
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
    """Personality, voice, brain, memory and stage controls. Every change applies immediately."""

    personality_changed = Signal()
    voice_changed = Signal()
    stage_changed = Signal()
    test_voice = Signal()
    stage_action = Signal(str)     # "walk", "back", "wheel", "camera"
    open_settings = Signal()
    forget_memory = Signal(str)
    clear_conversation = Signal()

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

        # ---- personality ----
        col.addWidget(self._heading("PERSONALITY"))
        self.dials: dict[str, _Dial] = {}
        tips = {
            "humor": "Share of replies with a dry joke. 75% is the factory setting.",
            "sarcasm": "Dry sarcasm. Kept good-natured.",
            "honesty": "How blunt the answers are. Never permission to make things up.",
            "professionalism": "Reins in jokes and sarcasm; keeps it mission-focused.",
        }
        for trait in ("humor", "sarcasm", "honesty", "professionalism"):
            dial = _Dial(trait, int(settings.get(trait, 50)), tips[trait])
            dial.changed.connect(lambda v, t=trait: self._set(t, v, self.personality_changed))
            self.dials[trait] = dial
            col.addWidget(dial)
        self.length = self._combo(col, "DETAIL", "response_length",
                                  (("Short", "brief"), ("Balanced", "balanced"), ("Detailed", "detailed")),
                                  self.personality_changed)
        self.formality = self._combo(col, "FORMALITY", "formality",
                                     (("Casual", "casual"), ("Balanced", "balanced"), ("Professional", "professional")),
                                     self.personality_changed)

        # ---- voice ----
        col.addWidget(self._heading("VOICE"))
        self.engine = self._combo(col, "ENGINE", "tts_engine",
                                  (("Neural (Kokoro)", "kokoro"), ("Windows voices", "sapi")), self.voice_changed)
        self.pitch = _Dial("pitch", int(settings.get("voice_pitch", -2)), "Lower is deeper.", -10, 10, "")
        self.character = _Dial("mechanical", int(settings.get("voice_character", 35)),
                               "How much robotic processing is applied to the voice.")
        self.rate = _Dial("pace", int(settings.get("tts_rate", -1)), "Speaking rate.", -10, 10, "")
        for key, dial in (("voice_pitch", self.pitch), ("voice_character", self.character), ("tts_rate", self.rate)):
            dial.changed.connect(lambda v, k=key: self._set(k, v, self.voice_changed))
            col.addWidget(dial)
        for key, text, tip in (("barge_in", "Interrupt by saying “TARS”",
                                "While TARS talks, the wake word stops it and listens. Best with headphones."),
                               ("continuous_conversation", "Continuous conversation",
                                "Keep listening after every reply until you go quiet.")):
            box = QCheckBox(text)
            box.setToolTip(tip)
            box.setChecked(bool(settings.get(key, key == "barge_in")))
            box.toggled.connect(lambda v, k=key: self._set(k, v, self.voice_changed))
            col.addWidget(box)
            if key == "continuous_conversation":
                self.continuous = box
        test = QPushButton("Test voice")
        test.clicked.connect(self.test_voice.emit)
        col.addWidget(test)

        # ---- brain ----
        col.addWidget(self._heading("BRAIN"))
        self.brain_status = QLabel("—")
        self.brain_status.setWordWrap(True)
        self.brain_status.setStyleSheet(f"color: {style.DIM}; font-family: {style.MONO}; font-size: 8pt;")
        col.addWidget(self.brain_status)
        clear = QPushButton("Clear conversation")
        clear.setToolTip("Forget this conversation's history (saved memories stay).")
        clear.clicked.connect(self.clear_conversation.emit)
        col.addWidget(clear)

        # ---- memory ----
        col.addWidget(self._heading("MEMORY"))
        mem_on = QCheckBox("Remember things about me")
        mem_on.setChecked(bool(settings.get("memory_enabled", True)))
        mem_on.toggled.connect(lambda v: self._set("memory_enabled", v, self.personality_changed))
        col.addWidget(mem_on)
        self._memory_box = QVBoxLayout()
        self._memory_box.setSpacing(4)
        col.addLayout(self._memory_box)

        # ---- stage ----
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

    def _combo(self, col, caption: str, key: str, options, signal) -> QComboBox:
        row = QHBoxLayout()
        lbl = QLabel(caption)
        lbl.setProperty("role", "caps")
        combo = QComboBox()
        for text, value in options:
            combo.addItem(text, value)
        combo.setCurrentIndex(max(0, combo.findData(self.settings.get(key, options[0][1]))))
        combo.currentIndexChanged.connect(lambda _i: self._set(key, combo.currentData(), signal))
        row.addWidget(lbl)
        row.addStretch()
        row.addWidget(combo)
        col.addLayout(row)
        return combo

    def _set(self, key: str, value, signal) -> None:
        self.settings.set(key, value)
        signal.emit()

    def refresh(self) -> None:
        """Pick up changes made by voice ("set humor to 40", "be more formal")."""
        for trait, dial in self.dials.items():
            dial.set_value(int(self.settings.get(trait, 50)))
        for combo, key in ((self.length, "response_length"), (self.formality, "formality")):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(self.settings.get(key))))
            combo.blockSignals(False)
        self.continuous.blockSignals(True)
        self.continuous.setChecked(bool(self.settings.get("continuous_conversation", False)))
        self.continuous.blockSignals(False)

    def set_brain_status(self, rows: list[dict]) -> None:
        lines = []
        for r in rows:
            mark = "●" if r["configured"] and not r["error"] and not r["cooling"] else "○"
            line = f"{mark} {r['label']}: {r['model']}"
            if r["error"]:
                line += f" — {r['error']}"
            lines.append(line)
        self.brain_status.setText("\n".join(lines) or "No providers configured.")

    def set_memories(self, items: dict[str, str]) -> None:
        while self._memory_box.count():
            w = self._memory_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        if not items:
            empty = QLabel("Nothing saved yet. Tell TARS something worth remembering.")
            empty.setWordWrap(True)
            empty.setProperty("role", "dim")
            self._memory_box.addWidget(empty)
            return
        for key, value in items.items():
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            text = QLabel(value)
            text.setWordWrap(True)
            text.setToolTip(key)
            text.setStyleSheet("font-size: 8.5pt;")
            forget = QPushButton("✕")
            forget.setProperty("role", "icon")
            forget.setFixedWidth(28)
            forget.setToolTip(f"Forget '{key}'")
            forget.clicked.connect(lambda _c=False, k=key: self.forget_memory.emit(k))
            line.addWidget(text, 1)
            line.addWidget(forget)
            self._memory_box.addWidget(row)
