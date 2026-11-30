import unittest
from unittest.mock import patch

from tars.voice.audio import AudioManager, InputDevice


class VoiceResolutionTests(unittest.TestCase):
    def test_keeps_a_valid_saved_microphone(self):
        with patch.object(AudioManager, "input_devices", return_value=[InputDevice(4, "Mic")]):
            self.assertEqual(AudioManager.resolve_input_device(4), 4)

    def test_returns_none_without_any_inputs(self):
        with patch.object(AudioManager, "input_devices", return_value=[]):
            self.assertIsNone(AudioManager.resolve_input_device(None))

    def test_falls_back_to_first_input_when_saved_index_is_stale(self):
        with patch.object(AudioManager, "input_devices", return_value=[InputDevice(2, "Mic")]), patch(
            "sounddevice.default"
        ) as default:
            default.device = [9, 9]  # default points at a device that no longer exists
            self.assertEqual(AudioManager.resolve_input_device(7), 2)


if __name__ == "__main__":
    unittest.main()
