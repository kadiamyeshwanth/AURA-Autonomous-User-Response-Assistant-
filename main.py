from __future__ import annotations

import argparse
import logging
import sys
import threading
from datetime import datetime

from aura.config.paths import aura_home
from aura.config.settings import get_settings
from aura.core.assistant import Assistant
from aura.core.logger import setup_logging
from aura.core.models import AssistantState
from aura.utils import startup

logger = logging.getLogger(__name__)


def greeting() -> str:
    hour = datetime.now().hour
    part = "morning" if hour < 12 else ("afternoon" if hour < 17 else "evening")
    return f"Good {part}. I'm AURA. Ready when you are."


def _log_uncaught(exc_type, exc, tb) -> None:
    """Uncaught exceptions go to the log instead of vanishing under pythonw."""
    logging.getLogger("aura").critical("Uncaught exception", exc_info=(exc_type, exc, tb))


def main() -> int:
    parser = argparse.ArgumentParser(description="AURA - Autonomous User Response Assistant")
    parser.add_argument("--text", help="Run a single text command and exit")
    parser.add_argument("--dry-run", action="store_true", help="Plan but do not execute destructive actions")
    parser.add_argument("--startup", action="store_true", help="Register AURA in Windows startup")
    args = parser.parse_args()

    settings = get_settings()
    setup_logging(debug=settings.get("debug_mode", False))
    sys.excepthook = _log_uncaught

    if args.startup:
        startup.register_startup()
        print("Registered AURA in Windows startup.")
        return 0

    assistant = Assistant(dry_run=args.dry_run)

    if args.text:
        result = assistant.handle(args.text)
        print(result.response)
        return 0 if result.success else 1

    # One desktop instance at a time: two would both answer the wake word.
    from aura.utils.single_instance import SingleInstance

    instance = SingleInstance()
    if not instance.acquire():
        print("AURA is already running. Look for its icon in the system tray.")
        logger.warning("Another AURA instance is running; exiting.")
        return 2

    # Heavy imports only for the desktop app, so --text stays fast.
    from PySide6.QtWidgets import QApplication

    from aura.ui.desktop_window import DesktopWindow
    from aura.ui.settings_panel import SettingsPanel
    from aura.ui.system_tray import SystemTray
    from aura.voice.audio import AudioManager
    from aura.voice.listener import VoiceListener
    from aura.voice.speech_to_text import Transcription, build_transcriber
    from aura.voice.text_to_speech import WindowsTextToSpeech
    from aura.voice.wake_word import WakeWordDetector, ensure_vosk_model

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # Keep running in tray when window is hidden

    window: DesktopWindow | None = None
    listener: VoiceListener | None = None

    def on_voice_status(message: str) -> None:
        if window is not None:
            window.report_voice_status(message)

    # ---- Voice stack: one microphone owner, offline models where available ----
    models_dir = aura_home() / "models"
    transcriber = build_transcriber(
        models_dir,
        settings.get("stt_engine", "auto"),
        whisper_model=settings.get("whisper_model", "base.en"),
        vosk_model_dir=models_dir / "vosk-model-small-en-us-0.15",
        on_status=on_voice_status,
    )

    # The listener is muted while AURA speaks so it never hears itself, and
    # the speaker's loudness drives the avatar's mouth.
    speaker = WindowsTextToSpeech(
        before=lambda: listener.mute() if listener else None,
        after=lambda: listener.unmute() if listener else None,
        on_level=lambda level: window.report_mouth_level(level) if window else None,
        voice=settings.get("tts_voice", "default"),
        rate=int(settings.get("tts_rate", 0) or 0),
    )

    def say(text: str) -> None:
        """Speak from a background event (timer, reminder) with the right avatar state."""
        assistant.state.set(AssistantState.SPEAKING)
        speaker.speak_async(text, lambda: assistant.state.set(AssistantState.IDLE))

    def on_listening() -> None:
        assistant.state.set(AssistantState.LISTENING)

    def on_command(transcription: Transcription) -> None:
        if window is not None:
            window.submit_voice_command(transcription)

    def on_idle() -> None:
        assistant.state.set(AssistantState.IDLE)

    listener = VoiceListener(
        audio=AudioManager(),
        transcriber=transcriber,
        wake=None,  # attached once the model is ready (see below)
        on_listening=on_listening,
        on_command=on_command,
        on_status=on_voice_status,
        on_idle=on_idle,
        speak=speaker.speak_async,
    )

    def attach_wake_word() -> None:
        model_dir = ensure_vosk_model(models_dir, on_voice_status)
        if model_dir is None:
            return
        try:
            listener.wake = WakeWordDetector(model_dir, wake_word=settings.get("wake_word", "aura"))
            logger.info("Wake word ready: %s", sorted(listener.wake.words))
        except Exception as exc:
            logger.warning("Wake word unavailable: %s", exc)
            on_voice_status("Offline wake word unavailable. Click Start to speak.")

    threading.Thread(target=attach_wake_word, name="wake-word-setup", daemon=True).start()

    # ---- UI ----
    window = DesktopWindow(assistant=assistant, listener=listener)
    settings_panel = SettingsPanel(listener=listener)
    tray = SystemTray(main_window=window, settings_panel=settings_panel)

    if settings.get("avatar_visible", True):
        window.show()
    tray.show()

    assistant.on_timer_fired = say
    window.set_speaker(speaker)

    listener.start()

    if settings.get("startup_greeting", True):
        assistant.state.set(AssistantState.SPEAKING)
        speaker.speak_async(greeting(), lambda: assistant.state.set(AssistantState.IDLE))
    else:
        assistant.state.set(AssistantState.IDLE)

    exit_code = app.exec()
    listener.stop()
    speaker.shutdown()
    instance.release()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
