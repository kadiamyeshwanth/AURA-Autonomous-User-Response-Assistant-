import unittest

from aura.core.assistant import Assistant
from aura.core.models import AssistantState
from aura.nlp.intent_parser import IntentParser
from support import IsolatedAuraTestCase


class IntentParserTests(unittest.TestCase):
    def test_recognizes_synonym_and_application(self):
        intent = IntentParser().parse("Could you launch the calculator?")
        self.assertEqual(intent.name, "OPEN_APPLICATION")
        self.assertEqual(intent.application, "calculator")

    def test_recognizes_application_without_a_command_verb(self):
        intent = IntentParser().parse("Calculator")
        self.assertEqual(intent.name, "OPEN_APPLICATION")
        self.assertEqual(intent.application, "calculator")

    def test_unknown_request_is_not_an_action(self):
        self.assertEqual(IntentParser().parse("delete all my files").name, "UNKNOWN")


class AssistantTests(IsolatedAuraTestCase):
    def test_dry_run_has_successful_response(self):
        result = Assistant(dry_run=True).handle("open Notepad")
        self.assertTrue(result.success)
        self.assertEqual(result.state, AssistantState.SUCCESS)
        self.assertEqual(result.response, "I would open Notepad.")

    def test_unsupported_request_fails_safely(self):
        result = Assistant(dry_run=True).handle("format my disk")
        self.assertFalse(result.success)
        self.assertEqual(result.state, AssistantState.ERROR)
        self.assertIn("won't perform", result.response)

    def test_conversation_is_not_the_command_systems_job(self):
        # Chat goes to the brain (aura.brain); the command system says it isn't a command.
        result = Assistant(dry_run=True).handle("Hi, how are you?")
        self.assertFalse(result.success)
        self.assertIn("recognise", result.response)

    def test_dry_run_searches_the_web(self):
        result = Assistant(dry_run=True).handle("search Google for Python tutorials")
        self.assertTrue(result.success)
        self.assertEqual(result.response, "I would search the web for Python tutorials.")

    def test_understands_natural_voice_search_phrase(self):
        result = Assistant(dry_run=True).handle("AURA, can you search about ice creams")
        self.assertTrue(result.success)
        self.assertIn("ice creams", result.response)

    def test_parses_a_task_command(self):
        intent = IntentParser().parse("add finish AURA to my task list")
        self.assertEqual(intent.name, "ADD_TASK")
        self.assertEqual(intent.query, "finish AURA")

    def test_parses_rename_with_source_and_destination(self):
        intent = IntentParser().parse("rename C:/notes.txt to ideas.txt")
        self.assertEqual(intent.name, "RENAME_FILE")
        self.assertEqual(intent.query, "C:/notes.txt")
        self.assertEqual(intent.destination, "ideas.txt")


if __name__ == "__main__":
    unittest.main()
