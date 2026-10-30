from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QLabel,
    QPushButton, QVBoxLayout,
)

from aura.config.settings import get_settings
from aura.voice.audio import AudioManager


_DARK_STYLE = """
QDialog {
    background-color: #0D1117;
    color: #E2E8F0;
}
QLabel { color: #E2E8F0; background: transparent; }
QComboBox {
    background-color: #1A2030;
    color: #E2E8F0;
    border: 1px solid rgba(0, 220, 255, 80);
    border-radius: 6px;
    padding: 5px 8px;
    min-height: 24px;
}
QComboBox::drop-down { border: none; }
QComboBox QAbstractItemView {
    background-color: #1A2030;
    color: #E2E8F0;
    selection-background-color: rgba(0, 180, 220, 120);
}
QCheckBox { color: #CBD5E1; spacing: 8px; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border-radius: 4px;
    border: 1px solid rgba(0, 220, 255, 120);
    background: #1A2030;
}
QCheckBox::indicator:checked {
    background: rgba(0, 200, 255, 200);
    border: 1px solid rgba(0, 220, 255, 200);
}
"""


class FirstRunDialog(QDialog):
    """Shown once, before the avatar appears: microphone, wake word, and what to expect.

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
        self.setStyleSheet(_DARK_STYLE)

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(32, 28, 32, 28)

        # ── Header ────────────────────────────────────────────────────
        lbl_title = QLabel("J.A.R.V.I.S — AURA", self)
        lbl_title.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        lbl_title.setStyleSheet("color: #00DCFF; letter-spacing: 2px;")
        lbl_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(lbl_title)

        lbl_sub = QLabel("Autonomous User Response Assistant", self)
        lbl_sub.setFont(QFont("Segoe UI", 9))
        lbl_sub.setStyleSheet("color: #475569; letter-spacing: 1px;")
        lbl_sub.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(lbl_sub)

        # ── Intro ─────────────────────────────────────────────────────
        intro = QLabel(
            "Good day. I am <b style='color:#00DCFF;'>AURA</b>, your desktop assistant.<br>"
            "Say <b style='color:#00DCFF;'>\"AURA\"</b>, pause, then give your command — "
            "or click the <b>Listen</b> button to speak directly.<br><br>"
            "<span style='color:#475569;'>On first use, two offline speech models (~190 MB) will be "
            "downloaded to your user folder. After that, all audio stays on this machine.</span>"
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
        lbl_mic.setStyleSheet("color: #94A3B8;")
        form.addRow(lbl_mic, self.cmb_mic)

        self.chk_wake = QCheckBox("Listen for the wake word \"AURA\" (offline, nothing uploaded)")
        self.chk_wake.setChecked(bool(self.settings.get("wake_word_enabled", True)))
        form.addRow("", self.chk_wake)

        self.chk_startup = QCheckBox("Start AURA when Windows starts")
        self.chk_startup.setChecked(False)
        form.addRow("", self.chk_startup)
        layout.addLayout(form)

        # ── Button ────────────────────────────────────────────────────
        btn_go = QPushButton("  Engage")
        btn_go.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_go.setFixedHeight(42)
        btn_go.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(0, 180, 220, 200), stop:1 rgba(0, 90, 150, 200));
                color: white;
                border: 1px solid rgba(0, 220, 255, 150);
                border-radius: 10px;
                padding: 6px 20px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(0, 210, 255, 230), stop:1 rgba(0, 120, 200, 230));
                border: 1px solid rgba(0, 240, 255, 200);
            }
            QPushButton:pressed {
                background: rgba(0, 80, 130, 200);
            }
        """)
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
