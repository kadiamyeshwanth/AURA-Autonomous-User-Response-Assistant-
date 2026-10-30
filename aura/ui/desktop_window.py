from __future__ import annotations

import logging
import threading
from PySide6.QtCore import Qt, QPoint, QTimer, Signal, QEvent
from PySide6.QtGui import QColor, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QLabel,
    QGraphicsDropShadowEffect, QLineEdit, QPushButton
)

from aura.avatar.character import AvatarCharacter
from aura.avatar.live2d_model import model_json_path
from aura.config.paths import aura_home
from aura.config.paths import asset_path
from aura.config.settings import get_settings
from aura.core.assistant import Assistant
from aura.core.models import AssistantState
from aura.voice.listener import VoiceListener
from aura.voice.speech_to_text import Transcription

logger = logging.getLogger(__name__)

_LABELS: dict[AssistantState, str] = {
    AssistantState.IDLE:      "● Ready",
    AssistantState.LISTENING: "◉ Listening...",
    AssistantState.THINKING:  "◌ Thinking...",
    AssistantState.EXECUTING: "◌ Working...",
    AssistantState.SPEAKING:  "◉ Speaking...",
    AssistantState.SUCCESS:   "✓ Done",
    AssistantState.ERROR:     "✕ Error",
}

# Border color per state (RGBA string for stylesheet)
_STATE_COLORS: dict[AssistantState, str] = {
    AssistantState.IDLE:      "rgba(0, 220, 255, 60)",
    AssistantState.LISTENING: "rgba(0, 220, 255, 220)",
    AssistantState.THINKING:  "rgba(250, 200, 60, 200)",
    AssistantState.EXECUTING: "rgba(250, 200, 60, 200)",
    AssistantState.SPEAKING:  "rgba(0, 220, 255, 200)",
    AssistantState.SUCCESS:   "rgba(60, 220, 100, 220)",
    AssistantState.ERROR:     "rgba(255, 70, 70, 220)",
}

_STATUS_TEXT_COLORS: dict[AssistantState, str] = {
    AssistantState.IDLE:      "#94A3B8",
    AssistantState.LISTENING: "#00DCFF",
    AssistantState.THINKING:  "#FAC83C",
    AssistantState.EXECUTING: "#FAC83C",
    AssistantState.SPEAKING:  "#00DCFF",
    AssistantState.SUCCESS:   "#3CDC64",
    AssistantState.ERROR:     "#FF4646",
}


class DesktopWindow(QWidget):
    """Transparent PySide6 desktop window containing the AURA avatar and chat bubble."""

    # Custom signal to safely update UI from background threads
    state_changed = Signal(object)
    response_ready = Signal(str)
    voice_command_ready = Signal(object)
    mouth_level = Signal(float)  # 0..1 loudness from the speaker, drives lip sync

    def __init__(self, assistant: Assistant, listener: VoiceListener, parent=None) -> None:
        super().__init__(parent)
        self.assistant = assistant
        self.listener = listener
        self.settings = get_settings()
        self._speaker = None   # set later via set_speaker()
        self._voice_origin = False  # was the command in flight spoken (→ follow-up window after the reply)?

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("AURA")
        if asset_path("aura.ico").exists():
            self.setWindowIcon(QIcon(str(asset_path("aura.ico"))))

        # UI State
        self._drag_pos = QPoint()
        self._bubble_timer = QTimer(self)
        self._bubble_timer.setSingleShot(True)
        self._bubble_timer.timeout.connect(self._hide_bubble)

        self._init_ui()

        # Wire core state events → Qt signal (thread-safe bridge)
        self.assistant.state.subscribe(lambda state: self.state_changed.emit(state))
        self.state_changed.connect(self._on_state_changed)
        self.state_changed.connect(self._auto_show)
        self.response_ready.connect(self.show_response)
        self.voice_command_ready.connect(self._on_voice_command)
        self.mouth_level.connect(self.avatar.set_mouth_open)

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def set_speaker(self, speaker) -> None:
        """Inject the TTS speaker so typed commands can also be spoken."""
        self._speaker = speaker

    # ------------------------------------------------------------------ #
    # UI Construction                                                       #
    # ------------------------------------------------------------------ #

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter)

        # 1. Chat Bubble (Glassmorphism + state-reactive border)
        self.bubble = QWidget(self)
        self.bubble.setFixedWidth(290)
        self.bubble.setObjectName("chatBubble")
        self._set_bubble_color(AssistantState.IDLE)
        bubble_layout = QVBoxLayout(self.bubble)
        bubble_layout.setContentsMargins(14, 10, 14, 10)
        bubble_layout.setSpacing(4)

        self.lbl_status = QLabel("● Ready", self.bubble)
        self.lbl_status.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.lbl_status.setStyleSheet(f"color: {_STATUS_TEXT_COLORS[AssistantState.IDLE]};")

        self.lbl_response = QLabel("Say \"AURA\" or click Listen to speak.", self.bubble)
        self.lbl_response.setFont(QFont("Segoe UI", 9))
        self.lbl_response.setStyleSheet("color: #CBD5E1;")
        self.lbl_response.setWordWrap(True)

        bubble_layout.addWidget(self.lbl_status)
        bubble_layout.addWidget(self.lbl_response)

        # Drop shadow
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(25)
        shadow.setColor(QColor(0, 0, 0, 130))
        shadow.setOffset(0, 5)
        self.bubble.setGraphicsEffect(shadow)

        # Text Input (right-click to reveal)
        self.input_field = QLineEdit(self.bubble)
        self.input_field.setPlaceholderText("Type a command, boss...")
        self.input_field.setFont(QFont("Segoe UI", 9))
        self.input_field.setStyleSheet("""
            QLineEdit {
                background-color: rgba(0, 0, 0, 120);
                color: #E2E8F0;
                border: 1px solid rgba(0, 220, 255, 60);
                border-radius: 6px;
                padding: 5px 8px;
            }
            QLineEdit:focus {
                border: 1px solid rgba(0, 220, 255, 180);
            }
        """)
        self.input_field.returnPressed.connect(self._on_text_entered)
        self.input_field.hide()
        bubble_layout.addWidget(self.input_field)

        self.bubble.hide()  # Hidden until interaction starts

        # 2. Avatar: the Live2D character when available, else the procedural orb
        size = self.settings.get("avatar_size", 180)
        self.avatar = self._make_avatar(size)
        self._avatar_layout = layout

        layout.addWidget(self.bubble, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(8)
        layout.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignHCenter)

        # 3. Listen Button — premium glowing style
        self.btn_listen = QPushButton("🎤  Listen")
        self.btn_listen.setToolTip("Speak one command without saying the wake word")
        self.btn_listen.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_listen.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self._set_btn_idle()
        self.btn_listen.setFixedWidth(120)
        self.btn_listen.setFixedHeight(34)
        self.btn_listen.clicked.connect(self._on_listen_clicked)

        layout.addSpacing(8)
        layout.addWidget(self.btn_listen, 0, Qt.AlignmentFlag.AlignHCenter)

        self.resize(max(320, self.avatar.width() + 40), self.avatar.height() + 220)
        self._place_bottom_right()
        # Live2D needs a GL context, which only exists once shown; verify shortly after.
        QTimer.singleShot(2000, self._verify_avatar)

    def _make_avatar(self, size: int) -> QWidget:
        style = str(self.settings.get("avatar_style", "live2d")).lower()
        if style == "jarvis":
            from aura.avatar.jarvis_avatar import JarvisAvatar
            return JarvisAvatar(size=size, parent=self)
        if style == "live2d":
            model = model_json_path(aura_home() / "models", str(self.settings.get("avatar_model", "Haru")))
            if model.exists():
                try:
                    from aura.avatar.live2d_widget import Live2DCharacter

                    return Live2DCharacter(
                        model, size=size,
                        zoom=float(self.settings.get("avatar_zoom", 2.5)),
                        offset_y=float(self.settings.get("avatar_offset_y", -1.5)),
                        parent=self,
                    )
                except Exception as exc:
                    logger.warning("Live2D avatar unavailable (%s); using the orb", exc)
            else:
                logger.info("Live2D model not downloaded yet; using the orb")
        return AvatarCharacter(size=size, parent=self)

    def _verify_avatar(self) -> None:
        """Swap to the orb if the character failed to initialise (no GL, bad model)."""
        if getattr(self.avatar, "ready", True):
            return
        logger.warning("Live2D character did not initialise; switching to the orb avatar")
        old = self.avatar
        self.avatar = AvatarCharacter(size=int(self.settings.get("avatar_size", 180)), parent=self)
        self._avatar_layout.replaceWidget(old, self.avatar)
        old.deleteLater()
        self.mouth_level.disconnect()
        self.mouth_level.connect(self.avatar.set_mouth_open)
        self.avatar.set_state(self.assistant.state.current.value)

    def _place_bottom_right(self) -> None:
        screen = QApplication.primaryScreen().availableGeometry()
        x = self.settings.get("avatar_x")
        y = self.settings.get("avatar_y")
        if x is not None and y is not None:
            self.move(int(x), int(y))
        else:
            self.move(screen.width() - self.width() - 20, screen.height() - self.height() - 20)

    # ------------------------------------------------------------------ #
    # State Event Handlers                                                 #
    # ------------------------------------------------------------------ #

    def _set_bubble_color(self, state: AssistantState) -> None:
        """Update bubble border and glow to match the current state."""
        border_color = _STATE_COLORS.get(state, "rgba(255, 255, 255, 30)")
        self.bubble.setStyleSheet(f"""
            QWidget#chatBubble {{
                background-color: rgba(15, 18, 28, 230);
                border-radius: 14px;
                border: 1.5px solid {border_color};
            }}
        """)

    def _set_btn_idle(self) -> None:
        self.btn_listen.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(0, 180, 220, 180), stop:1 rgba(0, 100, 160, 180));
                color: white;
                border: 1px solid rgba(0, 220, 255, 120);
                border-radius: 12px;
                padding: 4px 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(0, 210, 255, 210), stop:1 rgba(0, 130, 200, 210));
                border: 1px solid rgba(0, 240, 255, 200);
            }
            QPushButton:pressed {
                background: rgba(0, 80, 130, 200);
            }
            QPushButton:disabled {
                background: rgba(30, 50, 70, 150);
                color: rgba(0, 200, 255, 120);
                border: 1px solid rgba(0, 200, 255, 60);
            }
        """)

    def _on_state_changed(self, state: object) -> None:
        """Handle state change from core.  *state* may be AssistantState or str."""
        # Normalise to AssistantState enum
        if isinstance(state, str):
            try:
                state = AssistantState(state.lower())
            except ValueError:
                state = AssistantState.IDLE

        # Update avatar — pass the plain string value expected by AnimationManager
        self.avatar.set_state(state.value)

        # Update bubble border color and status label color
        self._set_bubble_color(state)
        label = _LABELS.get(state, state.value.title())
        self.lbl_status.setText(label)
        text_color = _STATUS_TEXT_COLORS.get(state, "#94A3B8")
        self.lbl_status.setStyleSheet(f"color: {text_color};")

        # The Start button is the push-to-talk trigger; one capture at a time.
        listening = state == AssistantState.LISTENING
        self.btn_listen.setEnabled(not listening)
        if listening:
            self.btn_listen.setText("◉  Listening...")
        else:
            self.btn_listen.setText("🎤  Listen")

        # Return-to-idle: show a polite standby message only if previous text was a temporary prompt
        if state == AssistantState.IDLE:
            current = self.lbl_response.text()
            if current in ("", "Speak now, boss...", "Processing your command...", "Processing..."):
                self.lbl_response.setText("Awaiting your command, boss.")

        # Show / hide bubble
        if state != AssistantState.IDLE:
            self.bubble.show()
            self._bubble_timer.stop()
        else:
            self._bubble_timer.start(6000)

    def _auto_show(self, state: object) -> None:
        """Bring avatar back if it was hidden and AURA becomes active."""
        is_idle = (state == AssistantState.IDLE) or (state == "idle")
        if not is_idle and not self.isVisible():
            self.show()

    def _hide_bubble(self) -> None:
        if self.assistant.state.current == AssistantState.IDLE:
            self.bubble.hide()
            self.input_field.hide()

    def show_response(self, text: str) -> None:
        self.lbl_response.setText(text)
        self.bubble.show()

    def report_voice_status(self, text: str) -> None:
        """Safe bridge for feedback emitted by the listener thread."""
        self.response_ready.emit(text)

    def report_mouth_level(self, level: float) -> None:
        """Safe bridge from the speaker's audio thread to the avatar."""
        self.mouth_level.emit(level)

    def submit_voice_command(self, transcription) -> None:
        self.voice_command_ready.emit(transcription)

    def _on_voice_command(self, transcription: Transcription) -> None:
        text = (transcription.text or "").strip()
        if transcription.error or not text:
            msg = transcription.error or "I didn't quite catch that, sir. Please try again."
            self.show_response(msg)
            if self._speaker:
                self.assistant.state.set(AssistantState.SPEAKING)
                self._speaker.speak_async(msg, lambda: self.assistant.state.set(AssistantState.IDLE))
            else:
                self.assistant.state.set(AssistantState.ERROR if transcription.error else AssistantState.IDLE)
            return
        # Show a subtle processing indicator — not the raw transcription
        self.show_response("Processing your command...")
        threading.Thread(target=self._run_typed_command, args=(text, True), daemon=True).start()

    # ------------------------------------------------------------------ #
    # Typed / Manual Command Handling                                      #
    # ------------------------------------------------------------------ #

    def _on_listen_clicked(self) -> None:
        """Push-to-talk: the shared listener captures the next utterance."""
        if self.assistant.state.current not in {AssistantState.IDLE, AssistantState.SUCCESS, AssistantState.ERROR}:
            return
        if self.listener.capture_once():
            self.bubble.show()
            self.lbl_response.setText("Speak now, boss...")

    def _on_text_entered(self) -> None:
        text = self.input_field.text().strip()
        if not text:
            return
        self.input_field.clear()
        self.input_field.hide()
        threading.Thread(target=self._run_typed_command, args=(text,), daemon=True).start()

    def _run_typed_command(self, text: str, voice: bool = False) -> None:
        result = self.assistant.handle(text)
        # Safely post the response back to the UI thread
        self.response_ready.emit(result.response)
        if not self._speaker:
            return
        self.assistant.state.set(AssistantState.SPEAKING)
        seconds = float(self.settings.get("follow_up_seconds", 5) or 0)
        if result.requires_confirmation:
            seconds = max(seconds, 8.0)  # a yes/no deserves a moment's thought

        def after_reply() -> None:
            # Spoken command → keep listening briefly so the next question
            # (or "yes") doesn't need the wake word again.
            if voice and seconds > 0:
                self.listener.follow_up(seconds)
            else:
                self.assistant.state.set(AssistantState.IDLE)

        self._speaker.speak_async(result.response, after_reply)

    # ------------------------------------------------------------------ #
    # Window Dragging                                                      #
    # ------------------------------------------------------------------ #

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            # Right-click toggles the type-command input
            self.bubble.show()
            self.input_field.setVisible(not self.input_field.isVisible())
            if self.input_field.isVisible():
                self.input_field.setFocus()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            new_pos = event.globalPosition().toPoint() - self._drag_pos
            self.move(new_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        # Persist position
        self.settings.set("avatar_x", self.x())
        self.settings.set("avatar_y", self.y())
        event.accept()
