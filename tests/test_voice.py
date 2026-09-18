import unittest

from aura.voice.speech_to_text import InputDevice, Transcription


class VoiceModelTests(unittest.TestCase):
    def test_transcription_can_hold_text(self):
        transcription = Transcription(text="open calculator")
        self.assertEqual(transcription.text, "open calculator")
        self.assertIsNone(transcription.error)

    def test_transcription_can_hold_error(self):
        transcription = Transcription(error="microphone unavailable")
        self.assertIsNone(transcription.text)
        self.assertEqual(transcription.error, "microphone unavailable")

    def test_input_device_has_stable_identity(self):
        device = InputDevice(index=3, name="Microphone Array")
        self.assertEqual(device.index, 3)


if __name__ == "__main__":
    unittest.main()
