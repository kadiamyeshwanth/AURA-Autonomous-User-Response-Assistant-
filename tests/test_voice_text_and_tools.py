"""Speech text shaping, sentence streaming, file/web tool safety."""
import tempfile
import unittest
from pathlib import Path

from support import IsolatedAuraTestCase

from aura.brain import research
from aura.brain.tools import ToolRegistry, _resolve
from aura.voice.speech_text import SentenceChunker, to_speech
from aura.voice.text_to_speech import parse_voice_blend


class SpeechTextTests(unittest.TestCase):
    def test_markdown_code_and_links_are_not_read_aloud(self):
        text = ("## Binary search\n**Halve** the range each step, e.g. on a sorted array.\n"
                "```python\ndef bs(a, x): ...\n```\nSee [the docs](https://example.com/x) or https://example.com/y.")
        spoken = to_speech(text)
        self.assertNotIn("#", spoken)
        self.assertNotIn("**", spoken)
        self.assertNotIn("def bs", spoken)
        self.assertNotIn("https", spoken)
        self.assertIn("The code is on screen.", spoken)
        self.assertIn("for example", spoken)
        self.assertIn("the docs", spoken)

    def test_units_and_terms_are_expanded(self):
        spoken = to_speech("It does 60 km/h and stores JSON in SQL; 75% done.")
        self.assertIn("kilometres per hour", spoken)
        self.assertIn("jason", spoken)
        self.assertIn("sequel", spoken)
        self.assertIn("75 percent", spoken)

    def test_chunker_releases_the_first_sentence_before_the_reply_is_finished(self):
        chunker = SentenceChunker()
        out = []
        for token in ["Systems ", "operational. ", "The rest ", "is still ", "coming"]:
            out += chunker.feed(token)
        self.assertEqual(out, ["Systems operational."])
        self.assertEqual(chunker.flush(), ["The rest is still coming"])

    def test_chunker_does_not_split_numbers_abbreviations_or_code(self):
        chunker = SentenceChunker()
        out = chunker.feed("Pi is about 3.14 and e.g. Python handles it. ")
        out += chunker.feed("```py\nx = 1. \ny = 2. \n```\nDone. ")
        out += chunker.flush()
        self.assertEqual(out[0], "Pi is about 3.14 and for example Python handles it.")
        self.assertTrue(any("The code is on screen." in o for o in out))
        self.assertFalse(any("x = 1" in o for o in out))

    def test_voice_blend_parsing(self):
        self.assertEqual(parse_voice_blend("am_onyx:3,bm_lewis:1"), [("am_onyx", 0.75), ("bm_lewis", 0.25)])
        self.assertEqual(parse_voice_blend(""), [("am_onyx", 1.0)])


class FileToolTests(IsolatedAuraTestCase):
    def setUp(self):
        super().setUp()
        self.tools = ToolRegistry()
        self.dir = Path(tempfile.mkdtemp(dir=Path.home()))      # inside home: no confirmation for new files
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))

    def test_new_file_in_home_is_written_directly(self):
        result = self.tools.run("write_file", {"path": str(self.dir / "note.txt"), "content": "hello"})
        self.assertTrue(result.ok)
        self.assertIsNone(result.needs_confirmation)
        self.assertEqual((self.dir / "note.txt").read_text(), "hello")

    def test_overwrite_asks_first_and_only_runs_on_yes(self):
        path = self.dir / "keep.txt"
        path.write_text("original")
        result = self.tools.run("write_file", {"path": str(path), "content": "new", "mode": "overwrite"})
        self.assertIsNotNone(result.needs_confirmation)
        self.assertEqual(path.read_text(), "original")
        result.pending()
        self.assertEqual(path.read_text(), "new")

    def test_system_locations_are_refused(self):
        result = self.tools.run("write_file", {"path": r"C:\Windows\aura.txt", "content": "x"})
        self.assertFalse(result.ok)

    def test_read_and_find(self):
        (self.dir / "resume_final.txt").write_text("Experience: 3 years")
        self.assertIn("3 years", self.tools.run("read_file", {"path": str(self.dir / "resume_final.txt")}).content)
        found = self.tools.run("find_files", {"pattern": "resume", "folder": str(self.dir)})
        self.assertIn("resume_final.txt", found.content)

    def test_bad_arguments_are_reported_not_raised(self):
        self.assertFalse(self.tools.run("read_file", {"nonsense": 1}).ok)
        self.assertFalse(self.tools.run("no_such_tool", {}).ok)

    def test_folder_aliases(self):
        self.assertEqual(_resolve("documents/x.txt"), (Path.home() / "Documents" / "x.txt").resolve())


class ResearchSafetyTests(unittest.TestCase):
    def test_private_addresses_are_refused(self):
        for url in ("http://127.0.0.1:8765/command", "http://localhost/", "http://192.168.1.1/", "file:///C:/x"):
            with self.assertRaises(research.ResearchError, msg=url):
                research.fetch(url)

    def test_text_extraction(self):
        title, text = research.extract_text(
            "<html><head><title>T</title><script>evil()</script></head><body><nav>menu</nav><article>"
            "<h1>Heading</h1><p>This paragraph is long enough to count as real content here.</p></article></body></html>")
        self.assertEqual(title, "T")
        self.assertIn("real content", text)
        self.assertNotIn("evil", text)
        self.assertNotIn("menu", text)


if __name__ == "__main__":
    unittest.main()
