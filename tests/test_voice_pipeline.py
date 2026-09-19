"""Voice pipeline: endpointer, resampling, wake word, and the listener loop with fakes."""
from __future__ import annotations

import queue
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from aura.voice.audio import FRAME_SAMPLES, SAMPLE_RATE, AudioManager, resample
from aura.voice.endpointer import Endpointer
from aura.voice.listener import VoiceListener
from aura.voice.speech_to_text import Transcription
from support import IsolatedAuraTestCase

VOSK_MODEL = Path.home() / ".aura" / "models" / "vosk-model-small-en-us-0.15"


def quiet(frames: int) -> list[np.ndarray]:
    rng = np.random.default_rng(0)
    return [rng.integers(-40, 40, FRAME_SAMPLES, dtype=np.int16) for _ in range(frames)]


def loud(frames: int) -> list[np.ndarray]:
    t = np.arange(FRAME_SAMPLES) / SAMPLE_RATE
    tone = (np.sin(2 * np.pi * 220 * t) * 6000).astype(np.int16)
    return [tone.copy() for _ in range(frames)]


def noisy(frames: int, level: int = 450, spike_every: int = 7) -> list[np.ndarray]:
    """A real room: steady noise around *level* RMS with occasional clicks."""
    rng = np.random.default_rng(1)
    out = []
    for i in range(frames):
        frame = rng.normal(0, level, FRAME_SAMPLES).astype(np.int16)
        if spike_every and i % spike_every == 0:
            frame[:40] = 9000
        out.append(frame)
    return out


class EndpointerTests(unittest.TestCase):
    def run_frames(self, frames):
        ep = Endpointer()
        state = "waiting"
        for frame in frames:
            state = ep.process(frame)
            if state in {"done", "timeout"}:
                break
        return state, ep

    def test_speech_then_silence_is_one_utterance_with_pre_roll(self):
        state, ep = self.run_frames(quiet(10) + loud(20) + quiet(40))
        self.assertEqual(state, "done")
        # 20 loud frames + up to 300 ms pre-roll + ~800 ms trailing silence
        self.assertGreaterEqual(len(ep.audio), 20 * FRAME_SAMPLES)
        self.assertLess(len(ep.audio), 70 * FRAME_SAMPLES)

    def test_no_speech_times_out(self):
        state, _ = self.run_frames(quiet(200))
        self.assertEqual(state, "timeout")

    def test_a_single_click_does_not_start_capture(self):
        state, _ = self.run_frames(quiet(5) + loud(1) + quiet(200))
        self.assertEqual(state, "timeout")

    def test_long_speech_is_cut_at_the_maximum(self):
        state, ep = self.run_frames(loud(500))
        self.assertEqual(state, "done")
        self.assertLessEqual(len(ep.audio), 340 * FRAME_SAMPLES)
        self.assertEqual(ep.ended_by, "max length")

    def test_noisy_room_still_ends_on_silence(self):
        """Ambient ~450 RMS with clicks used to keep the capture alive to the 10 s cap."""
        ep = Endpointer(noise_floor=450)
        state = "waiting"
        for frame in noisy(10) + loud(25) + noisy(60):
            state = ep.process(frame)
            if state in {"done", "timeout"}:
                break
        self.assertEqual(state, "done")
        self.assertEqual(ep.ended_by, "silence")
        self.assertLess(len(ep.audio), 70 * FRAME_SAMPLES)

    def test_a_short_burst_is_discarded_and_real_speech_still_captured(self):
        ep = Endpointer(noise_floor=450)
        state = "waiting"
        for frame in noisy(5) + loud(4) + noisy(40) + loud(25) + noisy(60):
            state = ep.process(frame)
            if state in {"done", "timeout"}:
                break
        self.assertEqual(state, "done")
        self.assertEqual(ep.ended_by, "silence")
        self.assertGreaterEqual(ep.speech_seconds, 0.6)  # the 25-frame utterance, not the 4-frame click

    def test_noisy_room_does_not_start_capture_by_itself(self):
        ep = Endpointer(noise_floor=450)
        state = "waiting"
        for frame in noisy(200):
            state = ep.process(frame)
            if state in {"done", "timeout"}:
                break
        self.assertEqual(state, "timeout")


class ResampleTests(unittest.TestCase):
    def test_48k_to_16k_keeps_duration_and_shape(self):
        src = (np.sin(np.arange(48_000) / 40) * 1000).astype(np.int16)  # 1 s @ 48 kHz
        out = resample(src, 48_000)
        self.assertEqual(out.dtype, np.int16)
        self.assertEqual(len(out), 16_000)

    def test_same_rate_is_a_no_op(self):
        src = np.arange(100, dtype=np.int16)
        self.assertIs(resample(src, SAMPLE_RATE).dtype, src.dtype)
        self.assertEqual(len(resample(src, SAMPLE_RATE)), 100)


@unittest.skipUnless(VOSK_MODEL.exists(), "Vosk model not installed")
class WakeWordTests(unittest.TestCase):
    """Uses the real model on speech synthesised by Windows SAPI."""

    @classmethod
    def setUpClass(cls):
        import base64
        import subprocess
        import tempfile
        import wave

        try:
            import vosk  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("vosk not installed")
        from aura.voice.wake_word import WakeWordDetector

        cls.detector = WakeWordDetector(VOSK_MODEL)
        cls.samples = {}
        for key, text in {"wake": "Aura", "hey": "Hey Aura", "other": "Open the calculator please",
                          "trap": "Or a coffee"}.items():
            path = Path(tempfile.mkdtemp()) / f"{key}.wav"
            encoded = base64.b64encode(text.encode("utf-16le")).decode()
            script = (
                f"$t=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('{encoded}'));"
                "Add-Type -AssemblyName System.Speech;$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                "$fmt=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono);"
                f"$s.SetOutputToWaveFile('{path.as_posix()}',$fmt);$s.Speak($t);$s.Dispose()"
            )
            subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=True, capture_output=True, timeout=60)
            with wave.open(str(path)) as w:
                cls.samples[key] = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)

    def feed(self, samples) -> bool:
        self.detector.reset()
        # A real microphone keeps delivering silence after the word; Vosk endpoints on it.
        samples = np.concatenate([samples, np.zeros(SAMPLE_RATE, dtype=np.int16)])
        for i in range(0, len(samples), FRAME_SAMPLES):
            if self.detector.feed(samples[i:i + FRAME_SAMPLES]):
                return True
        return False

    def test_hears_aura(self):
        self.assertTrue(self.feed(self.samples["wake"]))
        self.assertTrue(self.feed(self.samples["hey"]))

    def test_ignores_other_speech(self):
        self.assertFalse(self.feed(self.samples["other"]))
        self.assertFalse(self.feed(self.samples["trap"]))


class FakeAudio(AudioManager):
    """Frames come from a list instead of a microphone."""

    def __init__(self, frames):
        super().__init__()
        self._script = list(frames)
        self._device_index = 0

    @property
    def running(self) -> bool:
        return True

    def start(self, device_index: int) -> None:
        self._device_index = device_index

    def read(self, timeout: float = 0.5):
        if self._script:
            return self._script.pop(0)
        time.sleep(0.005)
        return None

    def drain(self) -> None:
        pass


class FakeWake:
    def __init__(self, trigger_after: int):
        self.count = 0
        self.trigger_after = trigger_after
        self.resets = 0

    def feed(self, frame) -> bool:
        self.count += 1
        return self.count == self.trigger_after

    def reset(self) -> None:
        self.resets += 1


class FakeTranscriber:
    name = "fake"

    def __init__(self, text="open calculator"):
        self.text = text
        self.received: list[np.ndarray] = []

    def transcribe(self, audio):
        self.received.append(audio)
        return Transcription(text=self.text)


class ListenerTests(IsolatedAuraTestCase):
    def make(self, frames, wake=None, speak=None):
        events: queue.Queue = queue.Queue()
        listener = VoiceListener(
            audio=FakeAudio(frames),
            transcriber=FakeTranscriber(),
            wake=wake,
            on_listening=lambda: events.put(("listening",)),
            on_command=lambda t: events.put(("command", t)),
            on_status=lambda m: events.put(("status", m)),
            on_idle=lambda: events.put(("idle",)),
            speak=speak,
        )
        return listener, events

    def collect(self, events, timeout=3.0):
        out = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                out.append(events.get(timeout=0.1))
                if out[-1][0] in {"command", "idle"}:
                    break
            except queue.Empty:
                continue
        return out

    def test_wake_word_then_speech_becomes_a_command(self):
        spoken: list[str] = []

        def speak(text, done):
            spoken.append(text)
            done()

        listener, events = self.make(quiet(3) + quiet(5) + loud(20) + quiet(40), wake=FakeWake(2), speak=speak)
        listener.start()
        try:
            got = self.collect(events)
        finally:
            listener.stop()
        kinds = [e[0] for e in got]
        self.assertEqual(kinds[0], "listening")
        self.assertEqual(got[-1][0], "command")
        self.assertEqual(got[-1][1].text, "open calculator")
        self.assertEqual(spoken, ["Yes?"])  # the acknowledgement
        self.assertGreater(len(listener.transcriber.received[0]), 20 * FRAME_SAMPLES)

    def test_push_to_talk_skips_the_wake_word_and_the_ack(self):
        spoken: list[str] = []
        listener, events = self.make(quiet(5) + loud(20) + quiet(40), wake=FakeWake(10_000), speak=lambda t, d: spoken.append(t))
        self.assertTrue(listener.capture_once())
        listener.start()
        try:
            got = self.collect(events)
        finally:
            listener.stop()
        self.assertEqual(got[-1][0], "command")
        self.assertEqual(spoken, [])

    def test_silence_after_wake_word_returns_to_idle(self):
        listener, events = self.make(quiet(2) + quiet(200), wake=FakeWake(1), speak=lambda t, d: d())
        listener.start()
        try:
            got = self.collect(events, timeout=5.0)
        finally:
            listener.stop()
        self.assertEqual(got[-1][0], "idle")
        self.assertIn(("status", "I didn't hear a command."), got)

    def test_follow_up_listens_without_wake_word_or_ack(self):
        spoken: list[str] = []
        listener, events = self.make(quiet(5) + loud(20) + quiet(40), wake=FakeWake(10_000),
                                     speak=lambda t, d: spoken.append(t))
        listener.follow_up(3)
        listener.start()
        try:
            got = self.collect(events)
        finally:
            listener.stop()
        self.assertEqual(got[-1][0], "command")
        self.assertIn(("status", "Still listening…"), got)
        self.assertEqual(spoken, [])  # no "Yes?"

    def test_follow_up_silence_returns_to_idle_quietly(self):
        listener, events = self.make(quiet(80), wake=FakeWake(10_000))
        listener.follow_up(1)  # one second of silence ends it
        listener.start()
        try:
            got = self.collect(events, timeout=5.0)
        finally:
            listener.stop()
        self.assertEqual(got[-1][0], "idle")
        self.assertNotIn(("status", "I didn't hear a command."), got)

    def test_muted_listener_ignores_the_wake_word(self):
        wake = FakeWake(2)
        listener, events = self.make(quiet(6), wake=wake)
        listener.mute()
        listener.start()
        try:
            time.sleep(0.3)
        finally:
            listener.stop()
        self.assertEqual(wake.count, 0)
        self.assertTrue(events.empty())

    def test_wake_word_disabled_in_settings_only_allows_push_to_talk(self):
        listener, events = self.make(quiet(6), wake=FakeWake(1))
        listener.settings.set("wake_word_enabled", False)
        listener.start()
        try:
            time.sleep(0.3)
        finally:
            listener.stop()
        self.assertTrue(events.empty())


if __name__ == "__main__":
    unittest.main()
