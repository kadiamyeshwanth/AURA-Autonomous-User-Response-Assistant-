"""Local knowledge index / grounded answers, and the HTTP API on a real socket."""
import json
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from tars.api import ApiServer
from tars.conversation.ollama import OllamaClient
from tars.core.assistant import Assistant
from tars.knowledge import KnowledgeAction, KnowledgeIndex
from support import IsolatedTarsTestCase


class FakeAnswerer(OllamaClient):
    def __init__(self):
        super().__init__(model="fake")
        self.prompts = []

    def available(self):
        return True

    def chat(self, messages, *, schema=None, temperature=None, timeout=15.0):
        self.prompts.append(messages[-1]["content"])
        return "The thesis deadline is 30 October, according to plan.md."


class KnowledgeTests(IsolatedTarsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.notes = Path(self.tars_home) / "notes"
        (self.notes / "sub").mkdir(parents=True)
        (self.notes / "plan.md").write_text("# Thesis plan\n\nThe thesis deadline is 30 October.\nChapters: intro, method, results.\n")
        (self.notes / "sub" / "retry.py").write_text("def retry(fn, attempts=3):\n    # retry logic with exponential backoff\n    for i in range(attempts):\n        pass\n")
        (self.notes / "shopping.txt").write_text("milk eggs bread\n")
        (self.notes / "big.bin").write_bytes(b"\x00" * 100)  # not text, ignored

    def test_search_ranks_the_right_file_and_reports_line_numbers(self):
        index = KnowledgeIndex([self.notes])
        hits = index.search("thesis deadline")
        self.assertEqual(hits[0].chunk.path.name, "plan.md")
        self.assertEqual(hits[0].chunk.start_line, 1)
        hits = index.search("exponential backoff retry")
        self.assertEqual(hits[0].chunk.path.name, "retry.py")
        self.assertEqual(index.search("quantum chromodynamics"), [])

    def test_index_refreshes_when_a_file_changes(self):
        index = KnowledgeIndex([self.notes])
        self.assertEqual(index.search("bananas"), [])
        time.sleep(0.01)
        (self.notes / "shopping.txt").write_text("milk eggs bread bananas\n")
        self.assertEqual(index.search("bananas")[0].chunk.path.name, "shopping.txt")

    def test_long_files_are_chunked_with_overlap(self):
        (self.notes / "long.txt").write_text("\n".join(f"line {i} filler" for i in range(100)) + "\nneedle here\n")
        index = KnowledgeIndex([self.notes / "long.txt"])
        index.refresh()
        self.assertGreater(index.size, 3)
        self.assertEqual(index.search("needle")[0].chunk.path.name, "long.txt")

    def test_assistant_search_and_ask_use_the_remembered_notes_folder(self):
        assistant = Assistant(dry_run=True)
        self.assertIn("remember that my notes folder is", assistant.handle("search my notes for thesis").response)
        assistant.handle(f"remember that my notes folder is {self.notes}")
        found = assistant.handle("search my notes for thesis deadline")
        self.assertTrue(found.success)
        self.assertIn("plan.md line 1", found.response)

        model = FakeAnswerer()
        assistant._knowledge = KnowledgeAction(assistant._notes_roots, model)
        answer = assistant.handle("ask my notes: when is the thesis deadline")
        self.assertEqual(answer.response, "The thesis deadline is 30 October, according to plan.md.")
        self.assertIn("[plan.md, line 1]", model.prompts[0])       # grounded on the retrieved passage
        self.assertIn("Question: when is the thesis deadline", model.prompts[0])

    def test_ask_without_the_model_falls_back_to_search(self):
        assistant = Assistant(dry_run=True)
        assistant.handle(f"remember that my notes folder is {self.notes}")
        result = assistant.handle("what did I write about retry logic")
        self.assertTrue(result.success)
        self.assertIn("retry.py", result.response)


class ApiTests(IsolatedTarsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.assistant = Assistant(dry_run=True)
        self.spoken = []
        self.api = ApiServer(self.assistant, speak=self.spoken.append, host="127.0.0.1", port=0)
        self.assertTrue(self.api.start())
        self.port = self.api._server.server_address[1]
        self.addCleanup(self.api.stop)

    def call(self, method, path, body=None, token=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                         data=json.dumps(body).encode() if body is not None else None,
                                         headers={"Content-Type": "application/json"})
        if token is not None:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_health_is_open_but_everything_else_needs_the_token(self):
        self.assertEqual(self.call("GET", "/health")[0], 200)
        self.assertEqual(self.call("GET", "/status")[0], 401)
        self.assertEqual(self.call("POST", "/command", {"text": "what time is it"}, token="wrong")[0], 401)
        status, body = self.call("GET", "/status", token=self.api.token)
        self.assertEqual(status, 200)
        self.assertEqual(body["state"], "idle")

    def test_commands_run_through_the_assistant_with_confirmations_and_speech(self):
        status, body = self.call("POST", "/command", {"text": "open notepad", "speak": True}, token=self.api.token)
        self.assertEqual((status, body["response"]), (200, "I would open Notepad."))
        self.assertEqual(self.spoken, ["I would open Notepad."])

        _, body = self.call("POST", "/command", {"text": "shutdown"}, token=self.api.token)
        self.assertTrue(body["requires_confirmation"])
        _, body = self.call("POST", "/command", {"text": "no"}, token=self.api.token)
        self.assertIn("cancelled", body["response"])

    def test_rejected_posts_answer_cleanly_instead_of_resetting_the_connection(self):
        # Replying before reading the body made Windows reset the socket ([WinError 10053]).
        body = {"text": "x" * 4000}
        for _ in range(25):
            self.assertEqual(self.call("POST", "/command", body, token="wrong")[0], 401)
            self.assertEqual(self.call("POST", "/elsewhere", body, token=self.api.token)[0], 404)

    def test_bad_bodies_are_rejected(self):
        self.assertEqual(self.call("POST", "/command", {}, token=self.api.token)[0], 400)
        self.assertEqual(self.call("POST", "/nope", {"text": "x"}, token=self.api.token)[0], 404)

    def test_token_is_generated_and_stored_once(self):
        self.assertGreaterEqual(len(self.api.token), 24)
        self.assertEqual(ApiServer(self.assistant, host="127.0.0.1", port=0).token, self.api.token)


if __name__ == "__main__":
    unittest.main()
