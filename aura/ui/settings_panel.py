from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from aura.config.settings import get_settings
from aura.ui import style
from aura.utils import startup
from aura.voice.audio import AudioManager


class SettingsPanel(QWidget):
    """System settings: microphone and speech, behaviour, models, Windows.

    Personality, voice character and the 3D stage are live controls in the
    main window's Controls drawer; this window holds the rest.
    """

    saved = Signal()

    def __init__(self, listener=None, parent=None) -> None:
        super().__init__(parent)
        self.settings = get_settings()
        self.listener = listener

        self.setWindowTitle("AURA — Settings")
        self.setMinimumWidth(440)
        self.setWindowFlags(Qt.WindowType.Window)
        self.setObjectName("settingsWindow")
        self.setStyleSheet(style.SHEET)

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
        self.cmb_voice.addItem("Automatic (deepest available)", "default")
        for name in self._voice_names():
            self.cmb_voice.addItem(name, name.lower())
        self._select(self.cmb_voice, str(self.settings.get("tts_voice", "default")).lower(), contains=True)
        form.addRow("Base voice:", self.cmb_voice)
        note = QLabel("Pitch, pace and the mechanical character are on the Controls panel in the main window.")
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        form.addRow("", note)

        layout.addWidget(voice)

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
        self.txt_groq = QLineEdit(str(self.settings.get("groq_model", "openai/gpt-oss-120b")))
        self.txt_groq.setToolTip("Primary brain. Needs a free key from console.groq.com in the GROQ_API_KEY environment variable.")
        form.addRow("Cloud model (Groq):", self.txt_groq)
        self.txt_local = QLineEdit(str(self.settings.get("local_chat_model", "qwen2.5:7b")))
        self.txt_local.setToolTip("Offline fallback brain, served by Ollama (ollama pull <model>).")
        form.addRow("Local model (Ollama):", self.txt_local)
        self.txt_model = QLineEdit(str(self.settings.get("ollama_model", "gemma3")))
        self.txt_model.setToolTip("Used only for screen questions (needs a vision model) and command guesses.")
        form.addRow("Vision model (Ollama):", self.txt_model)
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
        s.set("wake_word_enabled", self.chk_wake_word.isChecked())
        s.set("wake_ack", self.txt_ack.text().strip())
        s.set("follow_up_seconds", self.spn_follow_up.value())
        s.set("stt_engine", self.cmb_stt.currentData())
        s.set("tts_voice", self.cmb_voice.currentData())
        s.set("confirm_dangerous_actions", self.chk_confirm.isChecked())
        s.set("startup_greeting", self.chk_greeting.isChecked())
        s.set("startup_briefing", self.chk_briefing.isChecked())
        s.set("weather_city", self.txt_city.text().strip())
        s.set("calendar_ics", self.txt_calendar.text().strip())
        s.set("llm_intent_enabled", self.chk_llm.isChecked())
        s.set("ollama_model", self.txt_model.text().strip() or "gemma3")
        s.set("groq_model", self.txt_groq.text().strip() or "openai/gpt-oss-120b")
        s.set("local_chat_model", self.txt_local.text().strip() or "qwen2.5:7b")
        s.set("screen_awareness_enabled", self.chk_screen.isChecked())
        s.set("notes_roots", [part.strip() for part in self.txt_notes.text().split(";") if part.strip()])
        s.set("api_enabled", self.chk_api.isChecked())
        s.set("debug_mode", self.chk_debug.isChecked())

        if self.chk_startup.isChecked() != startup.is_registered():
            startup.register_startup() if self.chk_startup.isChecked() else startup.unregister_startup()

        if mic_changed and self.listener is not None:
            self.listener.restart_audio()
        self.saved.emit()
        self.hide()
