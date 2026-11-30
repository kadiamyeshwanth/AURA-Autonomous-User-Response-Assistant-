"""Screen awareness: capture scope, the image reaching the local model, and the off switch."""
import base64
import unittest
from unittest.mock import patch

from tars.actions.screen import ScreenAction
from tars.conversation.ollama import OllamaClient
from tars.core.assistant import Assistant
from support import IsolatedTarsTestCase

PNG = b"\x89PNG\r\n\x1a\nfake"


class FakeVision(OllamaClient):
    def __init__(self):
        super().__init__(model="fake")
        self.calls = []

    def available(self):
        return True

    def chat(self, messages, *, schema=None, temperature=None, timeout=15.0):
        self.calls.append(messages)
        return "It's a Python traceback: ModuleNotFoundError for 'requests'. Install it with pip."


class ScreenTests(IsolatedTarsTestCase):
    def test_question_and_image_reach_the_local_model(self):
        client = FakeVision()
        action = ScreenAction(client)
        with patch.object(ScreenAction, "capture", return_value=PNG) as capture:
            result = action.describe("what is this error", "window")
        capture.assert_called_once_with("window")
        self.assertTrue(result.success)
        user = client.calls[0][-1]
        self.assertEqual(user["content"], "what is this error")
        self.assertEqual(base64.b64decode(user["images"][0]), PNG)

    def test_assistant_routes_screen_questions_and_keeps_the_answer_in_history(self):
        assistant = Assistant(dry_run=True)
        client = FakeVision()
        assistant._screen = ScreenAction(client)
        with patch.object(ScreenAction, "capture", return_value=PNG):
            result = assistant.handle("TARS, what is this error?")
        self.assertIn("ModuleNotFoundError", result.response)
        self.assertEqual(assistant.short_term.get_context()[-1]["content"], result.response)

    def test_whole_screen_scope_from_wording(self):
        assistant = Assistant(dry_run=True)
        assistant._screen = ScreenAction(FakeVision())
        with patch.object(ScreenAction, "capture", return_value=PNG) as capture:
            assistant.handle("what's on my screen")
        capture.assert_called_once_with("screen")

    def test_setting_turns_it_off(self):
        assistant = Assistant(dry_run=True)
        assistant._settings.set("screen_awareness_enabled", False)
        with patch.object(ScreenAction, "capture") as capture:
            result = assistant.handle("what does this error say")
        capture.assert_not_called()
        self.assertFalse(result.success)

    def test_without_the_local_model_it_explains_instead_of_capturing(self):
        action = ScreenAction(OllamaClient(model="x"))  # tests run with Ollama reported unavailable
        with patch.object(ScreenAction, "capture") as capture:
            result = action.describe("what is this")
        capture.assert_not_called()
        self.assertIn("Start Ollama", result.response)


if __name__ == "__main__":
    unittest.main()
