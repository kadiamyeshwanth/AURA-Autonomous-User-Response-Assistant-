from __future__ import annotations

import base64
import logging
import os
import queue
import subprocess
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

logger = logging.getLogger(__name__)

Level = Callable[[float], None]


@dataclass
class _Utterance:
    text: str
    on_finished: Callable[[], None]


class SapiSynthesizer:
    """Windows SAPI in-process (via comtypes): text → 16-bit mono PCM.

    Rendering is far faster than real time (a 5 s sentence takes ~20 ms), and
    having the samples lets AURA play them itself, meter them for lip sync
    and interrupt them. COM objects are created lazily on the calling thread.
    """

    _SAFT_22K_16BIT_MONO = 22
    _SVSF_IS_XML = 8
    # With no explicit choice, prefer a deeper male desktop voice: closer to the TARS register.
    _PREFERRED = ("david", "mark", "george", "james", "guy")

    def __init__(self, voice_hint: str | None = None, rate: int = 0, pitch: int = 0) -> None:
        self._voice_hint = (voice_hint or "").strip().lower()
        self._rate = max(-10, min(10, int(rate)))
        self._pitch = max(-10, min(10, int(pitch)))
        self._voice = None
        self._thread_id: int | None = None

    def _ensure_voice(self):
        if self._voice is not None and self._thread_id == threading.get_ident():
            return self._voice
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        voice = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)  # no generated wrappers: works when frozen
        tokens = list(voice.GetVoices())
        hints = (self._voice_hint,) if self._voice_hint and self._voice_hint != "default" else self._PREFERRED
        chosen = next((t for hint in hints for t in tokens if hint in t.GetDescription().lower()), None)
        if chosen is not None:
            voice.Voice = chosen
        voice.Rate = self._rate
        self._voice = voice
        self._thread_id = threading.get_ident()
        return voice

    @property
    def voice_names(self) -> list[str]:
        try:
            return [token.GetDescription() for token in self._ensure_voice().GetVoices()]
        except Exception:
            return []

    @staticmethod
    def markup(text: str, pitch: int) -> str:
        """SAPI XML: the text, escaped, at the configured pitch."""
        from xml.sax.saxutils import escape

        return f'<pitch absmiddle="{int(pitch)}">{escape(text)}</pitch>'

    def render(self, text: str) -> tuple[np.ndarray, int]:
        import comtypes.client

        voice = self._ensure_voice()
        stream = comtypes.client.CreateObject("SAPI.SpFileStream", dynamic=True)
        stream.Format.Type = self._SAFT_22K_16BIT_MONO
        fd, path = tempfile.mkstemp(suffix=".wav", prefix="aura-tts-")
        os.close(fd)
        try:
            stream.Open(path, 3, False)  # SSFMCreateForWrite
            voice.AudioOutputStream = stream
            voice.Speak(self.markup(text, self._pitch), self._SVSF_IS_XML)
            stream.Close()
            with wave.open(path) as handle:
                rate = handle.getframerate()
                samples = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        return samples, rate


class WindowsTextToSpeech:
    """AURA's voice: a queue of utterances, spoken one at a time.

    ``before``/``after`` bracket every utterance (the listener uses them to
    mute the microphone), ``on_level`` receives the current loudness in
    0..1 about 33 times a second while speaking (TARS's speech gestures), and
    ``on_finished`` for each utterance runs after it has been played.
    Falls back to a PowerShell SAPI process if in-process synthesis fails.
    """

    _SPEECH_FULL_SCALE = 5000.0  # RMS that counts as a fully open mouth

    def __init__(
        self,
        before: Callable[[], None] | None = None,
        after: Callable[[], None] | None = None,
        *,
        on_level: Level | None = None,
        voice: str | None = None,
        rate: int = 0,
        pitch: int = 0,
        character: float = 0,
    ) -> None:
        self._before = before or (lambda: None)
        self._after = after or (lambda: None)
        self._on_level = on_level or (lambda _level: None)
        self._synth = SapiSynthesizer(voice, rate, pitch)
        self._character = float(character)
        self._queue: queue.Queue[_Utterance | None] = queue.Queue()
        self._interrupt = threading.Event()
        self._speaking = threading.Event()
        self._worker = threading.Thread(target=self._run, name="tts", daemon=True)
        self._worker.start()

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def speak_async(self, text: str, on_finished: Callable[[], None]) -> None:
        text = (text or "").strip()
        if not text:
            on_finished()
            return
        self._queue.put(_Utterance(text, on_finished))

    def configure(self, *, voice: str | None = None, rate: int = 0, pitch: int = 0, character: float = 0) -> None:
        """Change the voice live (from the control panel); applies from the next utterance."""
        self._synth = SapiSynthesizer(voice, rate, pitch)
        self._character = float(character)

    @property
    def speaking(self) -> bool:
        return self._speaking.is_set()

    def stop(self) -> None:
        """Cut off the current utterance and drop anything queued."""
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is not None:
                item.on_finished()
        self._interrupt.set()

    def shutdown(self) -> None:
        self.stop()
        self._queue.put(None)

    # ------------------------------------------------------------------ #
    # Worker                                                               #
    # ------------------------------------------------------------------ #

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            self._interrupt.clear()
            self._speaking.set()
            self._before()
            try:
                self._speak(item.text)
            except Exception as exc:  # speech must never take the app down
                logger.warning("Speech failed: %s", exc)
            finally:
                self._on_level(0.0)
                self._speaking.clear()
                self._after()
                try:
                    item.on_finished()
                except Exception as exc:
                    logger.warning("on_finished callback failed: %s", exc)

    def _speak(self, text: str) -> None:
        try:
            samples, rate = self._synthesize(text)
        except Exception as exc:
            logger.warning("In-process SAPI failed (%s); using PowerShell fallback", exc)
            self._speak_via_powershell(text)
            return
        self._play(samples, rate)

    def _synthesize(self, text: str) -> tuple[np.ndarray, int]:
        from aura.voice.voice_fx import tars_voice

        samples, rate = self._synth.render(text)
        return tars_voice(samples, rate, self._character), rate

    def _play(self, samples: np.ndarray, rate: int) -> None:
        import sounddevice as sd

        position = 0
        finished = threading.Event()
        blocksize = max(1, int(rate * 0.03))
        interrupt = self._interrupt
        report = self._on_level
        full_scale = self._SPEECH_FULL_SCALE

        def callback(outdata, frames, _time_info, status):  # PortAudio thread
            nonlocal position
            if status:
                logger.debug("output status: %s", status)
            if interrupt.is_set():
                outdata[:] = 0
                finished.set()
                raise sd.CallbackStop
            chunk = samples[position:position + frames]
            position += frames
            outdata[: len(chunk), 0] = chunk
            if len(chunk) < frames:
                outdata[len(chunk):] = 0
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) / full_scale if len(chunk) else 0.0
            report(min(1.0, level))
            if len(chunk) < frames:
                # Last block queued. finished_callback is unreliable on some
                # Windows host APIs, so completion is signalled from here.
                finished.set()
                raise sd.CallbackStop

        with sd.OutputStream(
            samplerate=rate, channels=1, dtype="int16", blocksize=blocksize, callback=callback,
            latency="low",  # MME's default "high" adds ~1 s of silence per utterance
        ):
            finished.wait(timeout=len(samples) / rate + 5.0)
            # Leaving the context stops the stream gracefully, draining the last block.

    def _speak_via_powershell(self, text: str) -> None:
        # Encoding avoids inserting user-controlled text into PowerShell source.
        encoded_text = base64.b64encode(text.encode("utf-16le")).decode("ascii")
        script = (
            "$text = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('"
            + encoded_text
            + "')); Add-Type -AssemblyName System.Speech; "
            "$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer; $speaker.Speak($text)"
        )
        process = subprocess.Popen(["powershell.exe", "-NoProfile", "-Command", script],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # No samples to meter: a simple open/close so TARS still gestures.
        open_mouth = True
        while process.poll() is None:
            if self._interrupt.is_set():
                process.kill()
                break
            self._on_level(0.6 if open_mouth else 0.1)
            open_mouth = not open_mouth
            time.sleep(0.12)
