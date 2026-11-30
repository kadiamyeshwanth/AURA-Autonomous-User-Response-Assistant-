"""Speaker queue/hooks/lip-sync levels with fake synthesis, and launch robustness."""
import threading
import time
import unittest
import unittest.mock
from unittest.mock import patch

import numpy as np

from tars.actions.applications import ApplicationAction
from tars.voice.text_to_speech import WindowsTextToSpeech


class SilentSpeaker(WindowsTextToSpeech):
    """Renders a short tone and 'plays' it by metering blocks, without audio hardware."""

    def _synthesize(self, text):
        rate = 16_000
        seconds = 0.2 + 0.02 * len(text)
        tone = (np.sin(np.arange(int(rate * seconds)) / 5) * 4000).astype(np.int16)
        return tone, rate

    def _play(self, samples, rate):
        block = int(rate * 0.03)
        for start in range(0, len(samples), block):
            if self._interrupt.is_set():
                return
            chunk = samples[start:start + block]
            self._on_level(min(1.0, float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) / self._SPEECH_FULL_SCALE))
            time.sleep(0.002)


class SpeakerTests(unittest.TestCase):
    def test_utterances_play_in_order_with_hooks_and_levels(self):
        events, levels = [], []
        done = threading.Event()
        speaker = SilentSpeaker(before=lambda: events.append("before"), after=lambda: events.append("after"),
                                on_level=levels.append)
        speaker.speak_async("one", lambda: events.append("done one"))
        speaker.speak_async("two", lambda: (events.append("done two"), done.set()))
        self.assertTrue(done.wait(5))
        speaker.shutdown()
        self.assertEqual(events, ["before", "after", "done one", "before", "after", "done two"])
        self.assertGreater(max(levels), 0.3)      # mouth opened
        self.assertEqual(levels[-1], 0.0)          # and closed at the end

    def test_stop_cuts_the_current_utterance_and_drops_the_queue(self):
        finished = []
        speaker = SilentSpeaker()
        speaker.speak_async("a very long sentence " * 20, lambda: finished.append("long"))
        speaker.speak_async("queued", lambda: finished.append("queued"))
        time.sleep(0.05)
        started = time.monotonic()
        speaker.stop()
        deadline = time.monotonic() + 2
        while len(finished) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        speaker.shutdown()
        self.assertEqual(sorted(finished), ["long", "queued"])
        self.assertLess(time.monotonic() - started, 1.0)

    def test_empty_text_completes_immediately(self):
        called = []
        speaker = SilentSpeaker()
        speaker.speak_async("   ", lambda: called.append(True))
        speaker.shutdown()
        self.assertEqual(called, [True])

    def test_synthesis_failure_falls_back_instead_of_raising(self):
        speaker = SilentSpeaker()
        done = threading.Event()
        with patch.object(SilentSpeaker, "_synthesize", side_effect=RuntimeError("no COM")), patch.object(
            SilentSpeaker, "_speak_via_powershell"
        ) as fallback:
            speaker.speak_async("hello", done.set)
            self.assertTrue(done.wait(5))
        speaker.shutdown()
        fallback.assert_called_once_with("hello")


class LaunchRobustnessTests(unittest.TestCase):
    def test_already_running_app_is_not_started_again(self):
        action = ApplicationAction()
        with patch.object(ApplicationAction, "_running_image", return_value="chrome.exe"), patch.object(
            ApplicationAction, "_bring_to_front", return_value=True
        ), patch("tars.actions.applications.subprocess.Popen") as popen:
            result = action.open("chrome")
        self.assertEqual(result.response, "Chrome is already open. I brought it to the front.")
        popen.assert_not_called()

    def test_process_that_dies_on_startup_is_reported(self):
        action = ApplicationAction()
        action._LAUNCH_GRACE_SECONDS = 0.0
        dead = unittest.mock.Mock()
        dead.poll.return_value = 3
        with patch.object(ApplicationAction, "_running_image", return_value=None), patch(
            "tars.actions.applications.shutil.which", return_value="C:/fake/notepad.exe"
        ), patch("tars.actions.applications.subprocess.Popen", return_value=dead):
            result = action.open("notepad")
        self.assertFalse(result.success)
        self.assertIn("failed to start", result.response)

    def test_launcher_that_exits_zero_counts_as_success(self):
        action = ApplicationAction()
        action._LAUNCH_GRACE_SECONDS = 0.0
        handed_off = unittest.mock.Mock()
        handed_off.poll.return_value = 0
        with patch.object(ApplicationAction, "_running_image", return_value=None), patch(
            "tars.actions.applications.shutil.which", return_value="C:/fake/chrome.exe"
        ), patch("tars.actions.applications.subprocess.Popen", return_value=handed_off):
            result = action.open("chrome")
        self.assertTrue(result.success)
        self.assertEqual(result.response, "Opening Chrome.")


if __name__ == "__main__":
    unittest.main()
