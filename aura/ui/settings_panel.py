from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from aura.config.settings import get_settings
from aura.utils import startup
from aura.voice.audio import AudioManager


class SettingsPanel(QWidget):
    """Every user-facing setting, grouped: voice, behaviour, models, Windows."""

    def __init__(self, listener=None, parent=None) -> None:
        super().__init__(parent)
        self.settings = get_settings()
        self.listener = listener

        self.setWindowTitle("AURA Settings")
        self.setMinimumWidth(440)
        self.setWindowFlags(Qt.WindowType.Window)
        self.setStyleSheet("""
            QWidget {
                background-color: #0D1117;
                color: #E2E8F0;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }
            QGroupBox {
                color: #00DCFF;
                border: 1px solid rgba(0, 220, 255, 50);
                border-radius: 8px;
                margin-top: 10px;
                padding-top: 10px;
                font-weight: bold;
                font-size: 9pt;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }
            QComboBox, QLineEdit, QSpinBox {
                background-color: #1A2030;
                color: #E2E8F0;
                border: 1px solid rgba(0, 220, 255, 60);
                border-radius: 6px;
                padding: 4px 8px;
                min-height: 22px;
            }
            QComboBox:focus, QLineEdit:focus, QSpinBox:focus {
                border: 1px solid rgba(0, 220, 255, 180);
            }
            QComboBox::drop-down { border: none; }
            QComboBox QAbstractItemView {
                background-color: #1A2030;
                color: #E2E8F0;
                selection-background-color: rgba(0, 180, 220, 120);
            }
            QCheckBox { color: #CBD5E1; spacing: 8px; }
            QCheckBox::indicator {
                width: 15px; height: 15px;
                border-radius: 4px;
                border: 1px solid rgba(0, 220, 255, 100);
                background: #1A2030;
            }
            QCheckBox::indicator:checked {
                background: rgba(0, 200, 255, 180);
            }
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(0, 160, 200, 180), stop:1 rgba(0, 80, 140, 180));
                color: white;
                border: 1px solid rgba(0, 220, 255, 120);
                border-radius: 8px;
                padding: 5px 18px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(0, 200, 240, 210), stop:1 rgba(0, 110, 180, 210));
            }
            QPushButton:pressed { background: rgba(0, 60, 110, 200); }
            QLabel { color: #94A3B8; background: transparent; }
            QScrollBar:vertical {
                background: #0D1117; width: 8px; border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: rgba(0, 220, 255, 80); border-radius: 4px;
            }
        """)

        self._init_ui()

    # ------------------------------------------------------------------ #
    # UI                                                                   #
    # ------------------------------------------------------------------ #

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)

        # ---- Voice ------------------------------------------------------
        voice = QGroupBox("Voice")
        form = QFormLayout(voice)

        self.cmb_mic = QComboBox()
        self._devices = AudioManager.input_devices()
        current_mic = self.settings.get("microphone_index")
        for device in self._devices:
            self.cmb_mic.addItem(device.name, device.index)
            if device.index == current_mic:
                self.cmb_mic.setCurrentIndex(self.cmb_mic.count() - 1)
        if self.cmb_mic.currentIndex() < 0 and self._devices:
            self.cmb_mic.setCurrentIndex(0)
        form.addRow("Microphone:", self.cmb_mic)

        self.chk_wake_word = QCheckBox()
        self.chk_wake_word.setChecked(bool(self.settings.get("wake_word_enabled", True)))
        form.addRow("Listen for “AURA”:", self.chk_wake_word)

        self.spn_follow_up = QSpinBox()
        self.spn_follow_up.setRange(0, 30)
        self.spn_follow_up.setSuffix(" s")
        self.spn_follow_up.setValue(int(self.settings.get("follow_up_seconds", 5) or 0))
        self.spn_follow_up.setToolTip("After a reply, keep listening this long without the wake word (0 = off)")
        form.addRow("Follow-up window:", self.spn_follow_up)

        self.txt_ack = QLineEdit(str(self.settings.get("wake_ack", "Yes?")))
        self.txt_ack.setPlaceholderText("What AURA says after the wake word (blank for nothing)")
        form.addRow("Acknowledgement:", self.txt_ack)

        self.cmb_stt = QComboBox()
        for label, value in (("Automatic (Whisper → Vosk → Google)", "auto"), ("Whisper (offline)", "whisper"),
                             ("Vosk (offline, lighter)", "vosk"), ("Google (online)", "google")):
            self.cmb_stt.addItem(label, value)
        self._select(self.cmb_stt, self.settings.get("stt_engine", "auto"))
        form.addRow("Speech recognition:", self.cmb_stt)

        self.cmb_voice = QComboBox()
        self.cmb_voice.addItem("Default Windows voice", "default")
        for name in self._voice_names():
            self.cmb_voice.addItem(name, name.lower())
        self._select(self.cmb_voice, str(self.settings.get("tts_voice", "default")).lower(), contains=True)
        form.addRow("AURA's voice:", self.cmb_voice)

        self.spn_rate = QSpinBox()
        self.spn_rate.setRange(-10, 10)
        self.spn_rate.setValue(int(self.settings.get("tts_rate", 0) or 0))
        form.addRow("Speaking rate:", self.spn_rate)
        layout.addWidget(voice)

        # ---- Avatar -----------------------------------------------------
        avatar = QGroupBox("Avatar")
        form = QFormLayout(avatar)
        self.cmb_avatar = QComboBox()
        self.cmb_avatar.addItem("Anime character (Live2D)", "live2d")
        self.cmb_avatar.addItem("Orb", "orb")
        self.cmb_avatar.addItem("J.A.R.V.I.S HUD", "jarvis")
        self._select(self.cmb_avatar, str(self.settings.get("avatar_style", "live2d")))
        form.addRow("Style:", self.cmb_avatar)
        self.cmb_character = QComboBox()
        for name in ("Haru", "Hiyori", "Mao", "Natori"):
            self.cmb_character.addItem(name, name)
        self._select(self.cmb_character, str(self.settings.get("avatar_model", "Haru")))
        form.addRow("Character:", self.cmb_character)
        self.spn_zoom = QSpinBox()
        self.spn_zoom.setRange(10, 40)
        self.spn_zoom.setSuffix(" /10")
        self.spn_zoom.setValue(int(float(self.settings.get("avatar_zoom", 2.5)) * 10))
        self.spn_zoom.setToolTip("Framing: 10 = full body, 25 = bust, 40 = face")
        form.addRow("Zoom:", self.spn_zoom)
        self.lbl_avatar_note = QLabel("Changes to the avatar apply after restarting AURA. "
                                      "Characters download on first use (a few MB).")
        self.lbl_avatar_note.setWordWrap(True)
        form.addRow("", self.lbl_avatar_note)
        layout.addWidget(avatar)

        # ---- Behaviour --------------------------------------------------
        behaviour = QGroupBox("Behaviour")
        form = QFormLayout(behaviour)
        self.chk_confirm = QCheckBox("Ask before closing apps, creating files, running git")
        self.chk_confirm.setChecked(bool(self.settings.get("confirm_dangerous_actions", True)))
        form.addRow("Confirmations:", self.chk_confirm)
        self.chk_greeting = QCheckBox("Say hello when AURA starts")
        self.chk_greeting.setChecked(bool(self.settings.get("startup_greeting", True)))
        form.addRow("Greeting:", self.chk_greeting)
        self.chk_briefing = QCheckBox("Then give a daily briefing (date, weather, battery, tasks)")
        self.chk_briefing.setChecked(bool(self.settings.get("startup_briefing", False)))
        form.addRow("Briefing:", self.chk_briefing)
        self.txt_city = QLineEdit(str(self.settings.get("weather_city", "")))
        self.txt_city.setPlaceholderText("City for the weather, e.g. Hyderabad")
        form.addRow("City:", self.txt_city)
        self.txt_calendar = QLineEdit(str(self.settings.get("calendar_ics", "")))
        self.txt_calendar.setPlaceholderText("Private iCal link (Google/Outlook/iCloud) or an .ics file")
        form.addRow("Calendar:", self.txt_calendar)
        self.chk_llm = QCheckBox("Use the local model (Ollama) for phrasings the parser can't place")
        self.chk_llm.setChecked(bool(self.settings.get("llm_intent_enabled", True)))
        form.addRow("Understanding:", self.chk_llm)
        self.txt_model = QLineEdit(str(self.settings.get("ollama_model", "gemma3")))
        form.addRow("Ollama model:", self.txt_model)
        self.txt_notes = QLineEdit("; ".join(str(r) for r in (self.settings.get("notes_roots") or [])))
        self.txt_notes.setPlaceholderText("Folders for \"search my notes\", separated by ;")
        form.addRow("Notes folders:", self.txt_notes)
        self.chk_api = QCheckBox("Local HTTP API on port 8765 for scripts and phone control (token in config.json)")
        self.chk_api.setChecked(bool(self.settings.get("api_enabled", False)))
        form.addRow("API:", self.chk_api)
        self.chk_screen = QCheckBox("Answer \"what's this error?\" from a screenshot (local model only)")
        self.chk_screen.setChecked(bool(self.settings.get("screen_awareness_enabled", True)))
        form.addRow("Screen awareness:", self.chk_screen)
        layout.addWidget(behaviour)

        # ---- Windows ----------------------------------------------------
        windows = QGroupBox("Windows")
        form = QFormLayout(windows)
        self.chk_startup = QCheckBox("Start AURA when Windows starts")
        self.chk_startup.setChecked(startup.is_registered())
        form.addRow("Startup:", self.chk_startup)
        self.chk_debug = QCheckBox("Verbose log (for reporting problems)")
        self.chk_debug.setChecked(bool(self.settings.get("debug_mode", False)))
        form.addRow("Debug:", self.chk_debug)
        layout.addWidget(windows)

        # ---- Buttons ----------------------------------------------------
        buttons = QHBoxLayout()
        btn_save = QPushButton("Save")
        btn_save.clicked.connect(self._save)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.hide)
        buttons.addStretch()
        buttons.addWidget(btn_save)
        buttons.addWidget(btn_cancel)
        layout.addStretch()
        layout.addLayout(buttons)

    @staticmethod
    def _voice_names() -> list[str]:
        try:
            from aura.voice.text_to_speech import SapiSynthesizer

            return SapiSynthesizer().voice_names
        except Exception:
            return []

    @staticmethod
    def _select(combo: QComboBox, value: str, *, contains: bool = False) -> None:
        for index in range(combo.count()):
            data = str(combo.itemData(index))
            if data == value or (contains and value != "default" and value in data):
                combo.setCurrentIndex(index)
                return

    # ------------------------------------------------------------------ #
    # Save                                                                 #
    # ------------------------------------------------------------------ #

    def _save(self) -> None:
        s = self.settings
        mic_index = self.cmb_mic.currentData()
        mic_changed = mic_index is not None and mic_index != s.get("microphone_index")
        if mic_index is not None:
            s.set("microphone_index", mic_index)
        s.set("avatar_style", self.cmb_avatar.currentData())
        s.set("avatar_model", self.cmb_character.currentData())
        zoom = self.spn_zoom.value() / 10
        s.set("avatar_zoom", zoom)
        s.set("avatar_offset_y", round(-0.6 * (zoom - 1.0), 2))  # keep the head in frame as zoom changes
        s.set("wake_word_enabled", self.chk_wake_word.isChecked())
        s.set("wake_ack", self.txt_ack.text().strip())
        s.set("follow_up_seconds", self.spn_follow_up.value())
        s.set("stt_engine", self.cmb_stt.currentData())
        s.set("tts_voice", self.cmb_voice.currentData())
        s.set("tts_rate", self.spn_rate.value())
        s.set("confirm_dangerous_actions", self.chk_confirm.isChecked())
        s.set("startup_greeting", self.chk_greeting.isChecked())
        s.set("startup_briefing", self.chk_briefing.isChecked())
        s.set("weather_city", self.txt_city.text().strip())
        s.set("calendar_ics", self.txt_calendar.text().strip())
        s.set("llm_intent_enabled", self.chk_llm.isChecked())
        s.set("ollama_model", self.txt_model.text().strip() or "gemma3")
        s.set("screen_awareness_enabled", self.chk_screen.isChecked())
        s.set("notes_roots", [part.strip() for part in self.txt_notes.text().split(";") if part.strip()])
        s.set("api_enabled", self.chk_api.isChecked())
        s.set("debug_mode", self.chk_debug.isChecked())

        if self.chk_startup.isChecked() != startup.is_registered():
            startup.register_startup() if self.chk_startup.isChecked() else startup.unregister_startup()

        if mic_changed and self.listener is not None:
            self.listener.restart_audio()
        self.hide()
