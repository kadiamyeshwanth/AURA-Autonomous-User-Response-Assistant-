"""Project launcher and git workflow through Assistant, on a real temporary repository."""
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from tars.actions.projects import ProjectAction
from tars.core.assistant import Assistant
from support import IsolatedTarsTestCase

HAVE_GIT = shutil.which("git") is not None


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


@unittest.skipUnless(HAVE_GIT, "git not installed")
class ProjectAndGitTests(IsolatedTarsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.home = Path(self.tars_home) / "home"
        self.repo = self.home / "Projects" / "BTP"
        self.repo.mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        (self.repo / "README.md").write_text("hello\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "initial")
        self._home = patch("pathlib.Path.home", return_value=self.home)
        self._home.start()
        self.addCleanup(self._home.stop)

    # ---- project launcher ------------------------------------------------

    def test_project_found_under_a_root_is_opened_and_remembered(self):
        assistant = Assistant(dry_run=True)
        result = assistant.handle("open my BTP project")
        self.assertTrue(result.success, result.response)
        self.assertIn(str(self.repo), result.response)
        self.assertEqual(assistant.long_term.recall("btp project"), str(self.repo))
        self.assertEqual(assistant.context.last_project, self.repo)

    def test_remembered_project_wins_over_search(self):
        other = self.home / "elsewhere" / "btp-v2"
        other.mkdir(parents=True)
        assistant = Assistant(dry_run=True)
        assistant.handle(f"remember that my BTP project is {other}")
        self.assertIn(str(other), assistant.handle("open my BTP project").response)

    def test_unknown_project_explains_how_to_teach_it(self):
        result = Assistant(dry_run=True).handle("open my Nonexistent project")
        self.assertFalse(result.success)
        self.assertIn("remember that my Nonexistent project is", result.response)

    def test_terminal_in_project(self):
        result = Assistant(dry_run=True).handle("open a terminal in my BTP project")
        self.assertEqual(result.response, f"I would open a terminal at {self.repo}.")

    def test_project_fuzzy_match_prefers_exact_then_prefix(self):
        (self.home / "Projects" / "BTP-old").mkdir()
        (self.home / "Projects" / "my-btp-notes").mkdir()
        found = ProjectAction().find("btp", [self.home / "Projects"])
        self.assertEqual(found, self.repo)

    # ---- git workflow -------------------------------------------------------

    def test_git_needs_a_project_first(self):
        assistant = Assistant(dry_run=True)
        with patch("pathlib.Path.cwd", return_value=self.home):  # not a repo
            result = assistant.handle("create a new branch called feature-login")
        self.assertFalse(result.success)
        self.assertIn("open my [name] project", result.response)

    def test_branch_commit_push_are_confirmed_and_named(self):
        assistant = Assistant(dry_run=True)
        assistant.handle("open my BTP project")
        result = assistant.handle("create a new branch called feature-login")
        self.assertTrue(result.requires_confirmation)
        self.assertEqual(result.response, "Create a branch called 'feature-login' in BTP?")
        self.assertIn("I would create and switch to the branch 'feature-login'", assistant.handle("yes").response)

        result = assistant.handle("commit with message 'Add login form'")
        self.assertEqual(result.response, "Stage everything in BTP and commit with the message 'Add login form'?")
        self.assertIn("I would stage everything in BTP", assistant.handle("yes").response)

        result = assistant.handle("push my changes to github")
        self.assertEqual(result.response, "Push BTP to its remote?")

    def test_invalid_branch_names_and_missing_messages_are_refused_up_front(self):
        assistant = Assistant(dry_run=True)
        assistant.handle("open my BTP project")
        for phrase in ("create a new branch called -rf", "create a branch called a..b", "commit"):
            with self.subTest(phrase=phrase):
                result = assistant.handle(phrase)
                self.assertFalse(result.success)
                self.assertFalse(result.requires_confirmation)

    def test_real_branch_and_commit(self):
        assistant = Assistant(dry_run=False)        # real git commands, on the temporary repo
        with patch.object(ProjectAction, "editor_command", return_value=None):
            assistant.handle("open my BTP project")
        self.assertEqual(self.opened, [str(self.repo)])   # recorded by the test harness, not opened
        assistant.handle("create a new branch called feature-login")
        self.assertIn("Created and switched to 'feature-login'", assistant.handle("yes").response)
        self.assertEqual(git(self.repo, "branch", "--show-current"), "feature-login")

        (self.repo / "login.py").write_text("print('login')\n")
        assistant.handle("commit with message 'Add login form'")
        self.assertIn("Committed 'Add login form'", assistant.handle("yes").response)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "Add login form")

        assistant.handle("commit with message 'nothing changed'")
        self.assertIn("nothing to commit", assistant.handle("yes").response)

        assistant.handle("switch to the main branch")
        self.assertIn("Switched to 'main'", assistant.handle("yes").response)

    def test_current_project_survives_a_restart(self):
        Assistant(dry_run=True).handle("open my BTP project")
        again = Assistant(dry_run=True)
        self.assertEqual(again.context.last_project, self.repo)
        self.assertIn("BTP", again.handle("what branch am I on").response)


if __name__ == "__main__":
    unittest.main()
