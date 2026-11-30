from __future__ import annotations

from tars.core.models import Intent

_PLAIN = {
    "VOLUME_UP": "turn the volume up", "VOLUME_DOWN": "turn the volume down", "MUTE": "mute the sound",
    "UNMUTE": "unmute the sound", "MEDIA_PLAY": "play or pause media", "MEDIA_PAUSE": "pause media",
    "MEDIA_NEXT": "skip to the next track", "MEDIA_PREV": "go back a track",
    "TAKE_SCREENSHOT": "take a screenshot", "LOCK_PC": "lock your computer",
    "SHUTDOWN": "shut down your computer", "RESTART": "restart your computer", "SIGN_OUT": "sign you out",
    "OPEN_SETTINGS": "open Windows Settings", "CLEAR_TASKS": "clear your task list",
    "FORGET_ALL": "forget everything I remember", "GIT_STATUS": "check git status",
    "RUN_TESTS": "open a terminal for your tests", "START_DEV_SERVER": "open a terminal for your dev server",
    "GIT_PUSH": "push your commits to the remote", "GIT_PULL": "pull the latest changes",
    "CHECK_WEATHER": "check the weather", "DAILY_BRIEFING": "give you your briefing",
    "DESCRIBE_SCREEN": "look at your screen and answer", "SAFE_MODE_ON": "turn safe mode on", "SAFE_MODE_OFF": "turn safe mode off",
    "NOTES_SEARCH": "search your notes", "NOTES_ASK": "answer from your notes", "NOTES_REINDEX": "reindex your notes", "CALENDAR_NEXT": "check your next event",
    "CALENDAR_DAY": "read your calendar", "GITHUB_MINE": "open your GitHub page", "GITHUB_REPO": "open the repository on GitHub",
}


def describe_intent(intent: Intent, app_display: dict[str, str] | None = None) -> str:
    """A short human phrase for what *intent* would do: "open Chrome", "set a 10 minutes timer".

    Used when TARS has to say back an interpretation before acting on it.
    """
    app = intent.application or ""
    query = intent.query or ""
    display = (app_display or {}).get(app, app.replace("_", " ").title() if app else "")
    match intent.name:
        case "OPEN_APPLICATION" | "OPEN_DISCOVERED_APPLICATION":
            return f"open {display or query}"
        case "OPEN_BROWSER":
            return f"open {display}" if app else "open your browser"
        case "OPEN_WEBSITE":
            return f"open {query}"
        case "SEARCH_WEB":
            return f"search the web for {query}"
        case "OPEN_YOUTUBE":
            return "open YouTube"
        case "SEARCH_YOUTUBE":
            return f"search YouTube for {query}"
        case "OPEN_FOLDER":
            return f"open your {app.title()} folder"
        case "OPEN_MEMORY_PATH":
            return f"open your {query}"
        case "CREATE_FOLDER":
            return f"create a folder called {query}" + (f" inside {intent.destination}" if intent.destination else "")
        case "CREATE_FILE":
            return f"create a file called {query}" + (f" inside {intent.destination}" if intent.destination else "")
        case "DELETE_FILE":
            return f"move {query} to the Recycle Bin"
        case "RENAME_FILE":
            return f"rename {query} to {intent.destination}"
        case "MOVE_FILE":
            return f"move {query} to {intent.destination}"
        case "CLOSE_APPLICATION":
            return f"close {app}"
        case "SWITCH_WINDOW":
            return f"switch to {app}"
        case "SET_VOLUME":
            return f"set the volume to {query} percent"
        case "SET_TIMER":
            return f"set a {query} timer"
        case "SET_REMINDER":
            what = "" if query in {"", "that", "this", "it"} else f" to {query}"
            when = intent.value or ""
            joiner = "at" if when and when[0].isdigit() and not any(u in when for u in ("min", "sec", "hour", "hr")) else "in"
            return f"remind you{what} {joiner} {when}".strip()
        case "START_FOCUS":
            return f"start a {query or 25}-minute focus session"
        case "ADD_TASK":
            return f"add '{query}' to your tasks"
        case "REMEMBER":
            return f"remember that your {intent.key} is {intent.value}" if intent.key and intent.value else f"remember '{query}'"
        case "FORGET":
            return f"forget '{intent.key}'"
        case "GIT_COMMAND":
            return f"run git {query}"
        case "OPEN_PROJECT":
            return f"open your {query} project" + (" in a terminal" if intent.value == "terminal" else "")
        case "GIT_BRANCH":
            return f"create a branch called {query}"
        case "GIT_CHECKOUT":
            return f"switch to the branch {query}"
        case "GIT_COMMIT":
            return f"commit everything with the message '{query}'"
        case _:
            return _PLAIN.get(intent.name, intent.name.lower().replace("_", " "))
