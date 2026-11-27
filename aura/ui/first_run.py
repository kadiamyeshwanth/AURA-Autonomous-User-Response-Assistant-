from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QLabel,
    QPushButton, QVBoxLayout,
)

from aura.config.settings import get_settings
from aura.ui import style
from aura.voice.audio import AudioManager


class FirstRunDialog(QDialog):
    """Shown once, before TARS appears: microphone, wake word, and what to expect.

    Everything here can be changed later from Tray → Settings. The dialog is
    deliberately short — three decisions and an honest note about the
    one-time model download and what stays on the machine.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.settings = get_settings()
        self.setWindowTitle("AURA — Initial Setup")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setMinimumWidth(500)
        self.setStyleSheet(style.SHEET)

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(32, 28, 32, 28)

        # ── Header ────────────────────────────────────────────────────
        lbl_title = QLabel("AURA", self)
        lbl_title.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        lbl_title.setStyleSheet(f"color: {style.TEXT}; font-family: {style.MONO}; letter-spacing: 10px;")
        lbl_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(lbl_title)

        lbl_sub = QLabel("TARS-CLASS ASSISTANT", self)
        lbl_sub.setFont(QFont("Segoe UI", 9))
        lbl_sub.setProperty("role", "caps")
        lbl_sub.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(lbl_sub)

        # ── Intro ─────────────────────────────────────────────────────
        intro = QLabel(
            "AURA online. Say <b>\"AURA\"</b>, pause, then give the command. Or click TARS, "
            "or press <b>Ctrl+Space</b>, and just talk. Humor is set to 75 percent; "
            "say \"set humor to 40 percent\" if that's too much.<br><br>"
            f"<span style='color:{style.DIM};'>On first use, two offline speech models (~190 MB) are "
            "downloaded to your user folder. After that, audio stays on this machine.</span>"
        )
        intro.setWordWrap(True)
        intro.setFont(QFont("Segoe UI", 9))
        layout.addWidget(intro)

        # ── Form ──────────────────────────────────────────────────────
        form = QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.cmb_mic = QComboBox()
        devices = AudioManager.input_devices()
        default_index = AudioManager.resolve_input_device(self.settings.get("microphone_index"))
        for device in devices:
            self.cmb_mic.addItem(device.name, device.index)
            if device.index == default_index:
                self.cmb_mic.setCurrentIndex(self.cmb_mic.count() - 1)
        if not devices:
            self.cmb_mic.addItem("No microphone found — you can still type commands", None)

        lbl_mic = QLabel("Microphone:")
        lbl_mic.setProperty("role", "dim")
        form.addRow(lbl_mic, self.cmb_mic)

        self.chk_wake = QCheckBox("Listen for the wake word \"AURA\" (offline, nothing uploaded)")
        self.chk_wake.setChecked(bool(self.settings.get("wake_word_enabled", True)))
        form.addRow("", self.chk_wake)

        self.chk_startup = QCheckBox("Start AURA when Windows starts")
        self.chk_startup.setChecked(False)
        form.addRow("", self.chk_startup)
        layout.addLayout(form)

        # ── Button ────────────────────────────────────────────────────
        btn_go = QPushButton("Engage")
        btn_go.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_go.setFixedHeight(42)
        btn_go.clicked.connect(self.accept)
        layout.addWidget(btn_go)

    def accept(self) -> None:
        if self.cmb_mic.currentData() is not None:
            self.settings.set("microphone_index", self.cmb_mic.currentData())
        self.settings.set("wake_word_enabled", self.chk_wake.isChecked())
        if self.chk_startup.isChecked():
            from aura.utils import startup

            startup.register_startup()
        self.settings.set("first_run_done", True)
        super().accept()
