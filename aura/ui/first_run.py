from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout,
)

from aura.config.settings import get_settings
from aura.voice.audio import AudioManager


class FirstRunDialog(QDialog):
    """Shown once, before the avatar appears: microphone, wake word, and what to expect.

    Everything here can be changed later from Tray → Settings. The dialog is
    deliberately short — three decisions and an honest note about the
    one-time model download and what stays on the machine.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.settings = get_settings()
        self.setWindowTitle("Welcome to AURA")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "<b>AURA</b> is a voice assistant that lives on your desktop.<br>"
            "Say <b>“AURA”</b>, wait for <i>“Yes?”</i>, then give a command — or click the "
            "🎤 Start button on the avatar to speak without the wake word.<br><br>"
            "On first use AURA downloads two speech models (about 190 MB) into your user folder. "
            "After that, listening and speaking happen entirely on this computer."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.cmb_mic = QComboBox()
        devices = AudioManager.input_devices()
        default_index = AudioManager.resolve_input_device(self.settings.get("microphone_index"))
        for device in devices:
            self.cmb_mic.addItem(device.name, device.index)
            if device.index == default_index:
                self.cmb_mic.setCurrentIndex(self.cmb_mic.count() - 1)
        if not devices:
            self.cmb_mic.addItem("No microphone found — you can still type commands", None)
        form.addRow("Microphone:", self.cmb_mic)

        self.chk_wake = QCheckBox("Listen for the wake word “AURA” (offline, nothing is uploaded)")
        self.chk_wake.setChecked(bool(self.settings.get("wake_word_enabled", True)))
        form.addRow("", self.chk_wake)

        self.chk_startup = QCheckBox("Start AURA when Windows starts")
        self.chk_startup.setChecked(False)
        form.addRow("", self.chk_startup)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Let's go")
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    def accept(self) -> None:
        if self.cmb_mic.currentData() is not None:
            self.settings.set("microphone_index", self.cmb_mic.currentData())
        self.settings.set("wake_word_enabled", self.chk_wake.isChecked())
        if self.chk_startup.isChecked():
            from aura.utils import startup

            startup.register_startup()
        self.settings.set("first_run_done", True)
        super().accept()
