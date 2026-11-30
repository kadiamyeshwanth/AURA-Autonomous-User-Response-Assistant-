"""The AURA -> TARS rename: data folder, settings and single-instance migration."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import IsolatedTarsTestCase

from tars.config.paths import tars_home
from tars.config.settings import get_settings, reset_settings


class DataFolderMigrationTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self._env = patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop("TARS_HOME", None)
        self._home = patch("pathlib.Path.home", return_value=self.home)
        self._home.start()
        self.addCleanup(self._home.stop)
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self.home, ignore_errors=True))

    def test_old_aura_folder_is_moved_once_with_everything_in_it(self):
        legacy = self.home / ".aura"
        (legacy / "models" / "kokoro").mkdir(parents=True)
        (legacy / "memory.json").write_text('{"items": {"city": "Hyderabad"}}')
        self.assertEqual(tars_home(), self.home / ".tars")
        self.assertFalse(legacy.exists())
        self.assertEqual((self.home / ".tars" / "memory.json").read_text(), '{"items": {"city": "Hyderabad"}}')
        self.assertTrue((self.home / ".tars" / "models" / "kokoro").is_dir())
        self.assertEqual(tars_home(), self.home / ".tars")      # idempotent

    def test_fresh_install_uses_tars(self):
        self.assertEqual(tars_home(), self.home / ".tars")

    def test_if_the_old_folder_cannot_be_moved_it_is_kept_in_use(self):
        (self.home / ".aura").mkdir()
        with patch.object(Path, "rename", side_effect=PermissionError("in use")):
            self.assertEqual(tars_home(), self.home / ".aura")

    def test_existing_tars_folder_wins_and_old_one_is_left_alone(self):
        (self.home / ".aura").mkdir()
        (self.home / ".tars").mkdir()
        self.assertEqual(tars_home(), self.home / ".tars")
        self.assertTrue((self.home / ".aura").exists())


class SettingsMigrationTests(IsolatedTarsTestCase):
    def test_old_wake_word_follows_the_rename(self):
        Path(self.tars_home, "config.json").write_text(json.dumps({"wake_word": "aura", "humor": 40}))
        reset_settings()
        settings = get_settings()
        self.assertEqual(settings.get("wake_word"), "tars")
        self.assertEqual(settings.get("humor"), 40)
        self.assertEqual(json.loads(Path(self.tars_home, "config.json").read_text())["wake_word"], "tars")

    def test_a_custom_wake_word_is_kept(self):
        Path(self.tars_home, "config.json").write_text(json.dumps({"wake_word": "jarvis"}))
        reset_settings()
        self.assertEqual(get_settings().get("wake_word"), "jarvis")


class WakeWordGrammarTests(unittest.TestCase):
    def test_sound_alikes_are_decoys_not_wake_words(self):
        import json
        import sys
        import types

        from tars.voice import wake_word

        fake = types.SimpleNamespace(SetLogLevel=lambda _n: None, Model=lambda _p: object(),
                                     KaldiRecognizer=lambda *a: object())
        with patch.dict(sys.modules, {"vosk": fake}):
            detector = wake_word.WakeWordDetector(Path("."), wake_word="tars")
        grammar = json.loads(detector._grammar)
        self.assertEqual(detector.words, {"tars", "hey tars"})
        self.assertIn("stars", grammar)
        self.assertNotIn("stars", detector.words)
        self.assertEqual(grammar[-1], "[unk]")


@unittest.skipUnless(os.name == "nt", "Windows mutexes")
class SingleInstanceTests(unittest.TestCase):
    def test_an_old_aura_instance_blocks_tars_and_vice_versa(self):
        from tars.utils.single_instance import SingleInstance

        suffix = os.urandom(4).hex()
        new, old = f"Local\\TARS-test-{suffix}", f"Local\\AURA-test-{suffix}"
        legacy_app = SingleInstance(old, legacy=())
        self.assertTrue(legacy_app.acquire())
        self.assertFalse(SingleInstance(new, legacy=(old,)).acquire())
        legacy_app.release()
        tars = SingleInstance(new, legacy=(old,))
        self.assertTrue(tars.acquire())
        self.assertFalse(SingleInstance(old, legacy=()).acquire())
        tars.release()


if __name__ == "__main__":
    unittest.main()
