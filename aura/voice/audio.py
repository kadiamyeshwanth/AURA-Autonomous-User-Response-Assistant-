from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass

import numpy as np

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16_000   # everything downstream (wake word, Whisper, Vosk) wants 16 kHz mono int16
FRAME_MS = 30
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000


@dataclass(frozen=True)
class InputDevice:
    index: int
    name: str


def resample(samples: np.ndarray, source_rate: int, target_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Linear-interpolation resample of int16 samples. Good enough for speech."""
    if source_rate == target_rate or len(samples) == 0:
        return samples.astype(np.int16, copy=False)
    count = int(round(len(samples) * target_rate / source_rate))
    positions = np.arange(count) * (source_rate / target_rate)
    return np.interp(positions, np.arange(len(samples)), samples.astype(np.float32)).astype(np.int16)


def rms(frame: np.ndarray) -> float:
    if len(frame) == 0:
        return 0.0
    return float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))


class AudioManager:
    """The one owner of the microphone.

    Opens a single input stream and hands out 30 ms frames of 16 kHz mono
    int16 audio through ``read``. Everything that listens (wake word,
    push-to-talk, command capture) consumes from here, so two subsystems can
    never fight over the device — the cause of the "Stream closed" errors in
    earlier logs.
    """

    def __init__(self) -> None:
        self._frames: queue.Queue[np.ndarray] = queue.Queue(maxsize=400)  # ~12 s of audio
        self._stream = None
        self._device_index: int | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # Devices                                                              #
    # ------------------------------------------------------------------ #

    @staticmethod
    def input_devices() -> list[InputDevice]:
        try:
            import sounddevice as sd
            return [
                InputDevice(i, str(d["name"]))
                for i, d in enumerate(sd.query_devices())
                if d["max_input_channels"] > 0
            ]
        except Exception:
            return []

    @classmethod
    def resolve_input_device(cls, preferred_index: int | None) -> int | None:
        """A usable input index: the saved one, else Windows' default, else the first input."""
        devices = cls.input_devices()
        valid = {device.index for device in devices}
        if preferred_index in valid:
            return preferred_index
        try:
            import sounddevice as sd
            default_input = int(sd.default.device[0])
            if default_input in valid:
                return default_input
        except Exception:
            pass
        return devices[0].index if devices else None

    @classmethod
    def device_name(cls, index: int | None) -> str:
        return next((d.name for d in cls.input_devices() if d.index == index), "microphone")

    # ------------------------------------------------------------------ #
    # Stream                                                               #
    # ------------------------------------------------------------------ #

    @property
    def running(self) -> bool:
        return self._stream is not None

    @property
    def device_index(self) -> int | None:
        return self._device_index

    def start(self, device_index: int) -> None:
        """Open the microphone at its native rate; frames arrive resampled to 16 kHz."""
        import sounddevice as sd

        with self._lock:
            self._close()
            info = sd.query_devices(device_index, "input")
            native_rate = int(info["default_samplerate"]) or SAMPLE_RATE
            blocksize = native_rate * FRAME_MS // 1000

            def callback(indata, frames, time_info, status):  # PortAudio thread
                if status:
                    logger.debug("audio status: %s", status)
                frame = resample(indata[:, 0].copy(), native_rate)
                try:
                    self._frames.put_nowait(frame)
                except queue.Full:
                    # Consumer stalled: drop the oldest frame rather than block PortAudio.
                    try:
                        self._frames.get_nowait()
                        self._frames.put_nowait(frame)
                    except (queue.Empty, queue.Full):
                        pass

            self._stream = sd.InputStream(
                device=device_index, channels=1, dtype="int16",
                samplerate=native_rate, blocksize=blocksize, callback=callback,
            )
            self._stream.start()
            self._device_index = device_index
            logger.info("Microphone open: %s @ %d Hz", info["name"], native_rate)

    def stop(self) -> None:
        with self._lock:
            self._close()

    def _close(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception as exc:  # closing a dead stream must never propagate
                logger.debug("closing stream: %s", exc)
            self._stream = None
        self.drain()

    def read(self, timeout: float = 0.5) -> np.ndarray | None:
        """Next 30 ms frame, or None if nothing arrived within *timeout*."""
        try:
            return self._frames.get(timeout=timeout)
        except queue.Empty:
            return None

    def drain(self) -> None:
        """Discard buffered audio, e.g. after AURA has spoken so it doesn't hear itself."""
        while True:
            try:
                self._frames.get_nowait()
            except queue.Empty:
                return
