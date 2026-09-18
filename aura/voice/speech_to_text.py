from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

from aura.config.settings import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Transcription:
    text: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class InputDevice:
    index: int
    name: str


class PushToTalkRecognizer:
    """Capture one command from an explicitly selected microphone."""

    @staticmethod
    def input_devices() -> list[InputDevice]:
        try:
            import sounddevice as sd
            return [InputDevice(i, str(d["name"])) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]
        except Exception:
            return []

    @classmethod
    def resolve_input_device(cls, preferred_index: int | None) -> int | None:
        """Return a usable input index, preferring the saved device.

        AURA must never require the user to manually configure an index before
        its first voice test.  Windows' default input is used when available,
        then the first physical input device is used as a final fallback.
        """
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

    def listen(self, device_index: int, seconds: int = 5) -> Transcription:
        try:
            import numpy  # noqa: F401
            import sounddevice as sd
            import speech_recognition as sr
        except ImportError:
            return Transcription(error="Voice setup is incomplete. Run: python -m pip install -r requirements.txt, then restart AURA.")
        try:
            device = sd.query_devices(device_index, "input")
            rate = int(device["default_samplerate"])
            audio = sd.rec(int(seconds * rate), samplerate=rate, channels=1, dtype="int16", device=device_index, blocking=True)
            text = sr.Recognizer().recognize_google(sr.AudioData(audio.tobytes(), rate, 2), language="en-IN")
            return Transcription(text=text)
        except sr.UnknownValueError:
            return Transcription(error="I couldn't understand that. Try speaking closer to the microphone.")
        except sr.RequestError:
            return Transcription(error="Speech recognition needs an internet connection right now.")
        except Exception as exc:
            return Transcription(error=f"I couldn't use that microphone: {exc}")


class ContinuousListener:
    """Wake-word listener that reports and retries device/service failures."""

    def __init__(self, on_wake: callable, on_command: callable, on_status: callable | None = None) -> None:
        self.settings = get_settings()
        self.on_wake, self.on_command = on_wake, on_command
        self.on_status = on_status or (lambda _message: None)
        self._running = False
        self._thread: threading.Thread | None = None
        self._manual_trigger = False

    def trigger_manual_listen(self) -> None:
        self._manual_trigger = True

    def start(self) -> None:
        if not self._running:
            self._running = True
            self._thread = threading.Thread(target=self._listen_loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._running = False

    def _report(self, message: str) -> None:
        logger.warning("Voice listener: %s", message)
        self.on_status(message)

    @staticmethod
    def _speech_recognition_device_index(selected_index: int | None, sr) -> int | None:
        """Translate sounddevice's index space to SpeechRecognition/PyAudio.

        The settings panel lists devices through sounddevice, while
        ``sr.Microphone`` uses PyAudio's independent device indexes. Matching
        by name prevents an apparently valid selection from opening a different
        input (or an output-loopback device).
        """
        if selected_index is None:
            return None
        try:
            import sounddevice as sd
            selected_name = str(sd.query_devices(selected_index, "input")["name"]).lower()
            names = sr.Microphone.list_microphone_names()
            for index, name in enumerate(names):
                candidate = name.lower()
                if selected_name in candidate or candidate in selected_name:
                    return index
        except Exception:
            pass
        return None

    def _listen_loop(self) -> None:
        try:
            import pyaudio  # noqa: F401
            import speech_recognition as sr
        except ImportError:
            self._report("Wake-word listening needs PyAudio and SpeechRecognition. Click Start after installing requirements.")
            return

        recognizer = sr.Recognizer()
        recognizer.energy_threshold = 400
        recognizer.dynamic_energy_threshold = True
        while self._running:
            if not self.settings.get("wake_word_enabled", True) and not self._manual_trigger:
                time.sleep(0.5)
                continue
            try:
                selected = self.settings.get("microphone_index")
                mic_index = self._speech_recognition_device_index(selected, sr)
                with sr.Microphone(device_index=mic_index) as source:
                    recognizer.adjust_for_ambient_noise(source, duration=0.35)
                    while self._running:
                        try:
                            if self._manual_trigger:
                                self._manual_trigger = False
                                activated = True
                            else:
                                audio = recognizer.listen(source, timeout=1, phrase_time_limit=3)
                                heard = recognizer.recognize_google(audio, language="en-IN").lower()
                                activated = any(word in heard for word in ("aura", "ara", "ora"))
                            if not activated:
                                continue
                            self.on_wake()
                            command_audio = recognizer.listen(source, timeout=4, phrase_time_limit=10)
                            command = recognizer.recognize_google(command_audio, language="en-IN")
                            self.on_command(Transcription(text=command))
                        except sr.WaitTimeoutError:
                            continue
                        except sr.UnknownValueError:
                            continue
                        except sr.RequestError as exc:
                            self._report(f"Wake-word recognition needs internet access: {exc}")
                            time.sleep(2)
            except Exception as exc:
                self._report(f"I couldn't use the selected microphone: {exc}. Choose one in Tray → Settings.")
                time.sleep(2)
