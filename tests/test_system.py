import unittest

from aura.nlp.intent_parser import IntentParser


class SystemIntentTests(unittest.TestCase):
    def test_recognizes_screenshot(self):
        self.assertEqual(IntentParser().parse("take a screenshot").name, "TAKE_SCREENSHOT")

    def test_recognizes_battery(self):
        self.assertEqual(IntentParser().parse("what is my battery percentage").name, "CHECK_BATTERY")

    def test_recognizes_desktop_awareness_commands(self):
        parser = IntentParser()
        self.assertEqual(parser.parse("what is in my clipboard").name, "READ_CLIPBOARD")
        self.assertEqual(parser.parse("am I online").name, "CHECK_NETWORK")
        self.assertEqual(parser.parse("what is using the most CPU").name, "TOP_PROCESSES")
        self.assertEqual(parser.parse("switch to Chrome").name, "SWITCH_WINDOW")
        self.assertEqual(parser.parse("show my command history").name, "SHOW_HISTORY")


if __name__ == "__main__":
    unittest.main()
