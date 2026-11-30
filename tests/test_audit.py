import tempfile
import unittest
from pathlib import Path

from tars.core.audit import CommandAudit


class CommandAuditTests(unittest.TestCase):
    def test_writes_and_redacts_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            audit = CommandAudit(Path(directory) / "commands.jsonl")
            audit.record("my api key is abc123", "UNKNOWN", True, "saved token xyz")
            entries = audit.recent()
        self.assertEqual(len(entries), 1)
        self.assertIn("[redacted]", str(entries[0]))
        self.assertNotIn("abc123", str(entries[0]))


if __name__ == "__main__":
    unittest.main()
