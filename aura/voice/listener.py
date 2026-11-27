from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from aura.config.settings import get_settings
from aura.voice.audio import AudioManager, rms
from aura.voice.endpointer import Endpointer
from aura.voice.speech_to_text import Transcriber, Transcription
from aura.voice.wake_word import WakeWordDetector

logger = logging.getLogger(__name__)

Speak = Callable[[str, Callable[[], None]], None]


class VoiceListener:
    """The voice loop: wake word → acknowledgement → one command → text.

    One background thread consumes frames from the shared ``AudioManager``.
    In the idle state frames go to the wake-word detector (if enabled and
    available); a wake word, or ``capture_once`` from the Start button,
    switches to capturing a single utterance which the endpointer trims and
    the transcriber turns into text.

    Callbacks (all invoked on the listener thread; the UI must bridge them):
      on_listening()             capture has begun — show the listening state
      on_command(Transcription)  text (or a readable error) for the assistant
      on_status(str)             progress / problems to show the user
      on_idle()                  capture ended with nothing to act on
      on_level(float)            microphone loudness 0..1 during a capture
    ``speak(text, on_done)`` is used for the "Yes?" acknowledgement; the wake
    detector is muted while AURA talks so it never hears itself.
    """

    def __init__(
        self,
        *,
        audio: AudioManager,
        transcriber: Transcriber,
        wake: WakeWordDetector | None,
        on_listening: Callable[[], None],
        on_command: Callable[[Transcription], None],
        on_thinking: Callable[[], None] | None = None,
        on_speaking: Callable[[], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_idle: Callable[[], None] | None = None,
        speak: Speak | None = None,
        on_level: Callable[[float], None] | None = None,
        on_barge_in: Callable[[], None] | None = None,
    ) -> None:
        self.audio = audio
        self.transcriber = transcriber
        self.wake = wake
        self.on_listening = on_listening
        self.on_command = on_command
        self.on_thinking = on_thinking or (lambda: None)
        self.on_speaking = on_speaking or (lambda: None)
        self.on_status = on_status or (lambda _m: None)
        self.on_idle = on_idle or (lambda: None)
        self.speak = speak
        self.on_level = on_level or (lambda _level: None)  # 0..1 mic loudness while capturing (UI meter)
        self.on_barge_in = on_barge_in   # wake word heard while AURA talks: stop talking, listen
        self._user_muted = False
        self._cancel_capture = threading.Event()
        self.settings = get_settings()

        self._running = False
        self._thread: threading.Thread | None = None
        self._capture_requested = threading.Event()
        self._follow_up_requested = threading.Event()
        self._follow_up_seconds = 5.0
        self._restart_requested = threading.Event()
        self._muted = 0
        self._mute_lock = threading.Lock()
        self._capturing = False
        # Room noise level, tracked while idle so each capture starts with a
        # realistic floor instead of a fixed guess. Fast to fall, slow to rise.
        self._ambient = 300.0

    # ------------------------------------------------------------------ #
    # Control                                                              #
    # ------------------------------------------------------------------ #

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="voice-listener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self.audio.stop()

    def capture_once(self) -> bool:
        """Push-to-talk: capture the next utterance without a wake word."""
        if self._capturing or self._user_muted:
            return False
        self._capture_requested.set()
        return True

    def follow_up(self, seconds: float | None = None) -> None:
        """Keep listening for a few seconds after AURA has answered, no wake word needed.

        Silence is normal here and just returns to idle quietly; speech is
        treated as the next command. Used after every reply to a voice
        command, so "and what about tomorrow?" or "yes" to a confirmation
        doesn't need another "AURA".
        """
        if seconds is not None:
            self._follow_up_seconds = float(seconds)
        if self._follow_up_seconds > 0 and not self._capturing:
            self._follow_up_requested.set()

    def cancel_capture(self) -> None:
        """Stop listening now (the user pressed stop); nothing is transcribed."""
        self._capture_requested.clear()
        self._follow_up_requested.clear()
        if self._capturing:
            self._cancel_capture.set()

    def set_user_muted(self, muted: bool) -> None:
        """The user's microphone mute: no wake word, no capture, until unmuted."""
        self._user_muted = bool(muted)
        if muted:
            self.cancel_capture()

    @property
    def user_muted(self) -> bool:
        return self._user_muted

    def restart_audio(self) -> None:
        """Reopen the microphone (after the user picks a different device)."""
        self._restart_requested.set()

    def mute(self) -> None:
        """Ignore the microphone while AURA is speaking."""
        with self._mute_lock:
            self._muted += 1

    def unmute(self) -> None:
        with self._mute_lock:
            self._muted = max(0, self._muted - 1)
            if self._muted == 0:
                self.audio.drain()
                if self.wake:
                    self.wake.reset()

    @property
    def muted(self) -> bool:
        return self._muted > 0

    @property
    def wake_word_active(self) -> bool:
        return self.wake is not None and bool(self.settings.get("wake_word_enabled", True))

    # ------------------------------------------------------------------ #
    # Loop                                                                 #
    # ------------------------------------------------------------------ #

    def _open_microphone(self) -> bool:
        index = AudioManager.resolve_input_device(self.settings.get("microphone_index"))
        if index is None:
            self.on_status("No microphone found. Connect one, then choose it in Tray → Settings.")
            return False
        try:
            self.audio.start(index)
        except Exception as exc:
            logger.warning("Could not open microphone %s: %s", index, exc)
            self.on_status(f"I couldn't open the microphone: {exc}. Choose another in Tray → Settings.")
            return False
        if self.settings.get("microphone_index") != index:
            self.settings.set("microphone_index", index)
        return True

    def _loop(self) -> None:
        next_retry = 0.0
        while self._running:
            if self._restart_requested.is_set():
                self._restart_requested.clear()
                self.audio.stop()
            if not self.audio.running:
                if time.monotonic() < next_retry:
                    time.sleep(0.2)
                    continue
                if not self._open_microphone():
                    next_retry = time.monotonic() + 5.0
                    continue

            frame = self.audio.read(timeout=0.5)
            if frame is None:
                continue
            try:
                self._handle_frame(frame)
            except Exception:
                # Crash guard: a transcriber, detector or callback failure must
                # not end voice control for the rest of the session.
                logger.exception("Voice loop error; continuing")
                self._capturing = False
                self.on_status("Something went wrong while listening. Try again.")
                self.on_idle()
                time.sleep(0.5)

    def _handle_frame(self, frame) -> None:
        level = rms(frame)
        self._ambient += (level - self._ambient) * (0.2 if level < self._ambient else 0.005)

        if self._capture_requested.is_set():
            self._capture_requested.clear()
            self._follow_up_requested.clear()
            self._capture_and_dispatch(acknowledge=False)
            return
        if self._follow_up_requested.is_set():
            self._follow_up_requested.clear()
            self._capture_and_dispatch(acknowledge=False, follow_up=True)
            return

        if self._user_muted or not self.wake_word_active:
            return
        if self.muted:
            # AURA is talking. With barge-in on, only the wake word gets through:
            # it cuts the speech and starts a capture.
            if not (self.on_barge_in and self.settings.get("barge_in", True)):
                return
            try:
                heard = self.wake.feed(frame)  # type: ignore[union-attr]
            except Exception:
                heard = False
            if heard:
                logger.info("Barge-in: wake word heard while speaking")
                self.on_barge_in()
                with self._mute_lock:
                    self._muted = 0
                self._capture_and_dispatch(acknowledge=False)
            return
        try:
            heard = self.wake.feed(frame)  # type: ignore[union-attr]
        except Exception as exc:
            logger.warning("Wake-word detector failed: %s", exc)
            heard = False
        if heard:
            logger.info("Wake word heard")
            self._capture_and_dispatch(acknowledge=True)

    def _acknowledge(self) -> None:
        ack = str(self.settings.get("wake_ack", "Yes?") or "").strip()
        if not ack or self.speak is None:
            return
        done = threading.Event()
        self.mute()
        self.on_speaking()
        try:
            self.speak(ack, done.set)
            done.wait(timeout=4.0)
        finally:
            self.unmute()
            self.on_listening()

    def _capture_and_dispatch(self, *, acknowledge: bool, follow_up: bool = False) -> None:
        self._capturing = True
        try:
            self.on_listening()
            if acknowledge:
                self._acknowledge()
            self.audio.drain()
            if not follow_up:
                self.on_status("Listening...")

            start_timeout = int(self._follow_up_seconds * 1000) if follow_up else 5_000
            endpointer = Endpointer(noise_floor=self._ambient, start_timeout_ms=start_timeout)
            state = "waiting"
            deadline = time.monotonic() + 20.0  # frames stopped arriving? never hang here
            self._cancel_capture.clear()
            while self._running and state in {"waiting", "speaking"}:
                if self._cancel_capture.is_set():
                    state = "cancelled"
                    break
                frame = self.audio.read(timeout=1.0)
                if frame is None:
                    if time.monotonic() > deadline:
                        state = "timeout"
                    continue
                state = endpointer.process(frame)
                self.on_level(min(1.0, rms(frame) / 3000.0))

            logger.info(
                "Capture %s: %.1f s of speech, peak %.0f, threshold %.0f (floor %.0f)",
                endpointer.ended_by or state, endpointer.speech_seconds, endpointer.peak,
                endpointer.threshold, endpointer.noise_floor,
            )
            if state != "done":
                if state == "cancelled":
                    self.on_status("Stopped listening.")
                elif not follow_up:  # after an answer, silence is the normal case
                    self.on_status("I didn't catch that. Try again.")
                self.on_idle()
                return

            self.on_thinking()
            self.on_status("Processing your command...")
            result = self.transcriber.transcribe(endpointer.audio)
            if result.text:
                logger.info("Heard (%s): %r", getattr(self.transcriber, "name", "?"), result.text)
            self.on_command(result)
        finally:
            self.on_level(0.0)
            self._capturing = False
            if self.wake:
                self.wake.reset()
            self.audio.drain()
