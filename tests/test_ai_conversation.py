import unittest
from unittest.mock import patch

from aura.conversation.ai_responder import AIConversation


class AIConversationTests(unittest.TestCase):
    def test_is_not_configured_without_key(self):
        with patch.dict("os.environ", {}, clear=True):
            conversation = AIConversation()
            self.assertFalse(conversation.configured)
            self.assertIsNone(conversation.respond("hello"))


if __name__ == "__main__":
    unittest.main()
