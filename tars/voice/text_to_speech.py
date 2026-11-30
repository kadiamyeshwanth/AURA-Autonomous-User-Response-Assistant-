"""TARS's voice: neural synthesis (Kokoro, local) or Windows SAPI, streamed.

Pipeline: text arrives sentence by sentence (``SpeechStream.feed``) while the
model is still writing. A synthesis thread renders the next sentence while
the playback thread plays the current one through a single open audio
stream, so speech starts after the first sentence and has no gaps between
sentences when synthesis keeps up.

One reply = one *group*: ``before`` (mute the mic) runs when its first
audio starts, ``after`` (unmute) and its ``on_finished`` when its last audio
ends, so the microphone isn't toggled between sentences. ``stop()`` cuts
the current audio immediately and drops everything queued; ``pause()`` /
``resume()`` hold and continue mid-sentence.

The voice is fixed by settings (engine, Kokoro voice blend, pace, pitch,
mechanical character), so every reply sounds the same.
"""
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
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from tars.config.paths import tars_home

logger = logging.getLogger(__name__)

Level = Callable[[float], None]
def kokoro_dir() -> Path:
    """Where the Kokoro voice files live. Resolved on call, never at import, so importing this
    module can't touch the data folder (it once migrated ~/.aura during a test run)."""
    return tars_home() / "models" / "kokoro"


# --------------------------------------------------------------------------- #
# Synthesizers                                                                  #
# --------------------------------------------------------------------------- #

class SapiSynthesizer:
    """Windows SAPI in-process (via comtypes): text → 16-bit mono PCM."""

    _SAFT_22K_16BIT_MONO = 22
    _SVSF_IS_XML = 8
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
        voice = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)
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
        fd, path = tempfile.mkstemp(suffix=".wav", prefix="tars-tts-")
        os.close(fd)
        try:
            stream.Open(path, 3, False)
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


def parse_voice_blend(spec: str) -> list[tuple[str, float]]:
    """'am_onyx:0.6,bm_lewis:0.4' → [('am_onyx', 0.6), ('bm_lewis', 0.4)] (weights normalised)."""
    parts = []
    for item in str(spec or "").split(","):
        name, _, weight = item.strip().partition(":")
        if name:
            try:
                parts.append((name.strip(), float(weight) if weight else 1.0))
            except ValueError:
                parts.append((name.strip(), 1.0))
    total = sum(w for _, w in parts) or 1.0
    return [(n, w / total) for n, w in parts] or [("am_onyx", 1.0)]


class KokoroSynthesizer:
    """Kokoro-82M (ONNX, CPU): natural neural speech, fully offline.

    The voice is a fixed weighted blend of Kokoro's male voices: an original
    identity that stays identical across replies. Pitch is lowered without
    changing duration (synthesise faster, then resample). 4 intra-op threads
    measured fastest on a hybrid P/E-core laptop CPU.
    """

    RATE = 24_000
    _shared: dict[str, object] = {}
    _load_lock = threading.Lock()

    def __init__(self, voice: str = "am_onyx:0.6,bm_lewis:0.4", rate: int = 0, pitch: int = 0,
                 model_dir: Path | None = None) -> None:
        self._blend = parse_voice_blend(voice)
        self._speed = max(0.6, min(1.5, 1.0 + 0.04 * int(rate)))
        self._pitch_factor = 2 ** (max(-10, min(10, int(pitch))) / 24)     # -2 → ~6% lower
        self._dir = model_dir or kokoro_dir()
        self._style = None

    @classmethod
    def available(cls, model_dir: Path | None = None) -> bool:
        d = model_dir or kokoro_dir()
        try:
            import kokoro_onnx  # noqa: F401
        except ImportError:
            return False
        return (d / "kokoro-v1.0.onnx").exists() and (d / "voices-v1.0.bin").exists()

    def _engine(self):
        key = str(self._dir)
        with self._load_lock:
            engine = self._shared.get(key)
            if engine is None:
                import onnxruntime as ort
                from kokoro_onnx import Kokoro

                logging.getLogger("phonemizer").setLevel(logging.ERROR)   # harmless "words count mismatch" noise

                options = ort.SessionOptions()
                options.intra_op_num_threads = 4
                options.inter_op_num_threads = 1
                options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                session = ort.InferenceSession(str(self._dir / "kokoro-v1.0.onnx"), options,
                                               providers=["CPUExecutionProvider"])
                engine = Kokoro.from_session(session, str(self._dir / "voices-v1.0.bin"))
                started = time.perf_counter()
                engine.create("Ready.", voice="am_onyx", lang="en-us")        # warm the graph
                logger.info("Kokoro voice ready (warm-up %.2fs)", time.perf_counter() - started)
                self._shared[key] = engine
            return engine

    def warm_up(self) -> None:
        self._engine()

    def _voice_style(self):
        if self._style is None:
            engine = self._engine()
            style = None
            for name, weight in self._blend:
                part = engine.get_voice_style(name) * weight
                style = part if style is None else style + part
            self._style = style
        return self._style

    def render(self, text: str) -> tuple[np.ndarray, int]:
        engine = self._engine()
        audio, rate = engine.create(text, voice=self._voice_style(), speed=self._speed / self._pitch_factor,
                                    lang="en-us")
        audio = np.asarray(audio, dtype=np.float32)
        if abs(self._pitch_factor - 1.0) > 1e-3 and len(audio):
            n = int(len(audio) / self._pitch_factor)
            audio = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
        return np.clip(audio * 32767, -32768, 32767).astype(np.int16), int(rate)

    @property
    def voice_names(self) -> list[str]:
        try:
            return sorted(v for v in self._engine().get_voices() if v[:2] in ("am", "bm", "af", "bf"))
        except Exception:
            return []


def build_synthesizer(settings) -> object:
    engine = str(settings.get("tts_engine", "kokoro")).lower()
    rate = int(settings.get("tts_rate", -1) or 0)
    pitch = int(settings.get("voice_pitch", -2) or 0)
    if engine == "kokoro" and KokoroSynthesizer.available():
        return KokoroSynthesizer(str(settings.get("kokoro_voice", "am_onyx:0.6,bm_lewis:0.4")), rate, pitch)
    if engine == "kokoro":
        logger.warning("Kokoro voice files not found in %s; using Windows SAPI", kokoro_dir())
    return SapiSynthesizer(settings.get("tts_voice", "default"), rate, pitch)


# --------------------------------------------------------------------------- #
# Speaker                                                                       #
# --------------------------------------------------------------------------- #

@dataclass
class _Group:
    on_finished: Callable[[], None]
    created: float = field(default_factory=time.perf_counter)
    queued: int = 0
    played: int = 0
    closed: bool = False
    started: bool = False
    done: bool = False


@dataclass
class _Chunk:
    text: str
    group: _Group
    generation: int


class SpeechStream:
    """One reply being spoken while it is still being written."""

    def __init__(self, speaker: Speaker, group: _Group) -> None:
        self._speaker = speaker
        self._group = group

    def feed(self, text: str) -> None:
        self._speaker._enqueue(text, self._group)

    def close(self) -> None:
        self._speaker._close_group(self._group)


class Speaker:
    """Queued, pipelined, interruptible speech. Thread-safe."""

    _SPEECH_FULL_SCALE = 5000.0     # RMS that counts as fully "open" (drives TARS's speech gestures)

    def __init__(self, before: Callable[[], None] | None = None, after: Callable[[], None] | None = None, *,
                 on_level: Level | None = None, synthesizer=None, character: float = 0,
                 voice: str | None = None, rate: int = 0, pitch: int = 0) -> None:
        self._before = before or (lambda: None)
        self._after = after or (lambda: None)
        self._on_level = on_level or (lambda _level: None)
        self._synth = synthesizer or SapiSynthesizer(voice, rate, pitch)
        self._character = float(character)
        self._lock = threading.RLock()
        self._text_q: queue.Queue[_Chunk | None] = queue.Queue()
        self._audio_q: queue.Queue[tuple[_Chunk, np.ndarray | None, int] | None] = queue.Queue(maxsize=3)
        self._generation = 0
        self._interrupt = threading.Event()
        self._paused = threading.Event()
        self._speaking = threading.Event()
        self._groups: list[_Group] = []
        self.on_first_audio: Callable[[float], None] | None = None   # seconds from group creation
        self._out = None            # the open output stream (playback thread only)
        self._out_rate = 0
        threading.Thread(target=self._synth_loop, name="tts-synth", daemon=True).start()
        threading.Thread(target=self._play_loop, name="tts-play", daemon=True).start()

    # ---- public API ---------------------------------------------------------

    def stream(self, on_finished: Callable[[], None] | None = None) -> SpeechStream:
        group = _Group(on_finished or (lambda: None))
        with self._lock:
            self._groups.append(group)
        return SpeechStream(self, group)

    def speak_async(self, text: str, on_finished: Callable[[], None]) -> None:
        """Speak one complete text (split into sentences for a quick start)."""
        from tars.voice.speech_text import SentenceChunker

        stream = self.stream(on_finished)
        chunker = SentenceChunker()
        for piece in chunker.feed(text) + chunker.flush():
            stream.feed(piece)
        stream.close()

    def configure(self, *, synthesizer=None, character: float | None = None, voice: str | None = None,
                  rate: int = 0, pitch: int = 0) -> None:
        """Change the voice live; applies from the next sentence."""
        self._synth = synthesizer or SapiSynthesizer(voice, rate, pitch)
        if character is not None:
            self._character = float(character)

    @property
    def speaking(self) -> bool:
        with self._lock:
            return self._speaking.is_set() or any(not g.done for g in self._groups if g.queued)

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def stop(self) -> None:
        """Cut the current audio now and drop everything queued."""
        with self._lock:
            self._generation += 1
            self._interrupt.set()
            self._paused.clear()
            groups, self._groups = self._groups, []
        for q in (self._text_q, self._audio_q):
            while True:
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
        for g in groups:
            self._finish_group(g)

    def shutdown(self) -> None:
        self.stop()
        self._text_q.put(None)

    # ---- internals ----------------------------------------------------------

    def _enqueue(self, text: str, group: _Group) -> None:
        text = (text or "").strip()
        if not text or group.done:
            return
        with self._lock:
            group.queued += 1
            generation = self._generation
        self._text_q.put(_Chunk(text, group, generation))

    def _close_group(self, group: _Group) -> None:
        with self._lock:
            group.closed = True
            finished = group.played >= group.queued
        if finished:
            self._finish_group(group)

    def _finish_group(self, group: _Group) -> None:
        with self._lock:
            if group.done:
                return
            group.done = True
            started = group.started
            if group in self._groups:
                self._groups.remove(group)
        if started:
            self._on_level(0.0)
            try:
                self._after()
            except Exception as exc:
                logger.warning("after-speech hook failed: %s", exc)
        try:
            group.on_finished()
        except Exception as exc:
            logger.warning("on_finished callback failed: %s", exc)

    def _synth_loop(self) -> None:
        while True:
            chunk = self._text_q.get()
            if chunk is None:
                self._audio_q.put(None)
                return
            if chunk.generation != self._generation or chunk.group.done:
                continue
            try:
                samples, rate = self._synthesize(chunk.text)
            except Exception as exc:
                logger.warning("Speech synthesis failed (%s); using the PowerShell voice", exc)
                samples, rate = None, 0
            if chunk.generation != self._generation:
                continue
            self._audio_q.put((chunk, samples, rate))

    def _play_loop(self) -> None:
        while True:
            try:
                item = self._audio_q.get(timeout=0.6)
            except queue.Empty:
                self._close_output()        # idle: release the audio device
                continue
            if item is None:
                self._close_output()
                return
            chunk, samples, rate = item
            group = chunk.group
            if chunk.generation != self._generation or group.done:
                continue
            if not group.started:
                group.started = True
                self._interrupt.clear()
                try:
                    self._before()
                except Exception as exc:
                    logger.warning("before-speech hook failed: %s", exc)
                waited = time.perf_counter() - group.created
                logger.info("First audio after %.2fs", waited)
                if self.on_first_audio:
                    self.on_first_audio(waited)
            self._speaking.set()
            try:
                if samples is None:
                    self._speak_via_powershell(chunk.text)
                else:
                    self._play(samples, rate)
            except Exception as exc:
                logger.warning("Playback failed: %s", exc)
            finally:
                self._speaking.clear()
            with self._lock:
                group.played += 1
                finished = group.closed and group.played >= group.queued
            if finished and chunk.generation == self._generation:
                self._finish_group(group)

    def _synthesize(self, text: str) -> tuple[np.ndarray, int]:
        from tars.voice.voice_fx import tars_voice

        samples, rate = self._synth.render(text)
        return tars_voice(samples, rate, self._character), rate

    def _play(self, samples: np.ndarray, rate: int) -> None:
        out = self._output(rate)
        block = max(1, int(rate * 0.03))
        full = self._SPEECH_FULL_SCALE
        position = 0
        while position < len(samples):
            if self._interrupt.is_set():
                self._close_output()        # drop what's buffered: stop means now
                return
            if self._paused.is_set():
                self._on_level(0.0)
                time.sleep(0.03)
                continue
            chunk = samples[position:position + block]
            position += block
            self._on_level(min(1.0, float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) / full))
            out.write(chunk.reshape(-1, 1))
        # A short tail of silence so the last syllable isn't clipped by the device buffer.
        out.write(np.zeros((int(rate * 0.06), 1), dtype=np.int16))

    def _output(self, rate: int):
        import sounddevice as sd

        if self._out is None or self._out_rate != rate:
            self._close_output()
            self._out = sd.OutputStream(samplerate=rate, channels=1, dtype="int16", latency="low")
            self._out.start()
            self._out_rate = rate
        return self._out

    def _close_output(self) -> None:
        out, self._out = self._out, None
        if out is not None:
            try:
                out.abort() if self._interrupt.is_set() else out.stop()
                out.close()
            except Exception:
                pass

    def _speak_via_powershell(self, text: str) -> None:
        encoded_text = base64.b64encode(text.encode("utf-16le")).decode("ascii")
        script = (
            "$text = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('"
            + encoded_text
            + "')); Add-Type -AssemblyName System.Speech; "
            "$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer; $speaker.Speak($text)"
        )
        process = subprocess.Popen(["powershell.exe", "-NoProfile", "-Command", script],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        open_mouth = True
        while process.poll() is None:
            if self._interrupt.is_set():
                process.kill()
                break
            self._on_level(0.6 if open_mouth else 0.1)
            open_mouth = not open_mouth
            time.sleep(0.12)


# Older name, kept for callers and tests.
WindowsTextToSpeech = Speaker
