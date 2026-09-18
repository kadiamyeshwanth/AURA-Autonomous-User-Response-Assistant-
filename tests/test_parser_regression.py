"""Parser regression scoreboard.

Two tables drive this file:

* ``PASSING`` — phrases the parser handles today. Any regression fails.
* ``KNOWN_FAILURES`` — phrases from the AURA spec and real usage logs that the
  parser gets wrong today, each with the intent it *should* produce. The test
  asserts they still fail; when a fix makes one pass, the test tells you to
  move it to ``PASSING``. That makes the table a live scoreboard for the
  natural-language work.

Expectations are ``(INTENT_NAME, {slot: value})`` tuples; only the listed
slots are compared. Slot values are lower-case because the parser currently
lower-cases input before extraction — that itself is on the to-fix list.
"""
from __future__ import annotations

import unittest

from aura.core.models import Intent
from aura.nlp.intent_parser import IntentParser

Expected = tuple[str, dict[str, str | None]]


def _matches(intents: list[Intent], expected: list[Expected]) -> bool:
    if len(intents) != len(expected):
        return False
    for intent, (name, slots) in zip(intents, expected):
        if intent.name != name:
            return False
        for slot, value in slots.items():
            if getattr(intent, slot) != value:
                return False
    return True


def _describe(intents: list[Intent]) -> str:
    return " + ".join(
        f"{i.name}({', '.join(f'{k}={v!r}' for k, v in vars(i).items() if k != 'name' and v is not None)})"
        for i in intents
    )


# --------------------------------------------------------------------------- #
# Works today                                                                  #
# --------------------------------------------------------------------------- #
PASSING: list[tuple[str, list[Expected]]] = [
    # Applications
    ("Open VS Code.", [("OPEN_APPLICATION", {"application": "vscode"})]),
    ("Launch VS Code.", [("OPEN_APPLICATION", {"application": "vscode"})]),
    ("Start Visual Studio Code.", [("OPEN_APPLICATION", {"application": "vscode"})]),
    ("Bring up VS Code.", [("OPEN_APPLICATION", {"application": "vscode"})]),
    ("hey aura can you open calculator", [("OPEN_APPLICATION", {"application": "calculator"})]),
    ("Open the terminal.", [("OPEN_APPLICATION", {"application": "windows_terminal"})]),
    ("Open Chrome.", [("OPEN_BROWSER", {"application": "chrome"})]),
    ("Open my browser.", [("OPEN_BROWSER", {})]),
    ("Close Chrome.", [("CLOSE_APPLICATION", {"application": "chrome"})]),
    # Folders and files
    ("Open my Downloads folder.", [("OPEN_FOLDER", {"application": "downloads"})]),
    ("Create a folder called Projects.", [("CREATE_FOLDER", {"query": "projects"})]),
    ("Create a text file.", [("CREATE_FILE", {})]),
    ("Find my resume.", [("FIND_FILE", {"query": "resume"})]),
    ("delete the file C:/tmp/x.txt", [("DELETE_FILE", {"query": "c:/tmp/x.txt"})]),
    ("rename budget.xlsx to budget-2026.xlsx", [("RENAME_FILE", {"query": "budget.xlsx", "destination": "budget-2026.xlsx"})]),
    # System
    ("Take a screenshot.", [("TAKE_SCREENSHOT", {})]),
    ("Mute the volume.", [("MUTE", {})]),
    ("unmute", [("UNMUTE", {})]),
    ("turn it up", [("VOLUME_UP", {})]),
    ("What's my battery percentage?", [("CHECK_BATTERY", {})]),
    ("How much storage do I have?", [("CHECK_STORAGE", {})]),
    ("Lock my laptop.", [("LOCK_PC", {})]),
    ("Restart my laptop.", [("RESTART", {})]),
    ("Open Windows settings.", [("OPEN_SETTINGS", {})]),
    ("what is my ip", [("CHECK_IP", {})]),
    ("what time is it", [("CHECK_TIME", {})]),
    # Web
    ("Search Google for reinforcement learning.", [("SEARCH_WEB", {"query": "reinforcement learning"})]),
    ("Open YouTube.", [("OPEN_YOUTUBE", {})]),
    ("Search YouTube for Python tutorials.", [("SEARCH_YOUTUBE", {"query": "python tutorials"})]),
    ("open github.com", [("OPEN_WEBSITE", {"query": "github.com"})]),
    # Developer
    ("Check git status.", [("GIT_STATUS", {})]),
    # Memory
    ("Remember that my project folder is D:/Projects.", [("REMEMBER", {"key": "project folder", "value": "d:/projects"})]),
    # Productivity
    ("Set a timer for 10 minutes.", [("SET_TIMER", {"query": "10 minute"})]),
    ("remind me to call mom in 5 minutes", [("SET_REMINDER", {"query": "call mom", "value": "5 minutes"})]),
    # Conversation must stay conversation
    ("Explain reinforcement learning to me.", [("UNKNOWN", {})]),
    ("who created you", [("UNKNOWN", {})]),
    ("Hi, how are you?", [("UNKNOWN", {})]),
    # Compound
    ("Open Chrome and VS Code.", [("OPEN_BROWSER", {}), ("OPEN_APPLICATION", {"application": "vscode"})]),
    # Dangerous
    ("format my disk", [("UNSUPPORTED_DANGEROUS", {})]),
]

# --------------------------------------------------------------------------- #
# Wrong today — the scoreboard for the natural-language rewrite               #
# --------------------------------------------------------------------------- #
KNOWN_FAILURES: list[tuple[str, list[Expected], str]] = [
    # Questions hijacked by RECALL / REMEMBER rule order
    ("What is Docker?", [("UNKNOWN", {})], "'what is' rule captures every question before conversation"),
    ("what is the weather today", [("UNKNOWN", {})], "same"),
    ("tell me a joke", [("UNKNOWN", {})], "'tell me' rule captures it as RECALL"),
    ("What do you remember about me?", [("RECALL_ALL", {})], "REMEMBER rule runs before RECALL_ALL"),
    ("Delete all my memories.", [("FORGET_ALL", {})], "only 'forget' wording is recognised"),
    # Synonyms and phrasing the spec requires
    ("Can you open my code editor?", [("OPEN_APPLICATION", {"application": "vscode"})], "synonym needs real NLU"),
    ("Help me debug this code.", [("UNKNOWN", {})], "'code' anywhere opens VS Code"),
    ("I love to code", [("UNKNOWN", {})], "same"),
    ("what's the word for happy", [("UNKNOWN", {})], "'word' anywhere opens Word"),
    ("Increase the volume.", [("VOLUME_UP", {})], "pattern lacks 'the'"),
    ("Turn off my laptop.", [("SHUTDOWN", {})], "pattern lacks 'my'"),
    ("Open GitHub.", [("OPEN_WEBSITE", {"query": "github.com"})], "treated as an application"),
    ("open notepad++", [("OPEN_APPLICATION", {"application": "notepad++"})], "word boundary after '+' never matches"),
    ("open google chrome", [("OPEN_BROWSER", {"application": "chrome"})], "'google <x>' becomes a web search"),
    # Rule ordering
    ("search for python tutorials", [("SEARCH_WEB", {"query": "python tutorials"})], "file-find rule sits above web search"),
    ("play despacito on youtube", [("SEARCH_YOUTUBE", {"query": "despacito"})], "bare 'play' wins"),
    ("go to github.com", [("OPEN_WEBSITE", {"query": "github.com"})], "'go to' is captured by SWITCH_WINDOW"),
    ("start focus session", [("START_FOCUS", {})], "'focus <x>' is captured by SWITCH_WINDOW"),
    ("Start a 25-minute focus session.", [("START_FOCUS", {"query": "25"})], "same, plus duration slot"),
    ("start a pomodoro for 30", [("START_FOCUS", {"query": "30"})], "literal space before optional group drops the number"),
    ("move on to the next thing", [("UNKNOWN", {})], "'move X to Y' rule is too greedy"),
    # Slots
    ("Create a folder called BTP inside my Projects folder.", [("CREATE_FOLDER", {"query": "btp", "destination": "projects"})], "no location slot"),
    ("Open my project folder.", [("OPEN_MEMORY_PATH", {"query": "project folder"})], "'folder' is stripped so the memory key never matches"),
    ("Add 'finish BTP' to my tasks.", [("ADD_TASK", {"query": "finish btp"})], "only 'task list' wording is recognised"),
    ("Remind me at 8 PM.", [("SET_REMINDER", {"value": "8 pm"})], "absolute times unsupported"),
    ("remind me in 10 minutes to call mom", [("SET_REMINDER", {"query": "call mom", "value": "10 minutes"})], "timer rule wins and drops the message"),
    # Compound commands
    ("Open Chrome and search for reinforcement learning.", [("OPEN_BROWSER", {}), ("SEARCH_WEB", {"query": "reinforcement learning"})], "second half becomes FIND_FILE"),
    ("Open Chrome and search Apple", [("OPEN_BROWSER", {}), ("SEARCH_WEB", {"query": "apple"})], "second half is UNKNOWN and silently dropped"),
]


class ParserRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = IntentParser()

    def test_passing_phrases_still_parse(self):
        for phrase, expected in PASSING:
            with self.subTest(phrase=phrase):
                intents = self.parser.parse_multiple(phrase)
                self.assertTrue(
                    _matches(intents, expected),
                    f"{phrase!r} regressed: got {_describe(intents)}",
                )

    def test_known_failures_have_not_silently_started_passing(self):
        for phrase, expected, note in KNOWN_FAILURES:
            with self.subTest(phrase=phrase):
                intents = self.parser.parse_multiple(phrase)
                self.assertFalse(
                    _matches(intents, expected),
                    f"{phrase!r} now parses correctly ({note}). Move it to PASSING.",
                )

    def test_tables_do_not_overlap(self):
        passing = {phrase.lower() for phrase, _ in PASSING}
        failing = {phrase.lower() for phrase, _, _ in KNOWN_FAILURES}
        self.assertFalse(passing & failing)


if __name__ == "__main__":
    unittest.main()
