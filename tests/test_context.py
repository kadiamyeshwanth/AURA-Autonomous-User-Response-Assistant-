"""Follow-up resolution, memory-backed paths and location slots through Assistant."""
import unittest
from pathlib import Path
from unittest.mock import patch

from aura.conversation.local_responder import LocalAIConversation
from aura.core.assistant import Assistant
from support import IsolatedAuraTestCase


class ContextTests(IsolatedAuraTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.home = Path(self.aura_home) / "home"
        (self.home / "Documents").mkdir(parents=True)
        (self.home / "Projects" / "AURA").mkdir(parents=True)
        (self.home / "Documents" / "Kishan Resume.pdf").write_bytes(b"%PDF")
        self._home_patch = patch("pathlib.Path.home", return_value=self.home)
        self._home_patch.start()
        self.addCleanup(self._home_patch.stop)
        self.assistant = Assistant(dry_run=True)

    # ---- "this file" / "it" / "that" -----------------------------------

    def test_found_file_becomes_the_target_of_follow_ups(self):
        self.assistant.handle("find my resume")
        result = self.assistant.handle("delete this file")
        self.assertTrue(result.requires_confirmation)
        self.assertIn("Kishan Resume.pdf", result.response)
        self.assistant.handle("no")
        result = self.assistant.handle("move it to Desktop")
        self.assertTrue(result.requires_confirmation)
        self.assertEqual(result.confirmation_intent.query, str(self.home / "Documents" / "Kishan Resume.pdf"))

    def test_placeholder_without_context_asks_which_file(self):
        result = self.assistant.handle("delete this file")
        self.assertFalse(result.success)
        self.assertFalse(result.requires_confirmation)
        self.assertIn("Which file", result.response)

    def test_rename_without_a_new_name_is_refused_not_confirmed(self):
        self.assistant.handle("find my resume")
        result = self.assistant.handle("rename that file")
        self.assertFalse(result.success)
        self.assertFalse(result.requires_confirmation)

    def test_forget_that_targets_the_last_remembered_key(self):
        self.assistant.handle("remember that my name is Kishan")
        self.assertIn("Kishan", self.assistant.handle("what is my name").response)
        self.assertIn("name", self.assistant.handle("forget that").response)
        self.assertFalse(self.assistant.handle("what is my name").success)

    # ---- memory-backed paths ---------------------------------------------

    def test_remembered_folder_opens_by_any_reasonable_name(self):
        project = self.home / "Projects" / "AURA"
        self.assistant.handle(f"remember that my project folder is {project}")
        for phrase in ("open my project folder", "open my project"):
            with self.subTest(phrase=phrase):
                self.assertIn(str(project), self.assistant.handle(phrase).response)

    def test_open_my_x_falls_back_to_a_file_search(self):
        result = self.assistant.handle("open my resume")
        self.assertTrue(result.success)
        self.assertIn("Kishan Resume.pdf", result.response)

    def test_browser_preference_is_used(self):
        self.assertIn("browser", self.assistant.handle("open my browser").response)
        self.assistant.handle("remember that I prefer Chrome")
        self.assertEqual(self.assistant.handle("open my browser").response, "I would open Chrome.")

    # ---- location slots ---------------------------------------------------

    def test_create_folder_inside_a_named_location(self):
        result = self.assistant.handle("create a folder called BTP inside my Projects folder")
        self.assertTrue(result.requires_confirmation)
        self.assertIn("BTP", result.response)
        done = self.assistant.handle("yes")
        self.assertEqual(done.response, f"I would create the folder {self.home / 'Projects' / 'BTP'}.")

    def test_unknown_location_is_refused_before_confirmation(self):
        result = self.assistant.handle("create a folder called Notes inside Nowhere")
        self.assertFalse(result.success)
        self.assertFalse(result.requires_confirmation)

    def test_recent_files_lists_todays_changes(self):
        result = self.assistant.handle("show me files modified today")
        self.assertTrue(result.success)
        self.assertIn("Kishan Resume.pdf", result.response)

    def test_absolute_reminder_is_accepted(self):
        with patch("aura.actions.productivity.threading.Timer") as timer:
            result = self.assistant.handle("remind me at 8 pm to stretch")
        self.assertEqual(result.response, "I'll remind you to stretch at 8 pm.")
        timer.assert_called_once()
        self.assertGreater(timer.call_args.args[0], 0)


if __name__ == "__main__":
    unittest.main()
