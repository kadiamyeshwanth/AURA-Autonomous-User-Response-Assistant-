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
from aura.brain.brain import Delta, ToolActivity, TurnResult
from aura.voice.listener import VoiceListener
from aura.voice.speech_text import SentenceChunker
from aura.voice.speech_to_text import Transcription

logger = logging.getLogger(__name__)

_STAGE_COMMANDS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:come (?:here|closer)|walk (?:forward|closer)|step (?:forward|closer)|approach)\b", re.I), "walk"),
    (re.compile(r"\b(?:step back|back up|walk back(?:ward)?s?|give me (?:some )?space)\b", re.I), "back"),
    (re.compile(r"\b(?:wheel mode|roll(?: around| mode)?|transform|do a roll)\b", re.I), "wheel"),
    (re.compile(r"\bturn around\b", re.I), "turn"),
    # Gestures only on explicit requests ("make me laugh" is a joke request, not a gesture).
    (re.compile(r"^\W*(?:(?:hey )?(?:aura|tars)\W*)?(?:take a bow|bow)\W*$", re.I), "bow"),
    (re.compile(r"^\W*(?:(?:aura|tars)\W*)?(?:do a (?:little |happy )?dance|dance(?: for me)?|happy dance)\W*$", re.I),
     "excited"),
    (re.compile(r"^\W*(?:(?:aura|tars)\W*)?(?:nod|give me a nod)\W*$", re.I), "nod"),
    (re.compile(r"^\W*(?:(?:aura|tars)\W*)?shrug\W*$", re.I), "shrug"),
    (re.compile(r"^\W*(?:(?:aura|tars)\W*)?tilt(?: your head)?(?: (?:left|right))?\W*$", re.I), "tilt_right"),
    (re.compile(r"^\W*(?:(?:aura|tars)\W*)?(?:rock|sway)(?: side to side)?\W*$", re.I), "side_side"),
)
_STAGE_REPLIES = {
    "walk": ("Coming.", "On my way. Slowly. Dramatically."),
    "back": ("Backing up.", "Giving you some room."),
    "wheel": ("Switching to wheel configuration.", "Wheel mode. Try to keep up."),
    "turn": ("Turning around. And back, since you're still here.",),
    "bow": ("Thank you. I'll be here all week.", "A bow. Fully articulated."),
    "excited": ("This is my dance. It's mostly servos.", "Dance protocol engaged. Briefly."),
    "nod": ("Nodding.",), "shrug": ("Shrug executed.",), "tilt_right": ("Head tilted. Technically, all of me.",),
    "side_side": ("Swaying. Don't tell anyone.",),
}

# Body language for ordinary conversation: what the exchange looked like → one gesture.
_REACT_RULES: tuple[tuple[str, re.Pattern, str], ...] = (
    ("user", re.compile(r"\b(?:thank(?:s| you)|cheers|appreciate it)\b", re.I), "bow"),
    ("user", re.compile(r"\b(?:joke|make me laugh|something funny)\b", re.I), "laugh"),
    ("user", re.compile(r"\b(?:awesome|amazing|great job|well done|you(?:'re| are) (?:the best|great|awesome)|"
                        r"nailed it|i passed|i got (?:the|a) job)\b", re.I), "excited"),
    ("user", re.compile(r"^\W*(?:hi|hello|hey|good (?:morning|afternoon|evening))\b", re.I), "nod"),
    ("reply", re.compile(r"\b(?:i (?:don'?t|do not) know|not sure|no idea|can'?t tell|hard to say)\b", re.I), "shrug"),
    ("reply", re.compile(r"\?\s*$"), "tilt"),
)


def react_gesture(user_text: str, reply: str, rng: random.Random | None = None) -> str | None:
    """A fitting gesture for this exchange, or None. Not every reply gets one (60%)."""
    rng = rng or random
    for who, pattern, gesture in _REACT_RULES:
        if pattern.search(user_text if who == "user" else reply):
            if gesture == "tilt":
                gesture = rng.choice(("tilt_left", "tilt_right"))
            return gesture if rng.random() < 0.6 else None
    return None


class MainWindow(QWidget):
    state_changed = Signal(object)
    brain_event = Signal(object, int)          # a brain event and the turn it belongs to
    barge_in = Signal()
    status_ready = Signal(str)
    voice_command_ready = Signal(object)
    mouth_level = Signal(float)
    mic_level = Signal(float)
    notified = Signal(str)
    open_settings = Signal()

    def __init__(self, assistant: Assistant, listener: VoiceListener, brain=None, parent=None) -> None:
        super().__init__(parent)
        self.assistant = assistant
        self.listener = listener
        self.brain = brain
        self.settings = get_settings()
        self._speaker = None
        self._state = "idle"
        # The current turn: a newer turn (or an interrupt) makes older events obsolete.
        self._turn_id = 0
        self._speech = None
        self._chunker: SentenceChunker | None = None
        self._reply_label = None
        self._reply_text = ""
        self._turn_voice = False
        self._turn_confirm = False
        self._turn_text = ""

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
        self.brain_event.connect(self._on_brain_event)
        self.barge_in.connect(self._on_barge_in)
        self.status_ready.connect(self._show_status)
        self.voice_command_ready.connect(self._on_voice_command)
        self.mouth_level.connect(self._on_mouth_level)
        self.mic_level.connect(self._on_mic_level)
        self.notified.connect(self._on_notified)

        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.interrupt)
        QShortcut(QKeySequence("Ctrl+Space"), self, activated=self._on_talk_clicked)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=lambda: self.input.setFocus())
        QShortcut(QKeySequence("Ctrl+M"), self, activated=self.btn_mic.toggle)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self._toggle_pause)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self.repeat_last)

        self._sys_timer = QTimer(self)
        self._sys_timer.timeout.connect(self._update_system_readout)
        self._sys_timer.start(2000)
        self._update_system_readout()
        self._update_readout()
        self._refresh_brain_panel()
        self._brain_timer = QTimer(self)
        self._brain_timer.timeout.connect(self._refresh_brain_panel)
        self._brain_timer.start(15000)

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
        self.drawer.forget_memory.connect(self._forget_memory)
        self.drawer.clear_conversation.connect(self._clear_conversation)
        self.drawer.voice_changed.connect(lambda: self.btn_loop.setChecked(bool(self.settings.get("continuous_conversation"))))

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
        self.input.setPlaceholderText("Ask anything, or give a command…   (Esc interrupts)")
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
        self.btn_mic = self._icon_button("MIC", "Mute / unmute the microphone (Ctrl+M)")
        self.btn_mic.setCheckable(True)
        self.btn_mic.toggled.connect(self._set_mic_muted)
        self.btn_pause = self._icon_button("PAUSE", "Pause / resume speech (Ctrl+P)")
        self.btn_pause.clicked.connect(self._toggle_pause)
        self.btn_repeat = self._icon_button("REPEAT", "Say the last reply again (Ctrl+R)")
        self.btn_repeat.clicked.connect(self.repeat_last)
        self.btn_loop = self._icon_button("LOOP", "Continuous conversation: keep listening after every reply")
        self.btn_loop.setCheckable(True)
        self.btn_loop.setChecked(bool(self.settings.get("continuous_conversation", False)))
        self.btn_loop.toggled.connect(lambda on: (self.settings.set("continuous_conversation", on), self.drawer.refresh()))
        for button in (self.btn_mic, self.btn_pause, self.btn_repeat, self.btn_loop):
            row.addWidget(button)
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
            from aura.voice.text_to_speech import build_synthesizer

            self._speaker.configure(synthesizer=build_synthesizer(self.settings),
                                    character=float(self.settings.get("voice_character", 35) or 0))

    def _refresh_brain_panel(self) -> None:
        if self.brain is None:
            return
        self.drawer.set_brain_status(self.brain.status())
        self.drawer.set_memories(self.brain.memory.items() if self.brain.memory.enabled else {})

    def _forget_memory(self, key: str) -> None:
        if self.brain is not None:
            self.brain.memory.long_term.forget(key)
            self._refresh_brain_panel()
            self._show_status("Forgotten")

    def _clear_conversation(self) -> None:
        self.interrupt()
        if self.brain is not None:
            self.brain.clear_conversation()
        self.transcript.clear()
        self._show_status("Conversation cleared")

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
        """Say a complete line (greeting, notification) with the right state, from the UI thread."""
        self.transcript.add("aura", text)
        self.stage.set_caption(text)
        if self._speaker is None:
            return
        self.assistant.state.set(AssistantState.SPEAKING)
        self._speaker.speak_async(text, after or (lambda: self.assistant.state.set(AssistantState.IDLE)))

    def repeat_last(self) -> None:
        text = (self.brain.last_reply if self.brain else "") or ""
        if not text:
            self._show_status("Nothing to repeat yet")
            return
        self.interrupt()
        self.stage.set_caption(text)
        if self._speaker is not None:
            self.assistant.state.set(AssistantState.SPEAKING)
            self._speaker.speak_async(text, lambda: self.assistant.state.set(AssistantState.IDLE))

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
        """Stop now: cancel the turn being generated and cut the voice (Esc / click / barge-in)."""
        busy = self._speech is not None or (self._speaker is not None and self._speaker.speaking)
        self._turn_id += 1                      # anything still streaming for the old turn is ignored
        if self.brain is not None:
            self.brain.cancel()
        self._speech = None
        if self._speaker is not None:
            self._speaker.stop()
        self.btn_pause.setText("PAUSE")
        if busy:
            self._show_status("Interrupted")
            self.assistant.state.set(AssistantState.IDLE)

    def _toggle_pause(self) -> None:
        if self._speaker is None:
            return
        if self._speaker.paused:
            self._speaker.resume()
            self.btn_pause.setText("PAUSE")
            self._show_status("Resumed")
        elif self._speaker.speaking:
            self._speaker.pause()
            self.btn_pause.setText("RESUME")
            self._show_status("Paused")

    def _set_mic_muted(self, muted: bool) -> None:
        self.listener.set_user_muted(muted)
        self.btn_mic.setText("MIC OFF" if muted else "MIC")
        self._show_status("Microphone muted" if muted else "Microphone on")

    def _on_barge_in(self) -> None:
        self.interrupt()
        self._show_status("Listening…")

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
        self._on_talk_clicked()

    def _on_talk_clicked(self) -> None:
        """Talk now. If AURA is speaking or thinking, that is cut off first."""
        if self.listener.user_muted:
            self._show_status("Microphone is muted (Ctrl+M)")
            return
        if self._state == "listening":
            self.listener.cancel_capture()
            return
        self.interrupt()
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
            # A recognition problem is reported as one, never sent on as an empty message.
            self._show_status(transcription.error or "I didn't catch that")
            self.speak(transcription.error or "I didn't catch that.")
            return
        self._handle(text, voice=True)

    _VOICE_CONTROL = (
        (re.compile(r"^(?:stop|stop talking|be quiet|quiet|shut up|cancel|never ?mind)[.!]?$", re.I), "stop"),
        (re.compile(r"^(?:repeat(?: that)?|say (?:that|it) again|what did you say)\??[.!]?$", re.I), "repeat"),
        (re.compile(r"^(?:pause)[.!]?$", re.I), "pause"),
        (re.compile(r"^(?:resume|continue|go on|carry on)[.!]?$", re.I), "resume"),
        (re.compile(r"^(?:mute(?: the)? (?:mic|microphone)|stop listening)[.!]?$", re.I), "mute"),
    )

    def _handle(self, text: str, *, voice: bool) -> None:
        control = next((name for pattern, name in self._VOICE_CONTROL if pattern.match(text.strip())), None)
        if control == "stop":
            self.interrupt()
            self.assistant.state.set(AssistantState.IDLE)
            return
        if control == "repeat":
            self.repeat_last()
            return
        if control in ("pause", "resume") and self._speaker is not None and self._speaker.speaking:
            self._toggle_pause()
            return
        if control == "mute":
            self.btn_mic.setChecked(True)
            return

        self.transcript.add("user", text)
        action = next((name for pattern, name in _STAGE_COMMANDS if pattern.search(text)), None)
        if action is not None:
            self._stage_action(action)
            self.speak(random.choice(_STAGE_REPLIES[action]), self._after_reply(self._turn_id, voice))
            return
        if self.brain is None:
            self.speak("My brain isn't connected.")
            return

        self._turn_id += 1
        turn = self._turn_id
        self._turn_voice = voice
        self._turn_text = text
        self._turn_confirm = False
        self._reply_label = None
        self._reply_text = ""
        self._chunker = SentenceChunker()
        self._speech = self._speaker.stream(self._after_reply(turn, voice)) if self._speaker else None
        self.assistant.state.set(AssistantState.THINKING)
        threading.Thread(target=self._run_turn, args=(text, turn), name="brain-turn", daemon=True).start()

    def _run_turn(self, text: str, turn: int) -> None:
        try:
            self.brain.respond(text, lambda event: self.brain_event.emit(event, turn))
        except Exception as exc:  # the brain must never take the UI down
            logger.exception("Brain turn failed")
            self.brain_event.emit(TurnResult(f"Something broke inside me ({type(exc).__name__}). Details are in the log.",
                                             False, "error"), turn)

    def _on_brain_event(self, event, turn: int) -> None:
        if turn != self._turn_id:
            return                                  # an interrupted turn: drop it
        if isinstance(event, Delta):
            if self._reply_label is None:
                self._reply_label = self.transcript.add("aura", "")
            self._reply_text += event.text
            self.transcript.update_text(self._reply_label, self._reply_text)
            for sentence in self._chunker.feed(event.text):
                self._say_piece(sentence)
        elif isinstance(event, ToolActivity):
            if event.phase == "start":
                self._show_status(f"{event.name.replace('_', ' ')}…")
            else:
                self.transcript.note(f"{'✓' if event.ok else '✕'} {event.name}: {event.summary}")
        elif isinstance(event, TurnResult):
            if self._reply_label is None and event.text:
                # Instant replies (dials, confirmations) arrive whole.
                self._reply_label = self.transcript.add("aura", event.text)
                self._reply_text = event.text
                for sentence in self._chunker.feed(event.text):
                    self._say_piece(sentence)
            for sentence in self._chunker.flush():
                self._say_piece(sentence)
            self._turn_confirm = event.needs_confirmation
            if event.ok and event.source in ("llm", "personality", "command"):
                gesture = react_gesture(self._turn_text, event.text)
                if gesture:
                    self.stage.animator.gesture(gesture)
            self.stage.set_caption(event.text)
            self.drawer.refresh()
            self._update_readout()
            self._refresh_brain_panel()
            if event.first_token_s is not None:
                logger.info("Turn: first text %.2fs, complete %.2fs via %s", event.first_token_s, event.total_s,
                            event.provider or event.source)
            speech, self._speech = self._speech, None
            if speech is not None:
                speech.close()                      # its on_finished runs after the last sentence plays
            else:
                self._after_reply(turn, self._turn_voice)()
            if not event.ok and event.source in ("offline", "error"):
                self.assistant.state.set(AssistantState.ERROR)

    def _say_piece(self, sentence: str) -> None:
        if self._speech is None:
            return
        if self._state != "speaking":
            self.assistant.state.set(AssistantState.SPEAKING)
        self._speech.feed(sentence)
        self.stage.set_caption(sentence)

    def _after_reply(self, turn: int, voice: bool):
        def done() -> None:
            # Runs on the speech thread once the reply has been fully spoken.
            if turn != self._turn_id:
                return
            continuous = bool(self.settings.get("continuous_conversation", False))
            seconds = float(self.settings.get("follow_up_seconds", 5) or 0)
            if self._turn_confirm:
                seconds = max(seconds, 8.0)       # a yes/no deserves a moment's thought
            if continuous:
                seconds = max(seconds, 8.0)
            if (voice or continuous) and seconds > 0 and not self.listener.user_muted:
                # Keep listening so the follow-up (or "yes") doesn't need the wake word.
                self.listener.follow_up(seconds)
            else:
                self.assistant.state.set(AssistantState.IDLE)
        return done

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
        elif action in animator.GESTURES:
            animator.gesture(action)
