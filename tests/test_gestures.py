"""Which exchanges make TARS gesture, and which requests are gesture commands."""
import random
import unittest

from tars.ui.main_window import _STAGE_COMMANDS, react_gesture


class _Always(random.Random):
    def random(self):
        return 0.0


class _Never(random.Random):
    def random(self):
        return 0.99


def stage(text: str):
    return next((name for pattern, name in _STAGE_COMMANDS if pattern.search(text)), None)


class ReactTests(unittest.TestCase):
    def test_exchanges_map_to_fitting_gestures(self):
        cases = {
            ("thanks, that helped", "Any time."): "bow",
            ("tell me a joke", "Why did the robot cross the road?"): "laugh",
            ("I passed my exam!", "Congratulations."): "excited",
            ("hey TARS", "Here."): "nod",
            ("what's the meaning of life", "I don't know. Nobody does."): "shrug",
        }
        for (user, reply), gesture in cases.items():
            self.assertEqual(react_gesture(user, reply, _Always()), gesture, user)
        self.assertIn(react_gesture("my code won't compile", "Which error do you see?", _Always()),
                      ("tilt_left", "tilt_right"))

    def test_plain_answers_and_dice_skip_gestures(self):
        self.assertIsNone(react_gesture("explain binary search", "It halves the range each step.", _Always()))
        self.assertIsNone(react_gesture("thanks", "Any time.", _Never()))


class GestureCommandTests(unittest.TestCase):
    def test_explicit_requests(self):
        self.assertEqual(stage("take a bow"), "bow")
        self.assertEqual(stage("TARS, dance for me"), "excited")
        self.assertEqual(stage("shrug"), "shrug")
        self.assertEqual(stage("tars nod"), "nod")

    def test_ordinary_sentences_are_not_gesture_commands(self):
        for text in ("make me laugh", "how do I bow out of a meeting politely", "what does a shrug emoji mean",
                     "is dance music good for studying"):
            self.assertIsNone(stage(text), text)


if __name__ == "__main__":
    unittest.main()
