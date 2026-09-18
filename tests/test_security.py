import os
import unittest
from pathlib import Path
from unittest.mock import patch

from aura.actions.applications import ApplicationAction, DiscoveredApplication
from aura.actions.developer import DeveloperAction
from aura.actions.files import FileAction
from aura.actions.window_manager import WindowManager
from aura.core.assistant import Assistant
from aura.core.models import Intent
from aura.security.policy import SecurityPolicy
from support import IsolatedAuraTestCase


class SafetyRegressionTests(IsolatedAuraTestCase):
    def test_dry_run_never_launches_bare_known_executable(self):
        action = ApplicationAction(dry_run=True)
        with patch("aura.actions.applications.shutil.which", return_value=None), patch(
            "aura.actions.applications.subprocess.Popen"
        ) as popen:
            result = action.open("calculator")
        self.assertTrue(result.success)
        self.assertIn("would open", result.response.lower())
        popen.assert_not_called()

    def test_unclear_confirmation_keeps_the_original_prompt(self):
        assistant = Assistant(dry_run=True)
        assistant._pending_intent = Intent("DELETE_FILE", query="C:/example.txt")
        assistant._pending_confirmation_msg = "That will move the item to the Recycle Bin. Are you sure?"
        result = assistant.handle("hmm")
        self.assertTrue(result.requires_confirmation)
        self.assertIn("Recycle Bin", result.response)

    def test_polite_yes_and_no_are_understood(self):
        for phrase, expected in [("yes please", True), ("Yeah, go ahead", True), ("no thanks", False),
                                 ("never mind", False), ("what?", None), ("open chrome", None)]:
            with self.subTest(phrase=phrase):
                self.assertIs(Assistant._confirmation_decision(phrase), expected)

    def test_a_new_command_cancels_a_pending_confirmation(self):
        assistant = Assistant(dry_run=True)
        assistant.handle("shutdown")
        self.assertIsNotNone(assistant._pending_intent)
        result = assistant.handle("what time is it")
        self.assertIsNone(assistant._pending_intent)
        self.assertTrue(result.response.startswith("Cancelled that. It is "))

    def test_destructive_actions_always_require_confirmation(self):
        decision = SecurityPolicy().evaluate(Intent("DELETE_FILE"), confirmations_enabled=False)
        self.assertFalse(decision.allowed)

    def test_close_can_skip_confirmation_when_user_disables_convenience_prompts(self):
        decision = SecurityPolicy().evaluate(Intent("CLOSE_APPLICATION"), confirmations_enabled=False)
        self.assertTrue(decision.allowed)

    # ---- Unknown application names -------------------------------------

    def test_unknown_application_is_confirmed_with_its_resolved_target(self):
        assistant = Assistant(dry_run=True)
        found = DiscoveredApplication("Adobe Acrobat", Path("C:/fake/Acrobat.lnk"), "shortcut")
        with patch.object(ApplicationAction, "discover", return_value=found):
            result = assistant.handle("open acrobat")
        self.assertTrue(result.requires_confirmation)
        self.assertIn("Adobe Acrobat", result.response)
        self.assertEqual(result.confirmation_intent.name, "OPEN_DISCOVERED_APPLICATION")

    def test_unknown_application_that_cannot_be_found_fails_without_prompting(self):
        assistant = Assistant(dry_run=True)
        with patch.object(ApplicationAction, "discover", return_value=None):
            result = assistant.handle("open zzzqqq")
        self.assertFalse(result.success)
        self.assertFalse(result.requires_confirmation)

    def test_discovered_application_launch_can_never_skip_confirmation(self):
        decision = SecurityPolicy().evaluate(
            Intent("OPEN_DISCOVERED_APPLICATION", application="x", query="C:/x.exe", value="X"),
            confirmations_enabled=False,
        )
        self.assertFalse(decision.allowed)

    def test_discovery_refuses_executables_inside_the_windows_directory(self):
        windows_exe = str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "system32" / "format.COM")
        with patch("aura.actions.applications.shutil.which", return_value=windows_exe), patch.object(
            ApplicationAction, "_find_shortcut", return_value=None
        ):
            self.assertIsNone(ApplicationAction().discover("format"))

    def test_discovery_ignores_one_letter_names(self):
        with patch.object(ApplicationAction, "_find_shortcut") as find:
            self.assertIsNone(ApplicationAction().discover("a"))
        find.assert_not_called()

    # ---- Dry run reaches every side-effecting module ---------------------

    def test_dry_run_never_locks_shuts_down_or_closes_anything(self):
        assistant = Assistant(dry_run=True)
        with patch("aura.actions.system.subprocess.run") as run_sys, patch(
            "aura.actions.media.subprocess.run"
        ) as run_media, patch("aura.actions.window_manager.subprocess.run") as run_win, patch.object(
            WindowManager, "_is_running", return_value=True
        ):
            self.assertEqual(assistant.handle("lock my pc").response, "I would lock your computer.")
            self.assertTrue(assistant.handle("volume up").response.startswith("I would press"))
            assistant.handle("shutdown")
            self.assertIn("would shut down", assistant.handle("yes").response)
            assistant.handle("close chrome")
            self.assertIn("would ask", assistant.handle("yes").response)
        run_sys.assert_not_called()
        run_media.assert_not_called()
        run_win.assert_not_called()

    # ---- Closing applications -------------------------------------------

    def test_closing_the_windows_shell_is_refused_before_confirmation(self):
        result = Assistant(dry_run=True).handle("close explorer")
        self.assertFalse(result.success)
        self.assertFalse(result.requires_confirmation)
        self.assertIn("explorer.exe", result.response)

    def test_close_matches_whole_words_only(self):
        manager = WindowManager(dry_run=True)
        self.assertEqual(manager._resolve("chrome"), ["chrome.exe"])
        self.assertEqual(manager._resolve("code"), ["Code.exe"])
        self.assertEqual(manager._resolve("e"), ["e.exe"])  # never Edge by substring
        self.assertIsNone(manager._resolve("foo;bar"))

    def test_close_never_force_kills(self):
        manager = WindowManager()
        with patch.object(WindowManager, "_is_running", side_effect=[True, False, False]), patch(
            "aura.actions.window_manager.subprocess.run"
        ) as run:
            run.return_value.returncode = 0
            result = manager.close("chrome")
        self.assertTrue(result.success)
        self.assertEqual(run.call_args.args[0], ["taskkill", "/IM", "chrome.exe"])

    # ---- Git ------------------------------------------------------------

    def test_git_validator_blocks_writes_and_option_injection(self):
        blocked = [
            "branch -D main", "branch feature", "stash drop", "fetch --upload-pack=calc origin",
            "push", "commit -m x", "log --output=x", "remote add x y", "diff ;rm",
        ]
        for command in blocked:
            with self.subTest(command=command):
                self.assertIsNotNone(DeveloperAction.validate_git(command.split()))

    def test_git_validator_allows_read_only_commands(self):
        allowed = [
            "status", "status --short", "log --oneline -5", "branch -a", "stash list",
            "diff HEAD~1 --stat", "remote -v", "fetch --all", "pull origin main",
        ]
        for command in allowed:
            with self.subTest(command=command):
                self.assertIsNone(DeveloperAction.validate_git(command.split()))

    def test_dangerous_git_is_refused_before_confirmation(self):
        result = Assistant(dry_run=True).handle("git branch -d main")
        self.assertFalse(result.success)
        self.assertFalse(result.requires_confirmation)

    # ---- Find file ------------------------------------------------------

    def test_find_file_reports_but_never_opens_executables(self):
        exe = Path(self.aura_home) / "setup.exe"
        exe.write_bytes(b"")
        with patch("aura.actions.files.os.startfile", create=True) as startfile:
            result = FileAction().find_file("setup", search_root=self.aura_home)
        self.assertTrue(result.success)
        self.assertIn("don't open that kind of file", result.response)
        startfile.assert_not_called()


if __name__ == "__main__":
    unittest.main()
