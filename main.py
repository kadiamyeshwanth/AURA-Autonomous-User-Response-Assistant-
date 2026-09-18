from __future__ import annotations

import argparse
import sys

from PySide6.QtWidgets import QApplication

from aura.config.settings import get_settings
from aura.core.assistant import Assistant
from aura.core.logger import setup_logging
from aura.core.models import AssistantState
from aura.ui.desktop_window import DesktopWindow
from aura.ui.settings_panel import SettingsPanel
from aura.ui.system_tray import SystemTray
from aura.utils import startup
from aura.voice.speech_to_text import ContinuousListener, Transcription
from aura.voice.text_to_speech import WindowsTextToSpeech


def main() -> int:
    parser = argparse.ArgumentParser(description="AURA - Autonomous User Response Assistant")
    parser.add_argument("--text", help="Run a single text command and exit")
    parser.add_argument("--dry-run", action="store_true", help="Plan but do not execute destructive actions")
    parser.add_argument("--startup", action="store_true", help="Register AURA in Windows startup")
    args = parser.parse_args()

    settings = get_settings()
    setup_logging(debug=settings.get("debug_mode", False))

    if args.startup:
        startup.register_startup()
        print("Registered AURA in Windows startup.")
        return 0

    assistant = Assistant(dry_run=args.dry_run)

    if args.text:
        result = assistant.handle(args.text)
        print(result.response)
        return 0 if result.success else 1

    # ---- Initialize PySide6 App ----
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # Keep running in tray when window is hidden

    speaker = WindowsTextToSpeech()
    window: DesktopWindow | None = None

    # Callback: wake word detected → enter LISTENING state
    def on_wake() -> None:
        assistant.state.set(AssistantState.LISTENING)  # FIX: use enum, not string

    # Callback: command captured after wake word
    def on_command(transcription: Transcription) -> None:
        if window is not None:
            window.submit_voice_command(transcription)

    def on_voice_status(message: str) -> None:
        if window is not None:
            window.report_voice_status(message)

    listener = ContinuousListener(on_wake=on_wake, on_command=on_command, on_status=on_voice_status)

    # ---- Initialize UI ----
    window = DesktopWindow(assistant=assistant, listener=listener)
    settings_panel = SettingsPanel(listener=listener)
    tray = SystemTray(main_window=window, settings_panel=settings_panel)

    if settings.get("avatar_visible", True):
        window.show()
    tray.show()

    # Wire timer/reminder callback to speak aloud from background threads
    def timer_callback(msg: str) -> None:
        speaker.speak_async(msg, lambda: None)

    assistant.on_timer_fired = timer_callback

    # Also wire up typed commands from the desktop window to also speak
    window.set_speaker(speaker)

    # ---- Start background listener ----
    listener.start()

    # ---- Startup greeting ----
    if settings.get("startup_greeting", True):
        assistant.state.set(AssistantState.SPEAKING)  # FIX: use enum, not string
        speaker.speak_async(
            "Good morning. I'm AURA. Ready when you are.",
            lambda: assistant.state.set(AssistantState.IDLE),  # FIX: use enum, not string
        )
    else:
        assistant.state.set(AssistantState.IDLE)  # FIX: use enum, not string

    exit_code = app.exec()
    listener.stop()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
