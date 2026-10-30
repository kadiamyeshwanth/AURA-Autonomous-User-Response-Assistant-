from __future__ import annotations

import argparse
import logging
import sys
import threading
from datetime import datetime

from aura import __version__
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
    return f"Good {part}, boss. I am online and all systems are operational. How may I assist you?"



def selftest() -> int:
    """Import every runtime dependency and probe devices/models. Exit 0 when all pass."""
    checks: list[tuple[str, str]] = []

    def check(name: str, fn) -> None:
        try:
            detail = fn() or "ok"
            checks.append((name, f"OK   {detail}"))
        except Exception as exc:  # report, never abort
            checks.append((name, f"FAIL {exc}"))

    def ui():
        from PySide6 import QtWidgets  # noqa: F401
        return "PySide6"

    def audio():
        from aura.voice.audio import AudioManager
        devices = AudioManager.input_devices()
        return f"{len(devices)} input device(s)"

    def vosk_check():
        import vosk  # noqa: F401
        from aura.voice.wake_word import VOSK_MODEL_NAME
        path = aura_home() / "models" / VOSK_MODEL_NAME
        return "model installed" if path.exists() else "model not downloaded yet (first launch will fetch it)"

    def whisper_check():
        import faster_whisper  # noqa: F401
        import ctranslate2  # noqa: F401
        return f"faster-whisper {faster_whisper.__version__}"

    def sapi():
        from aura.voice.text_to_speech import SapiSynthesizer
        names = SapiSynthesizer().voice_names
        return f"{len(names)} voice(s)"

    def win32():
        import win32gui  # noqa: F401
        import win32clipboard  # noqa: F401
        import psutil  # noqa: F401
        return "pywin32, psutil"

    def live2d_check():
        import live2d.v3  # noqa: F401
        from aura.avatar.live2d_model import model_json_path
        model = model_json_path(aura_home() / "models", str(get_settings().get("avatar_model", "Haru")))
        return f"{model.parent.name} installed" if model.exists() else "character not downloaded yet (first launch will fetch it)"

    def ollama():
        from aura.conversation.ollama import OllamaClient
        client = OllamaClient()
        return f"reachable ({client.model})" if client.available() else "not running (optional)"

    for name, fn in (("UI", ui), ("Microphone", audio), ("Wake word (Vosk)", vosk_check),
                     ("Speech-to-text (Whisper)", whisper_check), ("Text-to-speech (SAPI)", sapi),
                     ("Windows integration", win32), ("Avatar (Live2D)", live2d_check),
                     ("Local model (Ollama)", ollama)):
        check(name, fn)

    width = max(len(name) for name, _ in checks)
    for name, status in checks:
        print(f"{name:<{width}}  {status}")
    failed = [name for name, status in checks if status.startswith("FAIL")]
    print()
    print(f"AURA {__version__}: {'all checks passed' if not failed else 'FAILED: ' + ', '.join(failed)}")
    return 1 if failed else 0


def _log_uncaught(exc_type, exc, tb) -> None:
    """Uncaught exceptions go to the log instead of vanishing under pythonw."""
    logging.getLogger("aura").critical("Uncaught exception", exc_info=(exc_type, exc, tb))


def main() -> int:
    parser = argparse.ArgumentParser(description="AURA - Autonomous User Response Assistant")
    parser.add_argument("--text", help="Run a single text command and exit")
    parser.add_argument("--dry-run", action="store_true", help="Plan but do not execute destructive actions")
    parser.add_argument("--startup", action="store_true", help="Register AURA in Windows startup")
    parser.add_argument("--selftest", action="store_true", help="Check every runtime dependency and exit")
    parser.add_argument("--version", action="version", version=f"AURA {__version__}")
    args = parser.parse_args()

    if args.selftest:
        return selftest()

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

    from PySide6.QtGui import QSurfaceFormat

    surface = QSurfaceFormat()
    surface.setAlphaBufferSize(8)  # transparent background for the Live2D character
    QSurfaceFormat.setDefaultFormat(surface)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # Keep running in tray when window is hidden

    if str(settings.get("avatar_style", "live2d")).lower() == "live2d":
        from aura.avatar.live2d_model import ensure_sample_model

        ensure_sample_model(aura_home() / "models", str(settings.get("avatar_model", "Haru")),
                            lambda message: logger.info(message))

    if not settings.get("first_run_done", False):
        from aura.ui.first_run import FirstRunDialog

        FirstRunDialog().exec()  # microphone, wake word, startup; sets first_run_done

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

    def on_thinking() -> None:
        assistant.state.set(AssistantState.THINKING)

    def on_speaking() -> None:
        assistant.state.set(AssistantState.SPEAKING)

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
        on_thinking=on_thinking,
        on_speaking=on_speaking,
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

    api = None
    if settings.get("api_enabled", False):
        from aura.api import ApiServer

        api = ApiServer(assistant, speak=say)
        if not api.start():
            on_voice_status("The local API couldn't start; see the log.")

    if settings.get("startup_briefing", False):
        # Composed off the UI thread (it may query the weather service), then queued after the greeting.
        threading.Thread(target=lambda: say(assistant.briefing()), name="briefing", daemon=True).start()

    exit_code = app.exec()
    listener.stop()
    if api is not None:
        api.stop()
    speaker.shutdown()
    instance.release()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
