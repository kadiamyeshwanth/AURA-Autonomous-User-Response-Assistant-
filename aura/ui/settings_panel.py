from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QCheckBox, QComboBox, QPushButton, QFormLayout
)

from aura.config.settings import get_settings
from aura.voice.speech_to_text import PushToTalkRecognizer


class SettingsPanel(QWidget):
    """Floating window for AURA configuration."""

    def __init__(self, listener=None, parent=None) -> None:
        super().__init__(parent)
        self.settings = get_settings()
        self.listener = listener
        
        self.setWindowTitle("AURA Settings")
        self.setFixedSize(350, 250)
        
        # Make it a normal window (not always on top)
        self.setWindowFlags(Qt.WindowType.Window)
        
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        form = QFormLayout()
        
        # 1. Wake word toggle
        self.chk_wake_word = QCheckBox()
        self.chk_wake_word.setChecked(self.settings.get("wake_word_enabled", True))
        form.addRow("Enable Wake Word ('AURA'):", self.chk_wake_word)
        
        # 2. Dangerous confirmations
        self.chk_confirm = QCheckBox()
        self.chk_confirm.setChecked(self.settings.get("confirm_dangerous_actions", True))
        form.addRow("Confirm Dangerous Actions:", self.chk_confirm)
        
        # 3. Microphone selector
        self.cmb_mic = QComboBox()
        self._devices = PushToTalkRecognizer.input_devices()
        
        current_mic = self.settings.get("microphone_index")
        idx_to_select = -1
        
        for i, device in enumerate(self._devices):
            self.cmb_mic.addItem(device.name, device.index)
            if device.index == current_mic:
                idx_to_select = i
                
        if idx_to_select >= 0:
            self.cmb_mic.setCurrentIndex(idx_to_select)
        elif self._devices:
            # Try to select something with "mic" in it
            for i, device in enumerate(self._devices):
                if "mic" in device.name.lower():
                    self.cmb_mic.setCurrentIndex(i)
                    break
            if self.cmb_mic.currentIndex() < 0:
                self.cmb_mic.setCurrentIndex(0)
                    
        form.addRow("Microphone:", self.cmb_mic)
        
        layout.addLayout(form)
        
        # Buttons
        btn_layout = QHBoxLayout()
        btn_save = QPushButton("Save")
        btn_save.clicked.connect(self._save)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.hide)
        
        btn_layout.addStretch()
        btn_layout.addWidget(btn_save)
        btn_layout.addWidget(btn_cancel)
        
        layout.addStretch()
        layout.addLayout(btn_layout)

    def _save(self) -> None:
        self.settings.set("wake_word_enabled", self.chk_wake_word.isChecked())
        self.settings.set("confirm_dangerous_actions", self.chk_confirm.isChecked())
        
        if self.cmb_mic.currentIndex() >= 0:
            mic_idx = self.cmb_mic.currentData()
            self.settings.set("microphone_index", mic_idx)
            # If listener exists, we might need to tell it to restart its stream, 
            # but usually it pulls config on next listen
            
        self.hide()
