import tempfile
import unittest
from pathlib import Path

from aura.skills.registry import WorkflowRegistry


class WorkflowRegistryTests(unittest.TestCase):
    def test_missing_yaml_dependency_or_empty_folder_is_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = WorkflowRegistry(Path(directory))
            self.assertIsNone(registry.match("not a configured workflow"))


if __name__ == "__main__":
    unittest.main()
