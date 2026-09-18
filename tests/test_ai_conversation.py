import unittest

from aura.conversation.ai_responder import AIConversation
from support import IsolatedAuraTestCase


class AIConversationTests(IsolatedAuraTestCase):
    def test_is_not_configured_without_key(self):
        self._openai.stop()  # exercise the real respond(), not the stub
        try:
            conversation = AIConversation()
            self.assertFalse(conversation.configured)
            self.assertIsNone(conversation.respond("hello"))
        finally:
            self._openai.start()


if __name__ == "__main__":
    unittest.main()
