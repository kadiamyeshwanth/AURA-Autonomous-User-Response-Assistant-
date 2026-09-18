from __future__ import annotations

import logging
import threading
from PySide6.QtCore import Qt, QPoint, QTimer, Signal, QEvent
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QLabel,
    QGraphicsDropShadowEffect, QLineEdit, QPushButton
)

from aura.avatar.character import AvatarCharacter
from aura.config.settings import get_settings
from aura.core.assistant import Assistant
from aura.core.models import AssistantState
from aura.voice.speech_to_text import ContinuousListener, PushToTalkRecognizer, Transcription

logger = logging.getLogger(__name__)

_LABELS: dict[AssistantState, str] = {
    AssistantState.IDLE:      "Ready",
    AssistantState.LISTENING: "Listening...",
    AssistantState.THINKING:  "Thinking...",
    AssistantState.EXECUTING: "Working...",
    AssistantState.SPEAKING:  "Speaking...",
    AssistantState.SUCCESS:   "Done",
    AssistantState.ERROR:     "Error",
}


class DesktopWindow(QWidget):
    """Transparent PySide6 desktop window containing the AURA avatar and chat bubble."""

    # Custom signal to safely update UI from background threads
    state_changed = Signal(object)
    response_ready = Signal(str)
    voice_command_ready = Signal(object)
    direct_capture_ready = Signal(object)

    def __init__(self, assistant: Assistant, listener: ContinuousListener, parent=None) -> None:
        super().__init__(parent)
        self.assistant = assistant
        self.listener = listener
        self.settings = get_settings()
        self._speaker = None   # set later via set_speaker()
        self._push_to_talk = PushToTalkRecognizer()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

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
        self.direct_capture_ready.connect(self._on_direct_capture)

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

        # 1. Chat Bubble (Glassmorphism)
        self.bubble = QWidget(self)
        self.bubble.setFixedWidth(280)
        self.bubble.setObjectName("chatBubble")
        self.bubble.setStyleSheet("""
            QWidget#chatBubble {
                background-color: rgba(30, 32, 40, 220);
                border-radius: 12px;
                border: 1px solid rgba(255, 255, 255, 30);
            }
        """)
        bubble_layout = QVBoxLayout(self.bubble)
        bubble_layout.setContentsMargins(10, 8, 10, 8)

        self.lbl_status = QLabel("Ready when you are", self.bubble)
        self.lbl_status.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self.lbl_status.setStyleSheet("color: #F8FAFC;")

        self.lbl_response = QLabel("Say 'AURA' to begin.", self.bubble)
        self.lbl_response.setFont(QFont("Segoe UI", 9))
        self.lbl_response.setStyleSheet("color: #CBD5E1;")
        self.lbl_response.setWordWrap(True)

        bubble_layout.addWidget(self.lbl_status)
        bubble_layout.addWidget(self.lbl_response)

        # Drop shadow
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(15)
        shadow.setColor(QColor(0, 0, 0, 100))
        shadow.setOffset(0, 4)
        self.bubble.setGraphicsEffect(shadow)

        # Text Input (right-click to reveal)
        self.input_field = QLineEdit(self.bubble)
        self.input_field.setPlaceholderText("Type a command...")
        self.input_field.setStyleSheet("""
            QLineEdit {
                background-color: rgba(0, 0, 0, 100);
                color: white;
                border: 1px solid rgba(255, 255, 255, 20);
                border-radius: 6px;
                padding: 4px;
            }
        """)
        self.input_field.returnPressed.connect(self._on_text_entered)
        self.input_field.hide()
        bubble_layout.addWidget(self.input_field)

        self.bubble.hide()  # Hidden until interaction starts

        # 2. Avatar Character
        size = self.settings.get("avatar_size", 180)
        self.avatar = AvatarCharacter(size=size, parent=self)

        layout.addWidget(self.bubble, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(10)
        layout.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignHCenter)
        
        # 3. Listen Button (always visible)
        self.btn_listen = QPushButton("🎤 Start")
        self.btn_listen.setToolTip("Click to manually start listening")
        self.btn_listen.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_listen.setStyleSheet("""
            QPushButton {
                background-color: rgba(30, 32, 40, 220);
                color: white;
                border: 1px solid rgba(255, 255, 255, 30);
                border-radius: 12px;
                padding: 6px 16px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: rgba(60, 64, 80, 220);
            }
            QPushButton:pressed {
                background-color: rgba(100, 110, 130, 220);
            }
        """)
        self.btn_listen.setFixedWidth(100)
        self.btn_listen.clicked.connect(self._on_listen_clicked)
        
        layout.addSpacing(10)
        layout.addWidget(self.btn_listen, 0, Qt.AlignmentFlag.AlignHCenter)

        self.resize(320, size + 200)
        self._place_bottom_right()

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

        # Update status label
        label = _LABELS.get(state, state.value.title())
        self.lbl_status.setText(label)

        # Show / hide bubble
        if state != AssistantState.IDLE:
            self.bubble.show()
            self._bubble_timer.stop()
        else:
            self._bubble_timer.start(5000)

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

    def submit_voice_command(self, transcription) -> None:
        self.voice_command_ready.emit(transcription)

    def _on_voice_command(self, transcription) -> None:
        if transcription.error:
            self.show_response(transcription.error)
            self.assistant.state.set(AssistantState.ERROR)
            return
        text = (transcription.text or "").strip()
        if not text:
            self.show_response("I didn't hear a command. Click Start and try again.")
            self.assistant.state.set(AssistantState.IDLE)
            return
        self.show_response(f"Heard: {text}")
        threading.Thread(target=self._run_typed_command, args=(text,), daemon=True).start()

    # ------------------------------------------------------------------ #
    # Typed / Manual Command Handling                                      #
    # ------------------------------------------------------------------ #

    def _on_listen_clicked(self) -> None:
        if self.assistant.state.current in {AssistantState.IDLE, AssistantState.SUCCESS, AssistantState.ERROR}:
            device_index = self._push_to_talk.resolve_input_device(self.settings.get("microphone_index"))
            if device_index is None:
                self.show_response("No usable microphone was found. Connect one, enable it in Windows Sound settings, then restart AURA.")
                return
            # Persist the automatic fallback so the next capture uses the same
            # verified sounddevice index instead of asking again.
            self.settings.set("microphone_index", device_index)
            device_name = next((device.name for device in self._push_to_talk.input_devices() if device.index == device_index), "selected microphone")
            self.btn_listen.setEnabled(False)
            self.btn_listen.setText("Listening...")
            self.assistant.state.set(AssistantState.LISTENING)
            self.lbl_response.setText(f"Using {device_name}. Listening for up to 5 seconds — speak now.")
            self.bubble.show()
            threading.Thread(target=self._capture_direct_command, args=(int(device_index),), daemon=True).start()

    def _capture_direct_command(self, device_index: int) -> None:
        self.direct_capture_ready.emit(self._push_to_talk.listen(device_index))

    def _on_direct_capture(self, transcription: Transcription) -> None:
        self.btn_listen.setEnabled(True)
        self.btn_listen.setText("🎤 Start")
        self._on_voice_command(transcription)

    def _on_text_entered(self) -> None:
        text = self.input_field.text().strip()
        if not text:
            return
        self.input_field.clear()
        self.input_field.hide()
        threading.Thread(target=self._run_typed_command, args=(text,), daemon=True).start()

    def _run_typed_command(self, text: str) -> None:
        result = self.assistant.handle(text)
        # Safely post the response back to the UI thread
        self.response_ready.emit(result.response)
        # Speak if a speaker is available
        if self._speaker:
            self.assistant.state.set(AssistantState.SPEAKING)
            self._speaker.speak_async(
                result.response,
                lambda: self.assistant.state.set(AssistantState.IDLE),
            )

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
