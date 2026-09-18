from __future__ import annotations

from collections import deque

import numpy as np

from aura.voice.audio import FRAME_MS, rms


class Endpointer:
    """Decides where one spoken command starts and ends, frame by frame.

    Energy-based with an adaptive noise floor. Speech begins when a few
    consecutive frames rise well above the floor; it ends when most frames
    in the trailing ``silence_ms`` window are quiet again — "most", not all,
    because real rooms have keyboard clicks and fan spikes that would
    otherwise keep a capture alive until the maximum length. A short
    pre-roll is kept so the first syllable isn't clipped.

    ``process`` returns ``waiting``, ``speaking``, ``done`` or ``timeout``;
    the captured utterance is in ``audio`` once done.
    """

    def __init__(
        self,
        *,
        noise_floor: float | None = None,
        silence_ms: int = 800,
        max_ms: int = 10_000,
        start_timeout_ms: int = 5_000,
        min_speech_ms: int = 250,
        pre_roll_ms: int = 300,
        min_threshold: float = 400.0,
        margin: float = 3.0,
        start_frames: int = 3,
        silence_tolerance: float = 0.25,
    ) -> None:
        self._silence_frames = max(1, silence_ms // FRAME_MS)
        self._max_ms = max_ms
        self._start_timeout_ms = start_timeout_ms
        self._min_speech_ms = min_speech_ms
        self._pre_roll_frames = max(1, pre_roll_ms // FRAME_MS)
        self._min_threshold = min_threshold
        self._margin = margin
        self._start_frames = start_frames
        self._silence_tolerance = silence_tolerance

        self._noise = noise_floor if noise_floor is not None else min_threshold / margin
        self._pre_roll: deque[np.ndarray] = deque(maxlen=self._pre_roll_frames)
        self._recent_loud: deque[bool] = deque(maxlen=self._silence_frames)
        self._speech: list[np.ndarray] = []
        self._started = False
        self._elapsed_ms = 0
        self._speech_ms = 0
        self._loud_streak = 0
        self.peak = 0.0
        self.ended_by = ""

    @property
    def threshold(self) -> float:
        return max(self._min_threshold, self._noise * self._margin)

    @property
    def noise_floor(self) -> float:
        return self._noise

    @property
    def audio(self) -> np.ndarray:
        return np.concatenate(self._speech) if self._started and self._speech else np.zeros(0, dtype=np.int16)

    @property
    def speech_seconds(self) -> float:
        return self._speech_ms / 1000

    def _track_noise(self, level: float) -> None:
        # Follows the room's average level while idle (not its quietest frame,
        # which would put the threshold under the noise) and never rises while
        # someone is talking.
        if level < self._noise:
            self._noise += (level - self._noise) * 0.05
        elif not self._started:
            self._noise += (level - self._noise) * 0.05

    def _discard_false_start(self) -> None:
        self._started = False
        self._speech = []
        self._recent_loud.clear()
        self._loud_streak = 0
        self._speech_ms = 0

    def process(self, frame: np.ndarray) -> str:
        self._elapsed_ms += FRAME_MS
        level = rms(frame)
        loud = level > self.threshold
        self._track_noise(level)
        if self._started or loud:
            self.peak = max(self.peak, level)

        if not self._started:
            self._loud_streak = self._loud_streak + 1 if loud else 0
            self._pre_roll.append(frame)
            if self._loud_streak >= self._start_frames:
                self._started = True
                self._speech = list(self._pre_roll)
                self._speech_ms = self._loud_streak * FRAME_MS
                self._recent_loud.extend([True] * self._loud_streak)
                return "speaking"
            if self._elapsed_ms >= self._start_timeout_ms:
                self.ended_by = "timeout"
                return "timeout"
            return "waiting"

        self._speech.append(frame)
        self._recent_loud.append(loud)
        if loud:
            self._speech_ms += FRAME_MS

        window_full = len(self._recent_loud) == self._silence_frames
        mostly_quiet = window_full and sum(self._recent_loud) <= self._silence_tolerance * self._silence_frames
        if mostly_quiet:
            if self._speech_ms >= self._min_speech_ms:
                self.ended_by = "silence"
                return "done"
            # A click or cough, not a command: forget it and keep waiting.
            self._discard_false_start()
            if self._elapsed_ms >= self._start_timeout_ms:
                self.ended_by = "timeout"
                return "timeout"
            return "waiting"
        if self._elapsed_ms >= self._max_ms:
            self.ended_by = "max length"
            return "done"
        return "speaking"
