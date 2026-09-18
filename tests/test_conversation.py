import unittest

from aura.conversation.responder import ConversationResponder


class ConversationResponderTests(unittest.TestCase):
    def test_identifies_aura(self):
        response = ConversationResponder().respond("Who are you?")
        self.assertIn("AURA", response)

    def test_returns_the_current_time(self):
        response = ConversationResponder().respond("What time is it?")
        self.assertRegex(response, r"It is \d{1,2}:\d{2} [AP]M\.")

    def test_answers_creator_question(self):
        self.assertIn("you", ConversationResponder().respond("Who created you?").lower())


if __name__ == "__main__":
    unittest.main()
