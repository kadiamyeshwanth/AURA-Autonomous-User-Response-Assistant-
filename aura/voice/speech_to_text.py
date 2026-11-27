from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from aura.voice.audio import SAMPLE_RATE, InputDevice  # noqa: F401  (InputDevice re-exported for callers)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Transcription:
    text: str | None = None
    error: str | None = None


class Transcriber(Protocol):
    """Turns one captured utterance (16 kHz mono int16) into text."""

    name: str

    def transcribe(self, audio: np.ndarray) -> Transcription: ...


class WhisperTranscriber:
    """Offline, accurate: faster-whisper on CPU. The model loads in the background."""

    name = "whisper"

    def __init__(self, models_dir: Path, model_size: str = "base.en", on_status: Callable[[str], None] | None = None) -> None:
        self._models_dir = models_dir
        self._model_size = model_size
        self._on_status = on_status or (lambda _m: None)
        self._model = None
        self._error: str | None = None
        self._ready = threading.Event()
        threading.Thread(target=self._load, name="whisper-load", daemon=True).start()

    def _load(self) -> None:
        try:
            from faster_whisper import WhisperModel

            options = {"device": "cpu", "compute_type": "int8", "download_root": str(self._models_dir)}
            try:
                # Cached model: never touch the network (no revision check on huggingface.co).
                self._model = WhisperModel(self._model_size, local_files_only=True, **options)
            except Exception:
                self._on_status("Preparing offline speech recognition (first run downloads about 150 MB)…")
                self._model = WhisperModel(self._model_size, **options)
            logger.info("Whisper %s ready", self._model_size)
        except Exception as exc:
            self._error = str(exc)
            logger.warning("Whisper unavailable: %s", exc)
        finally:
            self._ready.set()

    @property
    def ready(self) -> bool:
        return self._ready.is_set() and self._model is not None

    def transcribe(self, audio: np.ndarray) -> Transcription:
        if not self._ready.wait(timeout=60) or self._model is None:
            return Transcription(error=f"Offline speech recognition isn't ready: {self._error or 'still loading'}.")
        if len(audio) < SAMPLE_RATE // 4:
            return Transcription(error="I didn't catch that.")
        samples = audio.astype(np.float32) / 32768.0
        try:
            # A vocabulary prompt steers Whisper towards technical spellings (measured on
            # synthetic speech: "Polsker SQL" → "PostgreSQL", "Aura" → "AURA"; +0.3 s).
            segments, _info = self._model.transcribe(
                samples, beam_size=1, language="en", vad_filter=False, condition_on_previous_text=False,
                initial_prompt=_VOCABULARY,
            )
            kept = [s for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -1.0)]
            text = " ".join(segment.text.strip() for segment in kept).strip()
        except Exception as exc:
            return Transcription(error=f"Speech recognition failed: {exc}")
        text = _correct(text)
        if text.lower().strip(" .!?") in _HALLUCINATIONS:
            return Transcription(error="I only heard noise.")
        return Transcription(text=text) if text else Transcription(error="I couldn't make that out.")


_VOCABULARY = ("AURA, TARS, Python, Java, JavaScript, TypeScript, React, Node.js, SQL, PostgreSQL, MongoDB, MySQL, "
               "API, REST, JSON, YAML, GitHub, git, VS Code, Kubernetes, Docker, nginx, linked list, binary search, "
               "algorithm, Ollama, Groq, Linux, Windows.")
# Whisper's classic outputs for silence or noise.
_HALLUCINATIONS = {"thank you", "thanks for watching", "you", "bye", "thank you for watching", ""}
_CORRECTIONS = {r"\bengine ?x\b": "nginx", r"\bpost ?gres ?q ?l\b": "PostgreSQL", r"\bmongo ?d ?b\b": "MongoDB",
                r"\bjava ?script\b": "JavaScript", r"\btype ?script\b": "TypeScript", r"\bnode ?js\b": "Node.js",
                r"\bv ?s ?code\b": "VS Code", r"\bgit ?hub\b": "GitHub", r"\bo ?llama\b": "Ollama"}


def _correct(text: str) -> str:
    import re

    for pattern, fixed in _CORRECTIONS.items():
        text = re.sub(pattern, fixed, text, flags=re.I)
    return text


class VoskTranscriber:
    """Offline, light: full-vocabulary Vosk. Less accurate than Whisper, instant."""

    name = "vosk"

    def __init__(self, model_dir: Path) -> None:
        import vosk

        vosk.SetLogLevel(-1)
        self._model = vosk.Model(str(model_dir))

    def transcribe(self, audio: np.ndarray) -> Transcription:
        import json
        import vosk

        rec = vosk.KaldiRecognizer(self._model, SAMPLE_RATE)
        rec.AcceptWaveform(audio.tobytes())
        text = json.loads(rec.FinalResult()).get("text", "").strip()
        return Transcription(text=text) if text else Transcription(error="I couldn't make that out.")


class GoogleTranscriber:
    """Online fallback through the SpeechRecognition library. Audio leaves the machine."""

    name = "google"

    def __init__(self, language: str = "en-IN") -> None:
        self._language = language

    def transcribe(self, audio: np.ndarray) -> Transcription:
        try:
            import speech_recognition as sr
        except ImportError:
            return Transcription(error="No speech recogniser is installed. Run: python -m pip install -r requirements.txt")
        try:
            text = sr.Recognizer().recognize_google(sr.AudioData(audio.tobytes(), SAMPLE_RATE, 2), language=self._language)
            return Transcription(text=text)
        except sr.UnknownValueError:
            return Transcription(error="I couldn't understand that. Try speaking closer to the microphone.")
        except sr.RequestError:
            return Transcription(error="Speech recognition needs an internet connection right now.")
        except Exception as exc:
            return Transcription(error=f"Speech recognition failed: {exc}")


def build_transcriber(
    models_dir: Path,
    preference: str = "auto",
    *,
    whisper_model: str = "base.en",
    vosk_model_dir: Path | None = None,
    on_status: Callable[[str], None] | None = None,
) -> Transcriber:
    """Best available engine: Whisper (offline) → Vosk (offline) → Google (online)."""
    order = {"auto": ("whisper", "vosk", "google"), "whisper": ("whisper", "vosk", "google"),
             "vosk": ("vosk", "google"), "google": ("google",)}.get(preference, ("whisper", "vosk", "google"))
    for engine in order:
        try:
            if engine == "whisper":
                import faster_whisper  # noqa: F401
                return WhisperTranscriber(models_dir, whisper_model, on_status)
            if engine == "vosk" and vosk_model_dir and vosk_model_dir.exists():
                import vosk  # noqa: F401
                return VoskTranscriber(vosk_model_dir)
            if engine == "google":
                return GoogleTranscriber()
        except ImportError:
            continue
    return GoogleTranscriber()
