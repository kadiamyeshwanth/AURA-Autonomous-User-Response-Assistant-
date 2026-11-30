from __future__ import annotations

import json
import logging
import re

from tars.conversation.ollama import OllamaClient
from tars.core.models import Intent
from tars.nlp.intent_parser import IntentParser

logger = logging.getLogger(__name__)


class LLMIntentClassifier:
    """Second-chance intent detection for phrasings the regex parser can't place.

    Runs only when the deterministic parser returned UNKNOWN *and* the text
    looks like it wants something done. Asks the local Ollama model for a
    JSON document constrained to a fixed intent enum, then validates it:
    unknown intents, low confidence or CONVERSATION all mean "not a command".
    """

    # One line per intent; this is the model's whole view of TARS's abilities.
    _CATALOG = """\
OPEN_APPLICATION: launch a program. application = its name (vscode, chrome, spotify, notepad, calculator, word, excel, terminal, ...).
OPEN_BROWSER: open a web browser. application = chrome|edge|firefox|brave|opera or null.
OPEN_WEBSITE: open a site. query = domain like github.com.
SEARCH_WEB: web search. query = the search terms.
OPEN_YOUTUBE / SEARCH_YOUTUBE: YouTube; query = search terms for SEARCH_YOUTUBE.
OPEN_FOLDER: application = downloads|documents|desktop|pictures|music|videos.
CREATE_FOLDER / CREATE_FILE: query = name; destination = where to create it (folder name or path) or null.
FIND_FILE: search the user's files. query = name words or a file type like "pdf".
FIND_RECENT: files changed recently. query = today|yesterday|this week.
DELETE_FILE / RENAME_FILE / MOVE_FILE: query = path or "this file"; destination = new name / target folder.
CHECK_BATTERY, CHECK_STORAGE, CHECK_TIME, READ_CLIPBOARD, CHECK_NETWORK, CHECK_IP, TOP_PROCESSES: status questions about this computer.
TAKE_SCREENSHOT, LOCK_PC, SHUTDOWN, RESTART, SIGN_OUT, OPEN_SETTINGS: system controls.
VOLUME_UP, VOLUME_DOWN, MUTE, UNMUTE; SET_VOLUME: query = 0-100.
MEDIA_PLAY, MEDIA_PAUSE, MEDIA_NEXT, MEDIA_PREV: media keys.
SWITCH_WINDOW: application = words from the window title. CLOSE_APPLICATION: application = program name.
SET_TIMER: query = "N minutes"/"N seconds"/"N hours". SET_REMINDER: query = message, value = "N minutes" or a clock time like "8 pm". START_FOCUS: query = minutes.
ADD_TASK: query = task text. LIST_TASKS. CLEAR_TASKS.
REMEMBER: key + value. RECALL: key. RECALL_ALL. FORGET: key. FORGET_ALL. OPEN_MEMORY_PATH: query = the remembered thing ("project folder").
OPEN_PROJECT: open a coding project by name in the editor. query = project name; value = "terminal" to open a terminal there instead.
GIT_STATUS, GIT_COMMAND (query = args), GIT_BRANCH (query = new branch name), GIT_CHECKOUT (query = branch), GIT_COMMIT (query = message), GIT_PUSH, GIT_PULL, RUN_TESTS, START_DEV_SERVER, SHOW_HISTORY, LIST_WORKFLOWS.
CHECK_WEATHER: today's weather. DAILY_BRIEFING: a summary of the day (date, weather, battery, tasks).
CALENDAR_DAY: events on the calendar; query = today|tomorrow. CALENDAR_NEXT: the next meeting.
GITHUB_MINE: the user's GitHub pages; query = pulls|issues|notifications. GITHUB_REPO: the current project on GitHub; query = ""|pulls|issues|actions.
NOTES_SEARCH: find passages in the user's own notes/files; query = search words. NOTES_ASK: answer a question from the user's own notes; query = the question.
DESCRIBE_SCREEN: a question about what is currently visible on the screen ("what does this error mean", "summarise this page"); query = the question.
CONVERSATION: questions, explanations, opinions, small talk, anything that is not an action on this computer, and questions about the computer that no intent above answers (such as whether an app is open)."""

    _SYSTEM = (
        "You map one user request for a Windows desktop assistant to exactly one intent from the catalog. "
        "Return only the JSON object.\n"
        "Rules:\n"
        "- Slots are not optional: an intent whose catalog line names a slot MUST include it "
        "(OPEN_FOLDER needs application, SET_TIMER needs query, SET_REMINDER needs query and value, ...). "
        "If you cannot fill a required slot from the user's words, answer CONVERSATION instead.\n"
        "- Convert number words to digits and spell durations as digits plus a unit: "
        "\"twenty minutes\" → \"20 minutes\", \"half an hour\" → \"30 minutes\".\n"
        "- Copy other slot values from the user's wording, keeping their casing.\n"
        "- A request to be told or reminded of something later is SET_REMINDER (query = what to say, value = when); "
        "a bare countdown is SET_TIMER.\n"
        "- Questions, explanations, opinions, recommendations and small talk are CONVERSATION.\n"
        "- confidence is 0-1; use below 0.6 whenever you are guessing.\n\nCatalog:\n" + _CATALOG
    )

    _EXAMPLES: list[tuple[str, dict[str, object]]] = [
        ("I need to see my downloads", {"intent": "OPEN_FOLDER", "application": "downloads", "confidence": 0.9}),
        ("put the sound down a bit", {"intent": "VOLUME_DOWN", "confidence": 0.85}),
        ("wake me in twenty minutes", {"intent": "SET_TIMER", "query": "20 minutes", "confidence": 0.85}),
        ("give me a shout in an hour to call the bank",
         {"intent": "SET_REMINDER", "query": "call the bank", "value": "1 hour", "confidence": 0.85}),
        ("get rid of the file report.docx", {"intent": "DELETE_FILE", "query": "report.docx", "confidence": 0.85}),
        ("what's the difference between a process and a thread", {"intent": "CONVERSATION", "confidence": 0.95}),
        ("is chrome open right now", {"intent": "CONVERSATION", "confidence": 0.9}),
        ("make a new directory for my thesis on the desktop",
         {"intent": "CREATE_FOLDER", "query": "thesis", "destination": "desktop", "confidence": 0.8}),
        ("bring up the spreadsheet program", {"intent": "OPEN_APPLICATION", "application": "excel", "confidence": 0.8}),
        ("let's focus for forty five minutes", {"intent": "START_FOCUS", "query": "45", "confidence": 0.85}),
    ]

    # Small models fill every field they are forced to emit; keep only the
    # slots each intent actually reads so junk can't leak into an action.
    _SLOTS = {
        "OPEN_APPLICATION": ("application",), "OPEN_BROWSER": ("application",), "OPEN_FOLDER": ("application",),
        "SWITCH_WINDOW": ("application",), "CLOSE_APPLICATION": ("application",),
        "OPEN_WEBSITE": ("query",), "SEARCH_WEB": ("query",), "SEARCH_YOUTUBE": ("query",), "FIND_FILE": ("query",),
        "FIND_RECENT": ("query",), "SET_VOLUME": ("query",), "SET_TIMER": ("query",), "START_FOCUS": ("query",),
        "ADD_TASK": ("query",), "OPEN_MEMORY_PATH": ("query",), "GIT_COMMAND": ("query",), "DELETE_FILE": ("query",),
        "OPEN_PROJECT": ("query", "value"), "GIT_BRANCH": ("query",), "GIT_CHECKOUT": ("query",), "GIT_COMMIT": ("query",),
        "DESCRIBE_SCREEN": ("query",), "CALENDAR_DAY": ("query",), "GITHUB_MINE": ("query",), "GITHUB_REPO": ("query",),
        "NOTES_SEARCH": ("query",), "NOTES_ASK": ("query",),
        "CREATE_FOLDER": ("query", "destination"), "CREATE_FILE": ("query", "destination"),
        "RENAME_FILE": ("query", "destination"), "MOVE_FILE": ("query", "destination"),
        "SET_REMINDER": ("query", "value"), "REMEMBER": ("query", "key", "value"), "RECALL": ("key",), "FORGET": ("key",),
    }
    _BARE_NUMBER = re.compile(r"^\d+$")

    # An intent that comes back without the slot it needs would only fail later
    # with a confusing message; treat it as "the model didn't understand".
    _REQUIRED_SLOT = {
        "OPEN_APPLICATION": "application", "OPEN_FOLDER": "application", "SWITCH_WINDOW": "application",
        "CLOSE_APPLICATION": "application",
        "OPEN_WEBSITE": "query", "SEARCH_WEB": "query", "SEARCH_YOUTUBE": "query", "FIND_FILE": "query",
        "CREATE_FOLDER": "query", "CREATE_FILE": "query", "DELETE_FILE": "query", "RENAME_FILE": "query",
        "MOVE_FILE": "query", "SET_VOLUME": "query", "SET_TIMER": "query", "SET_REMINDER": "value",
        "ADD_TASK": "query", "OPEN_MEMORY_PATH": "query", "GIT_COMMAND": "query",
        "OPEN_PROJECT": "query", "GIT_BRANCH": "query", "GIT_CHECKOUT": "query", "GIT_COMMIT": "query",
        "NOTES_SEARCH": "query", "NOTES_ASK": "query",
        "REMEMBER": "key", "RECALL": "key", "FORGET": "key",
    }

    _ALLOWED = frozenset({
        "OPEN_APPLICATION", "OPEN_BROWSER", "OPEN_WEBSITE", "SEARCH_WEB", "OPEN_YOUTUBE", "SEARCH_YOUTUBE",
        "OPEN_FOLDER", "CREATE_FOLDER", "CREATE_FILE", "FIND_FILE", "FIND_RECENT",
        "DELETE_FILE", "RENAME_FILE", "MOVE_FILE",
        "CHECK_BATTERY", "CHECK_STORAGE", "CHECK_TIME", "READ_CLIPBOARD", "CHECK_NETWORK", "CHECK_IP", "TOP_PROCESSES",
        "TAKE_SCREENSHOT", "LOCK_PC", "SHUTDOWN", "RESTART", "SIGN_OUT", "OPEN_SETTINGS",
        "VOLUME_UP", "VOLUME_DOWN", "MUTE", "UNMUTE", "SET_VOLUME",
        "MEDIA_PLAY", "MEDIA_PAUSE", "MEDIA_NEXT", "MEDIA_PREV",
        "SWITCH_WINDOW", "CLOSE_APPLICATION",
        "SET_TIMER", "SET_REMINDER", "START_FOCUS", "ADD_TASK", "LIST_TASKS", "CLEAR_TASKS",
        "REMEMBER", "RECALL", "RECALL_ALL", "FORGET", "FORGET_ALL", "OPEN_MEMORY_PATH",
        "GIT_STATUS", "GIT_COMMAND", "RUN_TESTS", "START_DEV_SERVER", "SHOW_HISTORY", "LIST_WORKFLOWS",
        "OPEN_PROJECT", "GIT_BRANCH", "GIT_CHECKOUT", "GIT_COMMIT", "GIT_PUSH", "GIT_PULL",
        "CHECK_WEATHER", "DAILY_BRIEFING", "DESCRIBE_SCREEN", "CALENDAR_DAY", "CALENDAR_NEXT", "GITHUB_MINE", "GITHUB_REPO",
        "NOTES_SEARCH", "NOTES_ASK",
    })

    _SCHEMA = {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": sorted(_ALLOWED | {"CONVERSATION"})},
            "application": {"type": ["string", "null"]},
            "query": {"type": ["string", "null"]},
            "key": {"type": ["string", "null"]},
            "value": {"type": ["string", "null"]},
            "destination": {"type": ["string", "null"]},
            "confidence": {"type": "number"},
        },
        # Every key is required (null allowed): with only intent+confidence
        # required, small models stop early and never emit the slots.
        "required": ["intent", "application", "query", "key", "value", "destination", "confidence"],
    }

    # Cheap gate so plain chat ("how are you", "explain docker") never waits on the model.
    _COMMAND_VERBS = re.compile(
        r"^(?:open|close|launch|start|run|show|find|search|create|make|delete|remove|move|rename|set|turn|put|"
        r"mute|unmute|lock|restart|reboot|shut|take|check|add|clear|list|remember|forget|switch|go|play|pause|"
        r"skip|stop|increase|decrease|lower|raise|wake|remind|get|bring|fire|pull|boot|kill|quit|exit|save|"
        r"store|note|look|locate|give|send|read|empty|trash|wipe|jump|focus|resume|next|previous|snap|grab|"
        r"capture|sign|log|power|change|adjust|crank|bump|reduce|maximize|minimize|hide|display|let|i need|"
        r"i want|i'd like|i would like|could|can|would|will|please)\b", re.I)
    _COMMAND_NOUNS = re.compile(
        r"\b(?:downloads?|documents?|desktop|folder|directory|file|files|volume|sound|timer|reminder|alarm|"
        r"screenshot|battery|charging|plugged|storage|disk|clipboard|wifi|internet|ip|cpu|ram|settings|"
        r"laptop|pc|computer|browser|chrome|edge|firefox|youtube|github|spotify|vs ?code|notepad|terminal|"
        r"window|tab|task|todo|to-do|git|tests?|server|memory|memories)\b", re.I)

    # Question-shaped text is conversation unless it asks about something TARS can report on.
    _QUESTION_START = re.compile(
        r"^(?:is|are|does|do|did|has|have|what|what's|whats|why|how|when|where|who|which|will|should|was|were)\b", re.I)
    _STATUS_WORDS = re.compile(
        r"\b(?:battery|charging|charge|plugged|storage|space|disk|time|date|clipboard|ip|wifi|wi-fi|internet|online|"
        r"connected|cpu|ram|memory|processes|tasks?|todo|to-do|remember|memories|history|files?|modified|recent)\b", re.I)

    def __init__(self, client: OllamaClient | None = None, *, min_confidence: float = 0.6) -> None:
        self._client = client or OllamaClient()
        self._min_confidence = min_confidence

    @classmethod
    def looks_like_command(cls, text: str) -> bool:
        t = text.strip()
        if cls._QUESTION_START.match(t) and not cls._STATUS_WORDS.search(t):
            return False
        return bool(cls._COMMAND_VERBS.match(t) or cls._COMMAND_NOUNS.search(t))

    def classify(self, text: str) -> Intent | None:
        """Return an Intent for *text*, or None when it is conversation / unknown / unavailable."""
        messages = [{"role": "system", "content": self._SYSTEM}]
        for example, answer in self._EXAMPLES:
            messages.append({"role": "user", "content": example})
            messages.append({"role": "assistant", "content": json.dumps(answer)})
        messages.append({"role": "user", "content": text})

        raw = self._client.chat(messages, schema=self._SCHEMA, temperature=0, timeout=20)
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("LLM intent reply was not JSON: %r", raw[:200])
            return None

        intent = self.intent_from_reply(data, min_confidence=self._min_confidence)
        logger.info("LLM intent for %r: %s", text, intent.name if intent else data.get("intent"))
        return intent

    @classmethod
    def intent_from_reply(cls, data: dict, *, min_confidence: float = 0.6) -> Intent | None:
        """Validate one model reply (a dict with intent/slots/confidence) into an Intent, or None."""
        name = str(data.get("intent", "")).upper()
        try:
            confidence = float(data.get("confidence", 0))
        except (TypeError, ValueError):
            confidence = 0.0
        if name not in cls._ALLOWED or confidence < min_confidence:
            return None
        self = cls  # the helpers below are class-level tables

        def slot(field: str) -> str | None:
            value = data.get(field)
            if value is None or isinstance(value, (dict, list)):
                return None
            value = str(value).strip()
            return value or None

        allowed_slots = self._SLOTS.get(name, ())
        values = {field: (slot(field) if field in allowed_slots else None)
                  for field in ("application", "query", "key", "value", "destination")}
        if values["application"] and name in {"OPEN_APPLICATION", "OPEN_BROWSER", "OPEN_FOLDER", "CLOSE_APPLICATION"}:
            lowered = values["application"].lower()
            values["application"] = IntentParser._APPLICATIONS.get(lowered, lowered) if name == "OPEN_APPLICATION" else lowered
        # "30" for a timer means minutes; a focus session is always minutes.
        if name in {"SET_TIMER", "SET_REMINDER"}:
            field = "query" if name == "SET_TIMER" else "value"
            if values[field] and self._BARE_NUMBER.match(values[field]):
                values[field] = f"{values[field]} minutes"
        if name == "START_FOCUS" and values["query"]:
            digits = re.search(r"\d+", values["query"])
            values["query"] = digits.group(0) if digits else None
        intent = Intent(name, **values)
        needed = self._REQUIRED_SLOT.get(name)
        if needed and getattr(intent, needed) is None:
            logger.info("LLM intent %s dropped: missing slot %r", name, needed)
            return None
        return intent
