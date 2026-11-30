from __future__ import annotations

import io
import json
import logging
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

import numpy as np

from tars.voice.audio import SAMPLE_RATE

logger = logging.getLogger(__name__)

VOSK_MODEL_NAME = "vosk-model-small-en-us-0.15"
VOSK_MODEL_URL = f"https://alphacephei.com/vosk/models/{VOSK_MODEL_NAME}.zip"

# With a restricted grammar the model maps the sound of "TARS" onto the token
# itself, so no mis-hearing aliases are needed (short look-alike aliases only
# add false triggers). "tars" is in the small English model's vocabulary.
DEFAULT_ALIASES = ("tars", "hey tars")
# Real words that sound like the wake word. They are in the grammar so the decoder has
# somewhere better to put them than "tars", but they never count as the wake word.
# Measured with synthesized speech: a lone "Stars." fired the detector in one voice.
SOUND_ALIKES = ("stars", "cars", "guitars", "tar", "bars", "jars")


def ensure_vosk_model(models_dir: Path, on_status: Callable[[str], None] | None = None) -> Path | None:
    """Return the Vosk model directory, downloading it (~40 MB) on first use."""
    target = models_dir / VOSK_MODEL_NAME
    if target.exists():
        return target
    try:
        if on_status:
            on_status("Downloading the offline wake-word model (40 MB)…")
        models_dir.mkdir(parents=True, exist_ok=True)
        data = urllib.request.urlopen(VOSK_MODEL_URL, timeout=120).read()
        zipfile.ZipFile(io.BytesIO(data)).extractall(models_dir)
        logger.info("Vosk model installed at %s", target)
        return target if target.exists() else None
    except Exception as exc:
        logger.warning("Could not download the Vosk model: %s", exc)
        if on_status:
            on_status("Offline wake word unavailable (model download failed). Click Start to speak.")
        return None


class WakeWordDetector:
    """Offline keyword spotting with Vosk and a restricted grammar.

    The recogniser is only allowed to produce the wake-word aliases or
    ``[unk]``, which turns a general speech model into a cheap, private
    keyword spotter: nothing leaves the machine and ordinary speech comes
    back as ``[unk]``.
    """

    def __init__(self, model_dir: Path, wake_word: str = "tars", aliases: tuple[str, ...] = DEFAULT_ALIASES) -> None:
        import vosk

        vosk.SetLogLevel(-1)
        words = {wake_word.lower().strip(), *aliases}
        words.discard("")
        self._words = words
        self._model = vosk.Model(str(model_dir))
        decoys = sorted(set(SOUND_ALIKES) - words)
        self._grammar = json.dumps(sorted(words) + decoys + ["[unk]"])
        self._rec = self._new_recognizer()
        self._since_reset = 0

    def _new_recognizer(self):
        import vosk
        return vosk.KaldiRecognizer(self._model, SAMPLE_RATE, self._grammar)

    @property
    def words(self) -> set[str]:
        return set(self._words)

    def feed(self, frame: np.ndarray) -> bool:
        """Feed one 16 kHz int16 frame; True once the wake word has been said on its own.

        Only a *final* hypothesis (Vosk heard a pause) that is exactly the wake
        phrase counts. A sound-alike inside a sentence ("the stars tonight")
        comes back as "tars [unk]" and is rejected, and partial hypotheses,
        which flicker towards the wake word on similar sounds, are ignored.
        This matches the intended interaction: say "TARS", pause, hear "Yes?",
        then give the command.
        """
        self._since_reset += 1
        if self._rec.AcceptWaveform(frame.tobytes()):
            text = json.loads(self._rec.Result()).get("text", "").strip()
            self._since_reset = 0
            return text in self._words
        if self._since_reset > 600:  # ~18 s without an endpoint: don't let the hypothesis grow forever
            self.reset()
        return False

    def reset(self) -> None:
        self._rec = self._new_recognizer()
        self._since_reset = 0
