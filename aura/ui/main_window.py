"""AURA's main window: the TARS stage, with a minimal HUD around it.

The 3D robot fills the window. Laid over it: a thin top bar (state,
system readout, panel toggles), the conversation on the right, the control
drawer on the left, and the command bar (voice meter, text input, talk
button) at the bottom. Esc, or clicking TARS while it talks, interrupts.
"""
from __future__ import annotations

import logging
import math
import random
import re
import threading
import time

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from aura.config.paths import asset_path
from aura.config.settings import get_settings
from aura.core.assistant import Assistant
from aura.core.models import AssistantState
from aura.personality import PersonalityProfile
from aura.ui import style
from aura.ui.widgets import ControlDrawer, Glass, Transcript, VoiceMeter
from aura.voice.listener import VoiceListener
from aura.voice.speech_to_text import Transcription

logger = logging.getLogger(__name__)

_STAGE_COMMANDS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:come (?:here|closer)|walk (?:forward|closer)|step (?:forward|closer)|approach)\b", re.I), "walk"),
    (re.compile(r"\b(?:step back|back up|walk back(?:ward)?s?|give me (?:some )?space)\b", re.I), "back"),
    (re.compile(r"\b(?:wheel mode|roll(?: around| mode)?|transform|do a roll)\b", re.I), "wheel"),
    (re.compile(r"\bturn around\b", re.I), "turn"),
)
_STAGE_REPLIES = {
    "walk": ("Coming.", "On my way. Slowly. Dramatically."),
    "back": ("Backing up.", "Giving you some room."),
    "wheel": ("Switching to wheel configuration.", "Wheel mode. Try to keep up."),
    "turn": ("Turning around. And back, since you're still here.",),
}


class MainWindow(QWidget):
    state_changed = Signal(object)
    response_ready = Signal(str, bool, bool)   # text, came by voice, needs a yes/no
    status_ready = Signal(str)
    voice_command_ready = Signal(object)
    mouth_level = Signal(float)
    mic_level = Signal(float)
    notified = Signal(str)
    open_settings = Signal()

    def __init__(self, assistant: Assistant, listener: VoiceListener, parent=None) -> None:
        super().__init__(parent)
        self.assistant = assistant
        self.listener = listener
        self.settings = get_settings()
        self._speaker = None
        self._state = "idle"
        self._command_lock = threading.Lock()   # one command through the assistant at a time

        self.setWindowTitle("AURA")
        if asset_path("aura.ico").exists():
            self.setWindowIcon(QIcon(str(asset_path("aura.ico"))))
        self.setMinimumSize(760, 520)
        self.setAutoFillBackground(True)
        self.setStyleSheet(style.SHEET + "MainWindow { background: #0B0D10; }")

        self.stage = self._make_stage()
        self._build_hud()
        self._apply_stage_settings()
        self._restore_geometry()

        self.assistant.state.subscribe(lambda state: self.state_changed.emit(state))
        self.state_changed.connect(self._on_state_changed)
        self.response_ready.connect(self._on_response)
        self.status_ready.connect(self._show_status)
        self.voice_command_ready.connect(self._on_voice_command)
        self.mouth_level.connect(self._on_mouth_level)
        self.mic_level.connect(self._on_mic_level)
        self.notified.connect(self._on_notified)

        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.interrupt)
        QShortcut(QKeySequence("Ctrl+Space"), self, activated=self._on_talk_clicked)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=lambda: self.input.setFocus())

        self._sys_timer = QTimer(self)
        self._sys_timer.timeout.connect(self._update_system_readout)
        self._sys_timer.start(2000)
        self._update_system_readout()
        self._update_readout()

    # ------------------------------------------------------------------ #
    # Construction                                                         #
    # ------------------------------------------------------------------ #

    def _make_stage(self) -> QWidget:
        mode = str(self.settings.get("stage_renderer", "auto")).lower()
        if mode != "software":
            try:
                from aura.tars.gl_view import TarsView

                stage = TarsView(self)
                stage.failed.connect(self._fall_back_to_software)
                stage.clicked.connect(self._on_stage_clicked)
                return stage
            except Exception as exc:
                logger.warning("OpenGL stage unavailable (%s); using the software renderer", exc)
        return self._software_stage()

    def _software_stage(self) -> QWidget:
        from aura.tars.fallback_view import TarsFallbackView

        stage = TarsFallbackView(self)
        stage.clicked.connect(self._on_stage_clicked)
        return stage

    def _fall_back_to_software(self, reason: str) -> None:
        logger.warning("Switching TARS to the software renderer: %s", reason)
        old = self.stage
        self.stage = self._software_stage()
        self.stage.setGeometry(old.geometry())
        self.stage.lower()
        self.stage.show()
        old.hide()
        old.deleteLater()
        self._apply_stage_settings()
        self._update_readout()
        self.stage.set_state(self._state)

    def _build_hud(self) -> None:
        # ---- top bar ----
        self.top = QWidget(self)
        bar = QHBoxLayout(self.top)
        bar.setContentsMargins(20, 12, 16, 0)
        mark = QLabel("AURA")
        mark.setStyleSheet(f"font-family: {style.MONO}; font-size: 13pt; letter-spacing: 6px; color: {style.TEXT};")
        sub = QLabel("TARS-CLASS ASSISTANT")
        sub.setProperty("role", "caps")
        self.lbl_state = QLabel()
        self.lbl_state.setStyleSheet(f"font-family: {style.MONO}; font-size: 9pt; letter-spacing: 3px;")
        bar.addWidget(mark)
        bar.addSpacing(10)
        bar.addWidget(sub)
        bar.addSpacing(26)
        bar.addWidget(self.lbl_state)
        bar.addStretch()
        self.lbl_system = QLabel()
        self.lbl_system.setProperty("role", "caps")
        bar.addWidget(self.lbl_system)
        bar.addSpacing(14)
        self.btn_controls = self._icon_button("CONTROLS", "Personality, voice and stage (Ctrl+K)")
        self.btn_log = self._icon_button("LOG", "Show or hide the conversation")
        self.btn_hide = self._icon_button("—", "Hide to the system tray")
        for button in (self.btn_controls, self.btn_log, self.btn_hide):
            bar.addWidget(button)
        self.btn_controls.setCheckable(True)
        self.btn_log.setCheckable(True)
        self.btn_log.setChecked(bool(self.settings.get("conversation_panel", True)))
        self.btn_controls.toggled.connect(lambda on: (self.drawer.setVisible(on), self._layout()))
        self.btn_log.toggled.connect(self._toggle_log)
        self.btn_hide.clicked.connect(self.hide)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.btn_controls.toggle)

        # ---- panels ----
        self.transcript = Transcript(self)
        self.transcript.setVisible(self.btn_log.isChecked())
        self.drawer = ControlDrawer(self.settings, self)
        self.drawer.hide()
        self.drawer.personality_changed.connect(self._update_readout)
        self.drawer.voice_changed.connect(self.apply_voice_settings)
        self.drawer.stage_changed.connect(self._apply_stage_settings)
        self.drawer.test_voice.connect(lambda: self.speak(self._voice_test_line()))
        self.drawer.stage_action.connect(self._stage_action)
        self.drawer.open_settings.connect(self.open_settings.emit)

        # ---- command bar ----
        self.command = Glass(self, radius=10)
        col = QVBoxLayout(self.command)
        col.setContentsMargins(14, 8, 10, 10)
        col.setSpacing(6)
        self.lbl_status = QLabel("")
        self.lbl_status.setProperty("role", "caps")
        self.lbl_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meter = VoiceMeter()
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Talk to TARS, or type a command…   (Esc interrupts)")
        self.input.setFont(QFont("Segoe UI", 10))
        self.input.setStyleSheet("QLineEdit { background: transparent; border: none; padding: 4px 2px; }")
        self.input.returnPressed.connect(self._on_text_entered)
        self.btn_talk = QPushButton("TALK")
        self.btn_talk.setProperty("role", "icon")
        self.btn_talk.setToolTip("Speak without the wake word (Ctrl+Space)")
        self.btn_talk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_talk.setFixedWidth(70)
        self.btn_talk.clicked.connect(self._on_talk_clicked)
        row.addWidget(self.input, 1)
        row.addWidget(self.btn_talk)
        col.addWidget(self.lbl_status)
        col.addWidget(self.meter)
        col.addLayout(row)

        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(lambda: self.lbl_status.setText(""))
        self._set_state_label("idle")

    def _icon_button(self, text: str, tip: str) -> QPushButton:
        button = QPushButton(text)
        button.setProperty("role", "icon")
        button.setToolTip(tip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    # ------------------------------------------------------------------ #
    # Layout                                                               #
    # ------------------------------------------------------------------ #

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout()

    def _layout(self) -> None:
        w, h = self.width(), self.height()
        self.stage.setGeometry(0, 0, w, h)
        self.stage.lower()
        self.top.setGeometry(0, 0, w, 52)
        bottom_h = 104
        side_top, side_bottom = 64, h - bottom_h - 28
        panel_w = min(360, max(260, int(w * 0.27)))
        self.transcript.setGeometry(w - panel_w - 16, side_top, panel_w, side_bottom - side_top)
        self.drawer.setGeometry(16, side_top, min(300, panel_w), side_bottom - side_top)
        cw = min(720, w - 32)
        self.command.setGeometry(QRect((w - cw) // 2, h - bottom_h - 16, cw, bottom_h))
        for widget in (self.top, self.transcript, self.drawer, self.command):
            widget.raise_()

    def _toggle_log(self, on: bool) -> None:
        self.transcript.setVisible(on)
        self.settings.set("conversation_panel", on)

    def _restore_geometry(self) -> None:
        geo = self.settings.get("window_geometry")
        screen = QApplication.primaryScreen().availableGeometry()
        if isinstance(geo, list) and len(geo) == 4 and screen.intersects(QRect(*geo)):
            self.setGeometry(QRect(*geo))
        else:
            w, h = min(1280, int(screen.width() * 0.8)), min(820, int(screen.height() * 0.82))
            self.setGeometry(screen.x() + (screen.width() - w) // 2, screen.y() + (screen.height() - h) // 2, w, h)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        style.dark_title_bar(self)
        self._layout()

    def closeEvent(self, event) -> None:
        """Closing hides to the tray; Quit lives in the tray menu."""
        self._save_geometry()
        event.ignore()
        self.hide()

    def hideEvent(self, event) -> None:
        self._save_geometry()
        super().hideEvent(event)

    def _save_geometry(self) -> None:
        if self.isVisible() and not self.isMinimized():
            g = self.geometry()
            self.settings.set("window_geometry", [g.x(), g.y(), g.width(), g.height()])

    # ------------------------------------------------------------------ #
    # Settings → stage / voice                                             #
    # ------------------------------------------------------------------ #

    def _apply_stage_settings(self) -> None:
        self.stage.auto_orbit = bool(self.settings.get("stage_auto_orbit", True))
        self.stage.reflections = bool(self.settings.get("stage_reflections", True))
        self.stage.floor_grid = bool(self.settings.get("stage_floor_grid", True))

    def apply_voice_settings(self) -> None:
        if self._speaker is not None:
            self._speaker.configure(voice=self.settings.get("tts_voice", "default"),
                                    rate=int(self.settings.get("tts_rate", -1) or 0),
                                    pitch=int(self.settings.get("voice_pitch", -4) or 0),
                                    character=float(self.settings.get("voice_character", 45) or 0))

    def _update_readout(self) -> None:
        self.stage.set_readout(PersonalityProfile.from_settings(self.settings).readout())

    def _voice_test_line(self) -> str:
        p = PersonalityProfile.from_settings(self.settings)
        if p.humor >= 50:
            return f"Voice check. Humor at {p.humor} percent. If this sounds deep and calm, it's working. If not, blame the speakers."
        return "Voice check. Deep, calm, and audible. Working as intended."

    def _update_system_readout(self) -> None:
        try:
            import psutil

            parts = [f"CPU {psutil.cpu_percent(None):>3.0f}%", f"MEM {psutil.virtual_memory().percent:>3.0f}%"]
            battery = psutil.sensors_battery()
            if battery is not None:
                parts.append(f"PWR {battery.percent:>3.0f}%{'+' if battery.power_plugged else ''}")
        except Exception:
            parts = []
        parts.append(time.strftime("%H:%M"))
        self.lbl_system.setText("   ".join(parts))

    # ------------------------------------------------------------------ #
    # Public API (used by main.py)                                         #
    # ------------------------------------------------------------------ #

    def set_speaker(self, speaker) -> None:
        self._speaker = speaker
        self.apply_voice_settings()

    def speak(self, text: str, after=None) -> None:
        """Say *text* with the right state, from the UI thread."""
        self.transcript.add("aura", text)
        self.stage.set_caption(text)
        if self._speaker is None:
            return
        self.assistant.state.set(AssistantState.SPEAKING)
        self._speaker.speak_async(text, after or (lambda: self.assistant.state.set(AssistantState.IDLE)))

    def notify(self, text: str) -> None:
        """Thread-safe: a timer/reminder/briefing line; TARS snaps to attention."""
        self.notified.emit(text)

    def report_voice_status(self, text: str) -> None:
        self.status_ready.emit(text)

    def report_mouth_level(self, level: float) -> None:
        self.mouth_level.emit(level)

    def report_mic_level(self, level: float) -> None:
        self.mic_level.emit(level)

    def submit_voice_command(self, transcription) -> None:
        self.voice_command_ready.emit(transcription)

    def interrupt(self) -> None:
        """Stop talking now (Esc / click while speaking)."""
        if self._speaker is not None and self._speaker.speaking:
            self._speaker.stop()
            self._show_status("Interrupted")

    # ------------------------------------------------------------------ #
    # Events                                                               #
    # ------------------------------------------------------------------ #

    def _on_state_changed(self, state: object) -> None:
        if isinstance(state, str):
            try:
                state = AssistantState(state.lower())
            except ValueError:
                state = AssistantState.IDLE
        self._state = state.value
        self.stage.set_state(state.value)
        self.meter.set_state(state.value)
        self._set_state_label(state.value)
        listening = state == AssistantState.LISTENING
        self.btn_talk.setText("● REC" if listening else ("STOP" if state == AssistantState.SPEAKING else "TALK"))
        if state != AssistantState.IDLE and not self.isVisible():
            self.show()

    def _set_state_label(self, state: str) -> None:
        color = style.STATE_COLORS.get(state, style.DIM)
        self.lbl_state.setText(f"<span style='color:{color}'>■</span>&nbsp;&nbsp;{style.STATE_LABELS.get(state, state.upper())}")
        self.lbl_state.setStyleSheet(f"font-family: {style.MONO}; font-size: 9pt; letter-spacing: 3px; color: {color};")

    def _show_status(self, text: str) -> None:
        self.lbl_status.setText(text.upper())
        self._status_timer.start(5000)

    def _on_mouth_level(self, level: float) -> None:
        self.stage.set_mouth_open(level)
        self.meter.set_level(level)

    def _on_mic_level(self, level: float) -> None:
        self.stage.set_mic_level(level)
        self.meter.set_level(level)

    def _on_notified(self, text: str) -> None:
        self.stage.attention()
        self.speak(text)

    def _on_stage_clicked(self) -> None:
        if self._speaker is not None and self._speaker.speaking:
            self.interrupt()
        else:
            self._on_talk_clicked()

    def _on_talk_clicked(self) -> None:
        if self._speaker is not None and self._speaker.speaking:
            self.interrupt()
            return
        if self.assistant.state.current not in {AssistantState.IDLE, AssistantState.SUCCESS, AssistantState.ERROR}:
            return
        if self.listener.capture_once():
            self._show_status("Listening…")

    def _on_text_entered(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.interrupt()
        self._handle(text, voice=False)

    def _on_voice_command(self, transcription: Transcription) -> None:
        text = (transcription.text or "").strip()
        if transcription.error or not text:
            self.speak(transcription.error or "I didn't catch that.")
            return
        self._handle(text, voice=True)

    def _handle(self, text: str, *, voice: bool) -> None:
        self.transcript.add("user", text)
        action = next((name for pattern, name in _STAGE_COMMANDS if pattern.search(text)), None)
        if action is not None:
            self._stage_action(action)
            self._reply(random.choice(_STAGE_REPLIES[action]), voice=voice)
            return
        threading.Thread(target=self._run_command, args=(text, voice), daemon=True).start()

    def _run_command(self, text: str, voice: bool) -> None:
        with self._command_lock:
            result = self.assistant.handle(text)
        self.response_ready.emit(result.response, voice, bool(result.requires_confirmation))

    def _on_response(self, text: str, voice: bool, confirm: bool) -> None:
        self.drawer.refresh()
        self._update_readout()
        self._reply(text, voice=voice, confirm=confirm)

    def _reply(self, text: str, *, voice: bool, confirm: bool = False) -> None:
        seconds = float(self.settings.get("follow_up_seconds", 5) or 0)
        if confirm:
            seconds = max(seconds, 8.0)  # a yes/no deserves a moment's thought

        def after_reply() -> None:
            # Spoken command → keep listening briefly so the follow-up (or "yes")
            # doesn't need the wake word again.
            if voice and seconds > 0:
                self.listener.follow_up(seconds)
            else:
                self.assistant.state.set(AssistantState.IDLE)

        if self._speaker is None:
            self.transcript.add("aura", text)
            self.stage.set_caption(text)
            self.assistant.state.set(AssistantState.IDLE)
            return
        self.speak(text, after_reply)

    def _stage_action(self, action: str) -> None:
        animator = self.stage.animator
        if action == "walk":
            animator.walk(4)
        elif action == "back":
            animator.walk(-4)
        elif action == "wheel":
            animator.roll_demo()
        elif action == "turn":
            animator.turn_to(self.stage.azimuth - self.stage.face_offset + math.pi)
        elif action == "camera":
            self.stage.reset_camera()
