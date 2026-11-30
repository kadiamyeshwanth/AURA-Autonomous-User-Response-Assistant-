"""Safe mode and the multi-step task planner."""
import json
import unittest
from unittest.mock import patch

from tars.conversation.ollama import OllamaClient
from tars.core.assistant import Assistant
from tars.nlp.llm_intent import LLMIntentClassifier
from tars.nlp.llm_planner import LLMPlanner
from support import IsolatedTarsTestCase


class FakeModel(OllamaClient):
    """Answers the classifier with CONVERSATION and the planner with a fixed plan."""

    def __init__(self, plan, confidence=0.9):
        super().__init__(model="fake")
        self.plan = plan
        self.confidence = confidence
        self.calls = 0

    def available(self):
        return True

    def chat(self, messages, *, schema=None, temperature=None, timeout=15.0):
        self.calls += 1
        if schema and "steps" in schema.get("properties", {}):
            return json.dumps({"steps": self.plan, "confidence": self.confidence})
        return json.dumps({"intent": "CONVERSATION", "confidence": 0.9, "application": None, "query": None,
                           "key": None, "value": None, "destination": None})


def step(intent, **slots):
    base = {"intent": intent, "application": None, "query": None, "key": None, "value": None, "destination": None}
    base.update(slots)
    return base


MORNING = [step("OPEN_APPLICATION", application="spotify"), step("OPEN_FOLDER", application="downloads"),
           step("START_FOCUS", query="25")]


def planning_assistant(plan, confidence=0.9):
    assistant = Assistant(dry_run=True)
    model = FakeModel(plan, confidence)
    assistant._classifier = LLMIntentClassifier(model)
    assistant._task_planner = LLMPlanner(model)
    return assistant, model


class SafeModeTests(IsolatedTarsTestCase):
    def test_safe_mode_blocks_actions_but_not_questions(self):
        assistant = Assistant(dry_run=True)
        self.assertIn("Safe mode on", assistant.handle("enter safe mode").response)
        blocked = assistant.handle("open notepad")
        self.assertFalse(blocked.success)
        self.assertIn("Safe mode is on", blocked.response)
        self.assertFalse(assistant.handle("delete the file C:/x.txt").requires_confirmation)
        self.assertTrue(assistant.handle("what time is it").response.startswith("It is "))
        self.assertIn("Safe mode off", assistant.handle("exit safe mode").response)
        self.assertEqual(assistant.handle("open notepad").response, "I would open Notepad.")

    def test_safe_mode_persists_across_restarts(self):
        Assistant(dry_run=True).handle("enter safe mode")
        self.assertTrue(Assistant(dry_run=True).safe_mode)

    def test_safe_mode_blocks_model_guesses_and_plans_without_a_read_back(self):
        assistant, _ = planning_assistant(MORNING)
        assistant.handle("enter safe mode")
        with patch("tars.core.assistant.LLMIntentClassifier.looks_like_command", return_value=True):
            result = assistant.handle("set me up for the morning, spotify then downloads then a focus session")
        self.assertFalse(result.success)
        self.assertFalse(result.requires_confirmation)


class PlannerTests(IsolatedTarsTestCase):
    def test_plan_is_read_back_then_executed_in_order(self):
        assistant, model = planning_assistant(MORNING)
        with patch("tars.core.assistant.LLMIntentClassifier.looks_like_command", return_value=True):
            result = assistant.handle("set me up for the morning, spotify then downloads then a focus session")
        self.assertTrue(result.requires_confirmation)
        self.assertEqual(
            result.response,
            "I'll do 3 things: open Spotify, open your Downloads folder and start a 25-minute focus session. Go ahead?",
        )
        with patch("tars.actions.productivity.threading.Timer"):
            done = assistant.handle("yes")
        self.assertTrue(done.success)
        self.assertIn("I would open Spotify.", done.response)
        self.assertIn("I would open your Downloads folder.", done.response)
        self.assertIn("Focus session started for 25 minutes", done.response)
        self.assertEqual(model.calls, 1)  # the plan; no single-intent guess was needed

    def test_no_cancels_the_whole_plan(self):
        assistant, _ = planning_assistant(MORNING)
        with patch("tars.core.assistant.LLMIntentClassifier.looks_like_command", return_value=True):
            assistant.handle("set me up: spotify, downloads and a focus session")
        self.assertEqual(assistant.handle("no thanks").response, "Understood. The plan cancelled.")
        self.assertIsNone(assistant._pending_plan)

    def test_plan_resumes_after_a_mid_plan_confirmation(self):
        plan = [step("OPEN_APPLICATION", application="notepad"), step("CREATE_FOLDER", query="Reports"),
                step("OPEN_FOLDER", application="documents")]
        assistant, _ = planning_assistant(plan)
        with patch("tars.core.assistant.LLMIntentClassifier.looks_like_command", return_value=True):
            proposal = assistant.handle("get me going: notepad, a Reports folder and my documents")
        self.assertIn("I'll do 3 things", proposal.response)
        first = assistant.handle("yes")
        self.assertTrue(first.requires_confirmation)              # CREATE_FOLDER asks
        self.assertIn("Create a folder called 'Reports'", first.response)
        rest = assistant.handle("yes")
        self.assertIn("I would create the folder", rest.response)
        self.assertIn("I would open your Documents folder.", rest.response)  # step 3 ran after the answer

    def test_regex_compound_commands_also_resume_after_a_confirmation(self):
        assistant = Assistant(dry_run=True)
        first = assistant.handle("open notepad, then make a Reports folder, then open documents")
        self.assertIn("I would open Notepad.", first.response)
        self.assertTrue(first.requires_confirmation)
        rest = assistant.handle("yes")
        self.assertIn("I would create the folder", rest.response)
        self.assertIn("I would open your Documents folder.", rest.response)

    def test_low_confidence_or_single_step_plans_do_not_read_back_as_a_plan(self):
        assistant, _ = planning_assistant(MORNING, confidence=0.3)
        with patch("tars.core.assistant.LLMIntentClassifier.looks_like_command", return_value=True):
            result = assistant.handle("set me up for the morning, spotify then downloads")
        self.assertFalse(result.requires_confirmation)  # fell through to conversation
        assistant, _ = planning_assistant([step("OPEN_APPLICATION", application="notepad")])
        with patch("tars.core.assistant.LLMIntentClassifier.looks_like_command", return_value=True):
            result = assistant.handle("get me set up and open the notepad thing")
        self.assertEqual(result.response, "I think you want me to open Notepad. Should I?")

    def test_planner_only_runs_for_multi_step_wording(self):
        assistant, model = planning_assistant(MORNING)
        with patch("tars.core.assistant.LLMIntentClassifier.looks_like_command", return_value=True):
            assistant.handle("can you sort out the sound situation")
        self.assertEqual(model.calls, 1)  # classifier only, no plan attempt

    def test_invalid_steps_are_dropped(self):
        planner = LLMPlanner(FakeModel([step("FORMAT_DISK"), step("OPEN_FOLDER"), step("OPEN_FOLDER", application="desktop")]))
        steps = planner.plan("whatever")
        self.assertEqual([s.name for s in steps], ["OPEN_FOLDER"])
        self.assertEqual(steps[0].application, "desktop")


if __name__ == "__main__":
    unittest.main()
