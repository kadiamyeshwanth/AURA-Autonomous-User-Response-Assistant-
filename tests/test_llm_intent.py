"""LLM intent fallback and the shared conversation history, with a fake Ollama."""
import json
import unittest
from unittest.mock import patch

from aura.conversation.local_responder import LocalAIConversation
from aura.conversation.ollama import OllamaClient
from aura.core.assistant import Assistant
from aura.nlp.llm_intent import LLMIntentClassifier
from support import IsolatedAuraTestCase


class FakeOllama(OllamaClient):
    """Returns canned replies and records what it was asked."""

    def __init__(self, reply):
        super().__init__(model="fake")
        self.reply = reply
        self.calls: list[dict] = []

    def available(self) -> bool:
        return True

    def chat(self, messages, *, schema=None, temperature=None, timeout=15.0):
        self.calls.append({"messages": messages, "schema": schema})
        return self.reply if isinstance(self.reply, str) else json.dumps(self.reply)


class ClassifierTests(unittest.TestCase):
    def test_valid_reply_becomes_an_intent_with_normalised_app_name(self):
        client = FakeOllama({"intent": "OPEN_APPLICATION", "application": "VS Code", "confidence": 0.9})
        intent = LLMIntentClassifier(client).classify("fire up the thing I write programs in")
        self.assertEqual(intent.name, "OPEN_APPLICATION")
        self.assertEqual(intent.application, "vscode")
        self.assertIsNotNone(client.calls[0]["schema"])

    def test_conversation_and_low_confidence_and_unknown_intents_are_rejected(self):
        for reply in (
            {"intent": "CONVERSATION", "confidence": 0.95},
            {"intent": "SHUTDOWN", "confidence": 0.3},
            {"intent": "FORMAT_DISK", "confidence": 0.99},
            "not json at all",
        ):
            with self.subTest(reply=reply):
                self.assertIsNone(LLMIntentClassifier(FakeOllama(reply)).classify("whatever"))

    def test_slots_are_copied_and_blank_slots_dropped(self):
        client = FakeOllama({"intent": "CREATE_FOLDER", "query": "thesis", "destination": "desktop", "key": "", "confidence": 0.8})
        intent = LLMIntentClassifier(client).classify("make a new directory for my thesis on the desktop")
        self.assertEqual((intent.query, intent.destination, intent.key), ("thesis", "desktop", None))

    def test_command_gate(self):
        yes = ["I need to see my downloads", "Put the sound down a bit", "could you wake me in twenty minutes"]
        no = ["how are you", "explain reinforcement learning", "tell me a joke"]
        for phrase in yes:
            self.assertTrue(LLMIntentClassifier.looks_like_command(phrase), phrase)
        for phrase in no:
            self.assertFalse(LLMIntentClassifier.looks_like_command(phrase), phrase)


class AssistantFallbackTests(IsolatedAuraTestCase):
    def test_unmatched_command_like_text_uses_the_classifier_and_reads_back_the_guess(self):
        assistant = Assistant(dry_run=True)
        client = FakeOllama({"intent": "OPEN_FOLDER", "application": "downloads", "confidence": 0.9})
        assistant._classifier = LLMIntentClassifier(client)
        result = assistant.handle("I need to see my downloads")
        self.assertTrue(result.requires_confirmation)
        self.assertEqual(result.response, "I think you want me to open your Downloads folder. Should I?")
        self.assertEqual(assistant.handle("yes").response, "I would open your Downloads folder.")
        self.assertEqual(len(client.calls), 1)

    def test_read_only_guesses_run_without_a_read_back(self):
        assistant = Assistant(dry_run=True)
        client = FakeOllama({"intent": "CHECK_TIME", "confidence": 0.9})
        assistant._classifier = LLMIntentClassifier(client)
        result = assistant.handle("could you give me the time")
        self.assertFalse(result.requires_confirmation)
        self.assertTrue(result.response.startswith("It is "))

    def test_confirmed_guess_still_goes_through_the_policy(self):
        assistant = Assistant(dry_run=True)
        client = FakeOllama({"intent": "DELETE_FILE", "query": "C:/x.txt", "confidence": 0.9})
        assistant._classifier = LLMIntentClassifier(client)
        first = assistant.handle("get rid of C:/x.txt for me")
        self.assertIn("I think you want me to move C:/x.txt to the Recycle Bin", first.response)
        second = assistant.handle("yes")
        self.assertTrue(second.requires_confirmation)  # the DELETE_FILE policy prompt
        self.assertIn("Recycle Bin. Are you sure?", second.response)

    def test_junk_slots_are_dropped_and_bare_numbers_become_minutes(self):
        client = FakeOllama({"intent": "SET_TIMER", "query": "30", "key": "minutes", "value": "30", "confidence": 0.9})
        intent = LLMIntentClassifier(client).classify("give me half an hour")
        self.assertEqual((intent.query, intent.key, intent.value), ("30 minutes", None, None))

    def test_plain_chat_never_calls_the_classifier(self):
        assistant = Assistant(dry_run=True)
        client = FakeOllama({"intent": "SHUTDOWN", "confidence": 0.99})
        assistant._classifier = LLMIntentClassifier(client)
        assistant.handle("how are you")
        self.assertEqual(client.calls, [])

    def test_classifier_can_be_disabled_in_settings(self):
        assistant = Assistant(dry_run=True)
        assistant._settings.set("llm_intent_enabled", False)
        client = FakeOllama({"intent": "OPEN_FOLDER", "application": "downloads", "confidence": 0.9})
        assistant._classifier = LLMIntentClassifier(client)
        assistant.handle("I need to see my downloads")
        self.assertEqual(client.calls, [])

    def test_conversation_sees_what_the_command_system_did(self):
        assistant = Assistant(dry_run=True)
        client = FakeOllama("Yes, Chrome is open.")
        assistant._local_conversation = LocalAIConversation(client)
        assistant.handle("open chrome")
        assistant.handle("is my browser open?")
        history = [m for m in client.calls[-1]["messages"] if m["role"] != "system"]
        self.assertEqual(history[0], {"role": "user", "content": "open chrome"})
        self.assertEqual(history[1], {"role": "assistant", "content": "I would open Chrome."})
        self.assertEqual(history[-1], {"role": "user", "content": "is my browser open?"})


if __name__ == "__main__":
    unittest.main()
