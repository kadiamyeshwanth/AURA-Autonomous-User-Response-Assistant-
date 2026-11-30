from __future__ import annotations

import argparse
import logging
import sys
import threading
from datetime import datetime

from tars import __version__
from tars.config.paths import tars_home
from tars.config.settings import get_settings
from tars.core.assistant import Assistant
from tars.core.logger import setup_logging
from tars.core.models import AssistantState
from tars.utils import startup

logger = logging.getLogger(__name__)


def greeting() -> str:
    hour = datetime.now().hour
    part = "morning" if hour < 12 else ("afternoon" if hour < 17 else "evening")
    return f"Good {part}. TARS online. All systems nominal."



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
        from tars.voice.audio import AudioManager
        devices = AudioManager.input_devices()
        return f"{len(devices)} input device(s)"

    def vosk_check():
        import vosk  # noqa: F401
        from tars.voice.wake_word import VOSK_MODEL_NAME
        path = tars_home() / "models" / VOSK_MODEL_NAME
        return "model installed" if path.exists() else "model not downloaded yet (first launch will fetch it)"

    def whisper_check():
        import faster_whisper  # noqa: F401
        import ctranslate2  # noqa: F401
        return f"faster-whisper {faster_whisper.__version__}"

    def sapi():
        from tars.voice.text_to_speech import SapiSynthesizer
        names = SapiSynthesizer().voice_names
        return f"{len(names)} voice(s)"

    def win32():
        import win32gui  # noqa: F401
        import win32clipboard  # noqa: F401
        import psutil  # noqa: F401
        return "pywin32, psutil"

    def stage_check():
        import OpenGL.GL  # noqa: F401
        from PySide6.QtGui import QGuiApplication, QOffscreenSurface, QOpenGLContext

        from tars.stage.gl_view import surface_format

        _app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        context = QOpenGLContext()
        context.setFormat(surface_format())
        if not context.create():
            return "no OpenGL 3.3 context; TARS will use the software renderer"
        surface = QOffscreenSurface()
        surface.setFormat(context.format())
        surface.create()
        version = context.format().version()
        return f"OpenGL {version[0]}.{version[1]} core (3D TARS)"

    def brain():
        from tars.brain.providers import ProviderManager

        manager = ProviderManager()
        rows = []
        for name in manager.order():
            p = manager.provider(name)
            state = "ready" if p.configured and p.reachable() else (
                "no key" if not p.configured else "not running")
            rows.append(f"{p.label} {p.model}: {state}")
        if not any(r.endswith("ready") for r in rows):
            raise RuntimeError("no language model available — " + "; ".join(rows) + " (see python main.py --brain)")
        return "; ".join(rows)

    def voice():
        from tars.voice.text_to_speech import KokoroSynthesizer, kokoro_dir

        if KokoroSynthesizer.available():
            return "Kokoro neural voice installed"
        return f"Kokoro files missing in {kokoro_dir()}; Windows SAPI will be used"

    for name, fn in (("UI", ui), ("Microphone", audio), ("Wake word (Vosk)", vosk_check),
                     ("Speech-to-text (Whisper)", whisper_check), ("Text-to-speech (SAPI)", sapi),
                     ("Windows integration", win32), ("3D stage", stage_check),
                     ("Neural voice", voice), ("Brain (LLM)", brain)):
        check(name, fn)

    width = max(len(name) for name, _ in checks)
    for name, status in checks:
        print(f"{name:<{width}}  {status}")
    failed = [name for name, status in checks if status.startswith("FAIL")]
    print()
    print(f"TARS {__version__}: {'all checks passed' if not failed else 'FAILED: ' + ', '.join(failed)}")
    return 1 if failed else 0


def brain_check() -> int:
    """Diagnose the brain: each provider's configuration, models, and a timed live reply."""
    import time

    from tars.brain.providers import ProviderError, ProviderManager, TextDelta

    manager = ProviderManager()
    ok = False
    for name in manager.order():
        provider = manager.provider(name)
        print(f"{provider.label} ({name}) — model {provider.model}")
        if not provider.configured:
            print(f"  not configured: {ProviderError(name, 'unconfigured').explain()}")
            continue
        try:
            models = provider.list_models()
            print(f"  reachable; {len(models)} models" + ("" if provider.model in models or not models
                                                         else f"; WARNING: '{provider.model}' is not among them"))
        except ProviderError as err:
            print(f"  {err.explain()}")
            continue
        try:
            started = time.perf_counter()
            first = None
            text = []
            for event in provider.stream([{"role": "user", "content": "In one short sentence: what is 17 * 23?"}],
                                         temperature=0.2, max_tokens=60):
                if isinstance(event, TextDelta):
                    first = first or time.perf_counter() - started
                    text.append(event.text)
            total = time.perf_counter() - started
            print(f"  live reply: first token {first or 0:.2f}s, complete {total:.2f}s: {''.join(text).strip()[:100]}")
            ok = True
        except ProviderError as err:
            print(f"  {err.explain()}")
    return 0 if ok else 1


def _log_uncaught(exc_type, exc, tb) -> None:
    """Uncaught exceptions go to the log instead of vanishing under pythonw."""
    logging.getLogger("tars").critical("Uncaught exception", exc_info=(exc_type, exc, tb))


def main() -> int:
    parser = argparse.ArgumentParser(description="TARS - a voice-controlled Windows desktop assistant")
    parser.add_argument("--text", help="Run a single text command and exit")
    parser.add_argument("--dry-run", action="store_true", help="Plan but do not execute destructive actions")
    parser.add_argument("--startup", action="store_true", help="Register TARS in Windows startup")
    parser.add_argument("--selftest", action="store_true", help="Check every runtime dependency and exit")
    parser.add_argument("--brain", action="store_true", help="Check the language-model providers with a live, timed reply")
    parser.add_argument("--version", action="version", version=f"TARS {__version__}")
    args = parser.parse_args()

    if args.selftest:
        return selftest()
    if args.brain:
        return brain_check()

    settings = get_settings()
    setup_logging(debug=settings.get("debug_mode", False))
    sys.excepthook = _log_uncaught

    if args.startup:
        startup.register_startup()
        print("Registered TARS in Windows startup.")
        return 0

    assistant = Assistant(dry_run=args.dry_run)
    from tars.brain import Brain

    brain = Brain(assistant)

    if args.text:
        result = brain.respond(args.text)
        print(result.text)
        return 0 if result.ok else 1

    # One desktop instance at a time: two would both answer the wake word.
    from tars.utils.single_instance import SingleInstance

    instance = SingleInstance()
    if not instance.acquire():
        print("TARS is already running. Look for its icon in the system tray.")
        logger.warning("Another TARS instance is running; exiting.")
        return 2

    # Heavy imports only for the desktop app, so --text stays fast.
    from PySide6.QtWidgets import QApplication

    from tars.ui.main_window import MainWindow
    from tars.ui.settings_panel import SettingsPanel
    from tars.ui.system_tray import SystemTray
    from tars.voice.audio import AudioManager
    from tars.voice.listener import VoiceListener
    from tars.voice.speech_to_text import Transcription, build_transcriber
    from tars.voice.text_to_speech import Speaker, build_synthesizer
    from tars.voice.wake_word import WakeWordDetector, ensure_vosk_model

    from PySide6.QtCore import Qt

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName("TARS")
    app.setQuitOnLastWindowClosed(False)  # closing the window hides it to the tray

    if not settings.get("first_run_done", False):
        from tars.ui.first_run import FirstRunDialog

        FirstRunDialog().exec()  # microphone, wake word, startup; sets first_run_done

    window: MainWindow | None = None
    listener: VoiceListener | None = None

    def on_voice_status(message: str) -> None:
        if window is not None:
            window.report_voice_status(message)

    # ---- Voice stack: one microphone owner, offline models where available ----
    models_dir = tars_home() / "models"
    transcriber = build_transcriber(
        models_dir,
        settings.get("stt_engine", "auto"),
        whisper_model=settings.get("whisper_model", "base.en"),
        vosk_model_dir=models_dir / "vosk-model-small-en-us-0.15",
        on_status=on_voice_status,
    )

    # The listener is muted while TARS speaks so it never hears itself, and
    # the speaker's loudness drives TARS's screens and speech gestures.
    speaker = Speaker(
        before=lambda: listener.mute() if listener else None,
        after=lambda: listener.unmute() if listener else None,
        on_level=lambda level: window.report_mouth_level(level) if window else None,
        synthesizer=build_synthesizer(settings),
        character=float(settings.get("voice_character", 35) or 0),
    )

    def warm_up() -> None:
        """Load the voice and the local model now, so the first answer isn't a cold start."""
        synth = speaker._synth
        if hasattr(synth, "warm_up"):
            try:
                synth.warm_up()
            except Exception as exc:
                logger.warning("Voice warm-up failed: %s", exc)
        # Preload the local model only when it is the first choice (no cloud key set): it takes
        # ~5 GB of GPU+RAM, which on a 16 GB laptop with a browser open pushes memory to the edge.
        first = brain.providers.available()[:1]
        if first and first[0].local and hasattr(first[0], "warm_up"):
            first[0].warm_up()

    threading.Thread(target=warm_up, name="warm-up", daemon=True).start()

    def say(text: str) -> None:
        """Speak from a background event (timer, reminder, API): TARS snaps to attention."""
        if window is not None:
            window.notify(text)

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
        on_level=lambda level: window.report_mic_level(level) if window else None,
        on_barge_in=lambda: window.barge_in.emit() if window else None,
    )

    def attach_wake_word() -> None:
        model_dir = ensure_vosk_model(models_dir, on_voice_status)
        if model_dir is None:
            return
        try:
            listener.wake = WakeWordDetector(model_dir, wake_word=settings.get("wake_word", "tars"))
            logger.info("Wake word ready: %s", sorted(listener.wake.words))
        except Exception as exc:
            logger.warning("Wake word unavailable: %s", exc)
            on_voice_status("Offline wake word unavailable. Click Start to speak.")

    threading.Thread(target=attach_wake_word, name="wake-word-setup", daemon=True).start()

    # ---- UI ----
    window = MainWindow(assistant=assistant, listener=listener, brain=brain)
    settings_panel = SettingsPanel(listener=listener)
    tray = SystemTray(main_window=window, settings_panel=settings_panel)
    window.open_settings.connect(tray.show_settings)
    settings_panel.saved.connect(window.apply_voice_settings)

    if settings.get("window_visible", True):
        window.show()
    tray.show()

    assistant.on_timer_fired = say
    window.set_speaker(speaker)

    listener.start()

    if settings.get("startup_greeting", True):
        window.speak(greeting())
    else:
        assistant.state.set(AssistantState.IDLE)

    api = None
    if settings.get("api_enabled", False):
        from tars.api import ApiServer

        api = ApiServer(assistant, speak=say, brain=brain)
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
