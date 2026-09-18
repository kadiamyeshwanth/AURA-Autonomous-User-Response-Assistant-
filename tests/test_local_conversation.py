import unittest
from unittest.mock import patch

from aura.conversation.local_responder import LocalAIConversation


class LocalAIConversationTests(unittest.TestCase):
    def test_unavailable_ollama_falls_back_cleanly(self):
        with patch("aura.conversation.local_responder.urlopen", side_effect=OSError):
            self.assertIsNone(LocalAIConversation().respond("hello"))


if __name__ == "__main__":
    unittest.main()
