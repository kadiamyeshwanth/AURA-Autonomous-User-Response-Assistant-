import unittest
from unittest.mock import patch

from aura.voice.speech_to_text import InputDevice, PushToTalkRecognizer


class VoiceResolutionTests(unittest.TestCase):
    def test_keeps_a_valid_saved_microphone(self):
        with patch.object(PushToTalkRecognizer, "input_devices", return_value=[InputDevice(4, "Mic")]):
            self.assertEqual(PushToTalkRecognizer.resolve_input_device(4), 4)

    def test_returns_none_without_any_inputs(self):
        with patch.object(PushToTalkRecognizer, "input_devices", return_value=[]):
            self.assertIsNone(PushToTalkRecognizer.resolve_input_device(None))


if __name__ == "__main__":
    unittest.main()
