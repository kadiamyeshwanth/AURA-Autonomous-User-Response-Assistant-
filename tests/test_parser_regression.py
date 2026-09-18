"""Parser regression scoreboard.

Two tables drive this file:

* ``PASSING`` — phrases the deterministic parser handles today. Any
  regression fails.
* ``KNOWN_FAILURES`` — phrasings the regex layer gets wrong today, each with
  the intent it *should* produce. The test asserts they still fail; when a
  fix makes one pass, the test tells you to move it to ``PASSING``.

Expectations are ``(INTENT_NAME, {slot: value})`` tuples; only the listed
slots are compared. Slot values keep the user's original casing.

History: on 2026-09-18 the table started with 40 passing / 28 failing. The
week-2 parser rewrite promoted all 28. The failures listed now are
paraphrases that need the LLM classifier (``aura.nlp.llm_intent``), which
this file deliberately does not exercise — it scores the offline fast path.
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
    # Applications — synonyms, verbs, wake-word noise
    ("Open VS Code.", [("OPEN_APPLICATION", {"application": "vscode"})]),
    ("Launch VS Code.", [("OPEN_APPLICATION", {"application": "vscode"})]),
    ("Start Visual Studio Code.", [("OPEN_APPLICATION", {"application": "vscode"})]),
    ("Bring up VS Code.", [("OPEN_APPLICATION", {"application": "vscode"})]),
    ("Can you open my code editor?", [("OPEN_APPLICATION", {"application": "vscode"})]),
    ("hey aura can you open calculator", [("OPEN_APPLICATION", {"application": "calculator"})]),
    ("Yara can you open Spotify", [("OPEN_APPLICATION", {"application": "spotify"})]),
    ("Calculator", [("OPEN_APPLICATION", {"application": "calculator"})]),
    ("Open the terminal.", [("OPEN_APPLICATION", {"application": "windows_terminal"})]),
    ("open notepad++", [("OPEN_APPLICATION", {"application": "notepad++"})]),
    ("open google chrome", [("OPEN_BROWSER", {"application": "chrome"})]),
    ("Open Chrome.", [("OPEN_BROWSER", {"application": "chrome"})]),
    ("Open my browser.", [("OPEN_BROWSER", {"application": None})]),
    ("Close Chrome.", [("CLOSE_APPLICATION", {"application": "chrome"})]),
    ("close explorer", [("CLOSE_APPLICATION", {"application": "explorer"})]),
    # Sentences that merely contain an app name are conversation
    ("Help me debug this code.", [("UNKNOWN", {})]),
    ("I love to code", [("UNKNOWN", {})]),
    ("what's the word for happy", [("UNKNOWN", {})]),
    # Folders and files
    ("Open my Downloads folder.", [("OPEN_FOLDER", {"application": "downloads"})]),
    ("Create a folder called Projects.", [("CREATE_FOLDER", {"query": "Projects", "destination": None})]),
    ("Create a folder called BTP inside my Projects folder.", [("CREATE_FOLDER", {"query": "BTP", "destination": "Projects"})]),
    ("Create a text file.", [("CREATE_FILE", {})]),
    ("Find my resume.", [("FIND_FILE", {"query": "resume"})]),
    ("Search for PDF files.", [("FIND_FILE", {"query": "PDF"})]),
    ("Show me files modified today.", [("FIND_RECENT", {"query": "today"})]),
    ("delete the file C:/tmp/x.txt", [("DELETE_FILE", {"query": "C:/tmp/x.txt"})]),
    ("Delete this file.", [("DELETE_FILE", {"query": "this file"})]),
    ("delete all my files", [("UNKNOWN", {})]),
    ("rename budget.xlsx to budget-2026.xlsx", [("RENAME_FILE", {"query": "budget.xlsx", "destination": "budget-2026.xlsx"})]),
    ("Move this file to Documents.", [("MOVE_FILE", {"query": "this file", "destination": "Documents"})]),
    ("move on to the next thing", [("UNKNOWN", {})]),
    # System
    ("Take a screenshot.", [("TAKE_SCREENSHOT", {})]),
    ("Mute the volume.", [("MUTE", {})]),
    ("unmute", [("UNMUTE", {})]),
    ("turn it up", [("VOLUME_UP", {})]),
    ("Increase the volume.", [("VOLUME_UP", {})]),
    ("can you reduce the volume to 50%", [("SET_VOLUME", {"query": "50"})]),
    ("What's my battery percentage?", [("CHECK_BATTERY", {})]),
    ("How much storage do I have?", [("CHECK_STORAGE", {})]),
    ("Lock my laptop.", [("LOCK_PC", {})]),
    ("Turn off my laptop.", [("SHUTDOWN", {})]),
    ("Restart my laptop.", [("RESTART", {})]),
    ("restart chrome", [("UNKNOWN", {})]),
    ("Open Windows settings.", [("OPEN_SETTINGS", {})]),
    ("what is my ip", [("CHECK_IP", {})]),
    ("what time is it", [("CHECK_TIME", {})]),
    ("what is using the most CPU", [("TOP_PROCESSES", {})]),
    ("am I online", [("CHECK_NETWORK", {})]),
    ("switch to Chrome", [("SWITCH_WINDOW", {"application": "Chrome"})]),
    ("show my command history", [("SHOW_HISTORY", {})]),
    # Web
    ("Search Google for reinforcement learning.", [("SEARCH_WEB", {"query": "reinforcement learning"})]),
    ("search for python tutorials", [("SEARCH_WEB", {"query": "python tutorials"})]),
    ("AURA, can you search about ice creams", [("SEARCH_WEB", {"query": "ice creams"})]),
    ("Open YouTube.", [("OPEN_YOUTUBE", {})]),
    ("Search YouTube for Python tutorials.", [("SEARCH_YOUTUBE", {"query": "Python tutorials"})]),
    ("play despacito on youtube", [("SEARCH_YOUTUBE", {"query": "despacito"})]),
    ("open github.com", [("OPEN_WEBSITE", {"query": "github.com"})]),
    ("go to github.com", [("OPEN_WEBSITE", {"query": "github.com"})]),
    ("Open GitHub.", [("OPEN_WEBSITE", {"query": "github.com"})]),
    ("Open my GitHub.", [("OPEN_WEBSITE", {"query": "github.com"})]),
    ("can you open Amazon", [("OPEN_WEBSITE", {"query": "amazon.com"})]),
    # Developer
    ("Check git status.", [("GIT_STATUS", {})]),
    ("git branch -D main", [("GIT_COMMAND", {"query": "branch -D main"})]),
    # Memory
    ("Remember that my project folder is D:/Projects.", [("REMEMBER", {"key": "project folder", "value": "D:/Projects"})]),
    ("Open my project folder.", [("OPEN_MEMORY_PATH", {"query": "project folder"})]),
    ("remember that I prefer Chrome", [("REMEMBER", {"key": "browser", "value": "chrome"})]),
    ("what is my name", [("RECALL", {"key": "name"})]),
    ("What do you remember about me?", [("RECALL_ALL", {})]),
    ("Delete all my memories.", [("FORGET_ALL", {})]),
    ("forget that", [("FORGET", {"key": "that"})]),
    # Productivity
    ("Set a timer for 10 minutes.", [("SET_TIMER", {"query": "10 minutes"})]),
    ("remind me to call mom in 5 minutes", [("SET_REMINDER", {"query": "call mom", "value": "5 minutes"})]),
    ("remind me in 10 minutes to call mom", [("SET_REMINDER", {"query": "call mom", "value": "10 minutes"})]),
    ("Remind me at 8 PM.", [("SET_REMINDER", {"query": "that", "value": "8 PM"})]),
    ("Add 'finish BTP' to my tasks.", [("ADD_TASK", {"query": "finish BTP"})]),
    ("add finish AURA to my task list", [("ADD_TASK", {"query": "finish AURA"})]),
    ("start focus session", [("START_FOCUS", {"query": "25"})]),
    ("Start a 25-minute focus session.", [("START_FOCUS", {"query": "25"})]),
    ("start a pomodoro for 30", [("START_FOCUS", {"query": "30"})]),
    # Conversation must stay conversation
    ("Explain reinforcement learning to me.", [("UNKNOWN", {})]),
    ("What is Docker?", [("UNKNOWN", {})]),
    ("what is the weather today", [("CHECK_WEATHER", {})]),
    ("will it rain tomorrow", [("CHECK_WEATHER", {})]),
    ("give me my daily briefing", [("DAILY_BRIEFING", {})]),
    ("AURA, what is this error?", [("DESCRIBE_SCREEN", {"value": "window"})]),
    ("enter safe mode", [("SAFE_MODE_ON", {})]),
    ("search my notes for retry logic", [("NOTES_SEARCH", {"query": "retry logic"})]),
    ("what did I write about the database schema", [("NOTES_ASK", {"query": "the database schema"})]),
    ("ask my notes: when is the thesis deadline", [("NOTES_ASK", {"query": "when is the thesis deadline"})]),
    ("exit safe mode", [("SAFE_MODE_OFF", {})]),
    ("what meetings do I have today", [("CALENDAR_DAY", {"query": "today"})]),
    ("what's on my calendar tomorrow", [("CALENDAR_DAY", {"query": "tomorrow"})]),
    ("when is my next meeting", [("CALENDAR_NEXT", {})]),
    ("open my pull requests", [("GITHUB_MINE", {"query": "pulls"})]),
    ("what issues are assigned to me", [("UNKNOWN", {})]),
    ("open this repo on github", [("GITHUB_REPO", {"query": ""})]),
    ("open the current project's issues on github", [("GITHUB_REPO", {"query": "issues"})]),
    ("what's on my screen", [("DESCRIBE_SCREEN", {"value": "screen"})]),
    ("why is this code highlighted red", [("DESCRIBE_SCREEN", {"value": "window"})]),
    ("what does this button do", [("DESCRIBE_SCREEN", {"value": "window"})]),
    ("summarize this page", [("DESCRIBE_SCREEN", {"value": "window"})]),
    ("what's my day looking like", [("DAILY_BRIEFING", {})]),
    ("tell me a joke", [("UNKNOWN", {})]),
    ("who created you", [("UNKNOWN", {})]),
    ("Hi, how are you?", [("UNKNOWN", {})]),
    # Compound
    ("Open Chrome and VS Code.", [("OPEN_BROWSER", {}), ("OPEN_APPLICATION", {"application": "vscode"})]),
    ("Open Chrome and search for reinforcement learning.", [("OPEN_BROWSER", {}), ("SEARCH_WEB", {"query": "reinforcement learning"})]),
    ("Open Chrome and search Apple", [("OPEN_BROWSER", {}), ("SEARCH_WEB", {"query": "Apple"})]),
    ("search for cats and dogs", [("SEARCH_WEB", {"query": "cats and dogs"})]),
    ("Open VS Code, open my BTP project, and start the terminal.",
     [("OPEN_APPLICATION", {"application": "vscode"}), ("OPEN_PROJECT", {"query": "BTP"}), ("OPEN_APPLICATION", {"application": "windows_terminal"})]),
    # Projects and git workflow
    ("open my BTP project", [("OPEN_PROJECT", {"query": "BTP", "value": None})]),
    ("Open my Build Beyond project", [("OPEN_PROJECT", {"query": "Build Beyond"})]),
    ("work on aura", [("OPEN_PROJECT", {"query": "aura"})]),
    ("open a terminal in my BTP project", [("OPEN_PROJECT", {"query": "BTP", "value": "terminal"})]),
    ("create a new branch called feature-login", [("GIT_BRANCH", {"query": "feature-login"})]),
    ("switch to the main branch", [("GIT_CHECKOUT", {"query": "main"})]),
    ("checkout develop", [("GIT_CHECKOUT", {"query": "develop"})]),
    ("commit with message 'fix auth bug'", [("GIT_COMMIT", {"query": "fix auth bug"})]),
    ("commit everything saying Add login form", [("GIT_COMMIT", {"query": "Add login form"})]),
    ("commit", [("GIT_COMMIT", {"query": None})]),
    ("push my changes to github", [("GIT_PUSH", {})]),
    ("pull the latest changes", [("GIT_PULL", {})]),
    ("what branch am I on", [("GIT_COMMAND", {"query": "branch --show-current"})]),
    # Dangerous
    ("format my disk", [("UNSUPPORTED_DANGEROUS", {})]),
]

# --------------------------------------------------------------------------- #
# Beyond the regex layer — the LLM classifier's job                            #
# --------------------------------------------------------------------------- #
KNOWN_FAILURES: list[tuple[str, list[Expected], str]] = [
    ("I need to see my downloads", [("OPEN_FOLDER", {"application": "downloads"})], "no open verb"),
    ("Put the sound down a bit", [("VOLUME_DOWN", {})], "paraphrase"),
    ("Get rid of the file report.docx", [("DELETE_FILE", {"query": "report.docx"})], "paraphrase"),
    ("Take me to the settings", [("OPEN_SETTINGS", {})], "paraphrase"),
    ("Is my laptop plugged in?", [("CHECK_BATTERY", {})], "paraphrase"),
    ("Could you fire up the thing I write programs in", [("OPEN_APPLICATION", {"application": "vscode"})], "description, not a name"),
    ("Make a new directory for my thesis on the desktop", [("CREATE_FOLDER", {"query": "thesis", "destination": "desktop"})], "name is implicit"),
    ("Wake me in twenty minutes", [("SET_TIMER", {"query": "20 minutes"})], "spelled-out numbers"),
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
