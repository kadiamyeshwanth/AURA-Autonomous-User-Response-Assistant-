from __future__ import annotations

import numpy as np

from aura.voice.audio import FRAME_MS, rms


class Endpointer:
    """Decides where one spoken command starts and ends, frame by frame.

    Energy-based with an adaptive noise floor: speech begins when a couple of
    frames exceed the floor by a margin, and ends after ``silence_ms`` of
    quiet. A short pre-roll is kept so the first syllable isn't clipped.
    Returns one of ``waiting``, ``speaking``, ``done`` or ``timeout`` from
    ``process``; the captured utterance is in ``audio`` once done.
    """

    def __init__(
        self,
        *,
        silence_ms: int = 800,
        max_ms: int = 10_000,
        start_timeout_ms: int = 5_000,
        min_speech_ms: int = 250,
        pre_roll_ms: int = 300,
        min_threshold: float = 350.0,
        margin: float = 2.5,
    ) -> None:
        self._silence_ms = silence_ms
        self._max_ms = max_ms
        self._start_timeout_ms = start_timeout_ms
        self._min_speech_ms = min_speech_ms
        self._pre_roll_frames = max(1, pre_roll_ms // FRAME_MS)
        self._min_threshold = min_threshold
        self._margin = margin

        self._noise = min_threshold / margin
        self._pre_roll: list[np.ndarray] = []
        self._speech: list[np.ndarray] = []
        self._started = False
        self._elapsed_ms = 0
        self._speech_ms = 0
        self._quiet_ms = 0
        self._loud_streak = 0

    @property
    def threshold(self) -> float:
        return max(self._min_threshold, self._noise * self._margin)

    @property
    def audio(self) -> np.ndarray:
        parts = self._speech if self._started else []
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.int16)

    def process(self, frame: np.ndarray) -> str:
        self._elapsed_ms += FRAME_MS
        level = rms(frame)
        loud = level > self.threshold

        if not self._started:
            if loud:
                self._loud_streak += 1
            else:
                self._loud_streak = 0
                # Track the room's noise level while nobody is talking.
                self._noise = 0.9 * self._noise + 0.1 * level
            self._pre_roll.append(frame)
            if len(self._pre_roll) > self._pre_roll_frames:
                self._pre_roll.pop(0)
            if self._loud_streak >= 2:
                self._started = True
                self._speech = list(self._pre_roll)
                self._speech_ms = self._loud_streak * FRAME_MS
                return "speaking"
            if self._elapsed_ms >= self._start_timeout_ms:
                return "timeout"
            return "waiting"

        self._speech.append(frame)
        if loud:
            self._speech_ms += FRAME_MS
            self._quiet_ms = 0
        else:
            self._quiet_ms += FRAME_MS

        if self._quiet_ms >= self._silence_ms and self._speech_ms >= self._min_speech_ms:
            return "done"
        if self._elapsed_ms >= self._max_ms:
            return "done"
        return "speaking"
