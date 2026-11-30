from __future__ import annotations

from dataclasses import dataclass

from tars.core.models import Intent, RiskLevel


@dataclass(frozen=True)
class PermissionDecision:
    allowed: bool
    risk: RiskLevel
    reason: str = ""


# Intents that can always execute immediately
_SAFE = frozenset({
    "OPEN_APPLICATION", "OPEN_FOLDER", "OPEN_BROWSER", "SEARCH_WEB",
    "OPEN_YOUTUBE", "SEARCH_YOUTUBE", "OPEN_WEBSITE", "OPEN_SETTINGS",
    "OPEN_MEMORY_PATH",
    "CHECK_BATTERY", "CHECK_STORAGE", "CHECK_TIME",
    "READ_CLIPBOARD", "CHECK_NETWORK", "CHECK_IP", "TOP_PROCESSES", "SWITCH_WINDOW",
    "SHOW_HISTORY",
    "LIST_WORKFLOWS", "CHECK_WEATHER", "DAILY_BRIEFING", "PLUGIN", "DESCRIBE_SCREEN",
    "CALENDAR_DAY", "CALENDAR_NEXT", "GITHUB_MINE", "GITHUB_REPO", "SAFE_MODE_ON", "SAFE_MODE_OFF",
    "NOTES_SEARCH", "NOTES_ASK", "NOTES_REINDEX",
    "TAKE_SCREENSHOT",
    "VOLUME_UP", "VOLUME_DOWN", "MUTE", "UNMUTE", "SET_VOLUME",
    "MEDIA_PLAY", "MEDIA_PAUSE", "MEDIA_NEXT", "MEDIA_PREV",
    "REMEMBER", "RECALL", "RECALL_ALL", "FORGET", "FORGET_ALL",
    "FIND_FILE", "GIT_STATUS", "RUN_TESTS", "START_DEV_SERVER", "OPEN_PROJECT",
    "SET_TIMER", "SET_REMINDER", "START_FOCUS",
    "ADD_TASK", "LIST_TASKS",
    "LOCK_PC",
})

# Intents that ask the user before proceeding
_CONFIRM = frozenset({
    "CLOSE_APPLICATION", "CREATE_FOLDER", "CREATE_FILE", "RENAME_FILE", "DELETE_FILE", "MOVE_FILE", "SIGN_OUT", "GIT_COMMAND", "CLEAR_TASKS",
    "OPEN_DISCOVERED_APPLICATION", "GIT_BRANCH", "GIT_CHECKOUT", "GIT_COMMIT", "GIT_PUSH", "GIT_PULL",
    "PLUGIN_CONFIRM",
})

# These may never bypass confirmation: the setting only relaxes reversible
# convenience actions such as creating an empty item or closing an app.
# Launching an executable that is not on the allow-list is never "convenience".
_ALWAYS_CONFIRM = frozenset({"DELETE_FILE", "MOVE_FILE", "RENAME_FILE", "SIGN_OUT", "OPEN_DISCOVERED_APPLICATION",
                             "GIT_COMMIT", "GIT_PUSH"})

# Intents that are always high-risk
_HIGH_RISK = frozenset({
    "SHUTDOWN", "RESTART",
})


class SecurityPolicy:
    """Central policy point for every action before it reaches Windows."""

    @staticmethod
    def is_safe(name: str) -> bool:
        return name in _SAFE

    def evaluate(self, intent: Intent, *, confirmations_enabled: bool = True) -> PermissionDecision:
        name = intent.name
        if name in _SAFE:
            return PermissionDecision(True, RiskLevel.SAFE)
        if name in _CONFIRM:
            if not confirmations_enabled and name not in _ALWAYS_CONFIRM:
                return PermissionDecision(True, RiskLevel.SAFE)
            return PermissionDecision(
                False,
                RiskLevel.CONFIRMATION_REQUIRED,
                self._confirm_message(name, intent),
            )
        if name in _HIGH_RISK:
            return PermissionDecision(
                False,
                RiskLevel.HIGH_RISK,
                self._high_risk_message(name),
            )
        # UNKNOWN or unrecognised → treat as safe (will be handled as conversation)
        return PermissionDecision(True, RiskLevel.SAFE)

    @staticmethod
    def _confirm_message(name: str, intent: Intent) -> str:
        messages = {
            "RENAME_FILE": f"Rename {intent.query} to {intent.destination}?",
            "DELETE_FILE": f"That will move {intent.query} to the Recycle Bin. Are you sure?",
            "MOVE_FILE": f"Move {intent.query} to {intent.destination}?",
            "SIGN_OUT": "Are you sure you want to sign out?",
            "CLOSE_APPLICATION": f"Close {intent.application or 'that application'}? Unsaved work will be prompted for, not lost.",
            "CREATE_FOLDER": f"Create a folder called '{intent.query or 'New Folder'}'{' inside ' + intent.destination if intent.destination else ''}?",
            "CREATE_FILE": f"Create a file called '{intent.query or 'new_file.txt'}'{' inside ' + intent.destination if intent.destination else ''}?",
            "GIT_COMMAND": f"Run 'git {intent.query}' in {intent.value or 'the current project'}?",
            "GIT_BRANCH": f"Create a branch called '{intent.query}' in {intent.value or 'the current project'}?",
            "GIT_CHECKOUT": f"Switch to the branch '{intent.query}' in {intent.value or 'the current project'}?",
            "GIT_COMMIT": f"Stage everything in {intent.value or 'the current project'} and commit with the message '{intent.query}'?",
            "GIT_PUSH": f"Push {intent.value or 'the current project'} to its remote?",
            "GIT_PULL": f"Pull the latest changes into {intent.value or 'the current project'}?",
            "PLUGIN_CONFIRM": f"Run your '{intent.application}' plugin for that?",
            "CLEAR_TASKS": "That will clear your whole task list. Are you sure?",
            "OPEN_DISCOVERED_APPLICATION": (
                f"'{intent.application}' isn't an app I know. I found {intent.value} on your computer. "
                "Should I open it?"
            ),
        }
        return messages.get(name, "I need your confirmation before performing that action.")

    @staticmethod
    def _high_risk_message(name: str) -> str:
        messages = {
            "SHUTDOWN": "That will shut down your computer. Are you absolutely sure?",
            "RESTART": "That will restart your computer. Are you absolutely sure?",
        }
        return messages.get(name, "That is a high-risk action. Are you absolutely sure?")
