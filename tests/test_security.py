import unittest
from unittest.mock import patch

from aura.actions.applications import ApplicationAction
from aura.core.assistant import Assistant
from aura.core.models import Intent
from aura.security.policy import SecurityPolicy


class SafetyRegressionTests(unittest.TestCase):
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
        result = assistant.handle("yes please")
        self.assertTrue(result.requires_confirmation)
        self.assertIn("Recycle Bin", result.response)

    def test_destructive_actions_always_require_confirmation(self):
        decision = SecurityPolicy().evaluate(Intent("DELETE_FILE"), confirmations_enabled=False)
        self.assertFalse(decision.allowed)

    def test_close_can_skip_confirmation_when_user_disables_convenience_prompts(self):
        decision = SecurityPolicy().evaluate(Intent("CLOSE_APPLICATION"), confirmations_enabled=False)
        self.assertTrue(decision.allowed)


if __name__ == "__main__":
    unittest.main()
