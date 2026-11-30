import tempfile
import unittest
from pathlib import Path

from tars.core.assistant import Assistant
from tars.skills.registry import WorkflowRegistry
from support import IsolatedTarsTestCase


class WorkflowRegistryTests(unittest.TestCase):
    def test_missing_yaml_dependency_or_empty_folder_is_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = WorkflowRegistry(Path(directory))
            self.assertIsNone(registry.match("not a configured workflow"))


class BuiltinWorkflowTests(IsolatedTarsTestCase):
    def test_start_coding_runs_its_steps_in_dry_run(self):
        result = Assistant(dry_run=True).handle("start coding")
        self.assertTrue(result.success)
        self.assertIn("I would open VS Code.", result.response)
        self.assertIn("terminal", result.response)


if __name__ == "__main__":
    unittest.main()
