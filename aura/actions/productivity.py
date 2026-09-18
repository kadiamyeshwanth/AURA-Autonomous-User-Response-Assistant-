from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from pathlib import Path

from aura.actions.results import ExecutionResult
from aura.config.paths import aura_home
from aura.memory.storage import read_json, write_json

logger = logging.getLogger(__name__)


class ProductivityAction:
    """Timers, reminders, and a simple to-do list."""

    def __init__(self, tasks_file: Path | None = None) -> None:
        self._tasks_file = tasks_file or aura_home() / "tasks.json"
        self._active_timers: list[threading.Timer] = []
        raw = read_json(self._tasks_file, {})
        self._tasks: list[str] = raw.get("tasks", [])

    # ------------------------------------------------------------------ #
    # Timer                                                                #
    # ------------------------------------------------------------------ #

    def set_timer(self, duration_str: str, callback=None) -> ExecutionResult:
        """Set a timer. duration_str e.g. '10 minute', '30 second', '1 hour'."""
        seconds = self._parse_duration(duration_str)
        if seconds is None:
            return ExecutionResult(False, f"I couldn't understand that duration: '{duration_str}'.")
        label = self._human_duration(seconds)

        def _fire():
            msg = f"Time's up! Your {label} timer is done."
            logger.info(msg)
            if callback:
                callback(msg)

        t = threading.Timer(seconds, _fire)
        t.daemon = True
        t.start()
        self._active_timers.append(t)
        return ExecutionResult(True, f"Timer set for {label}.")

    # ------------------------------------------------------------------ #
    # Reminders                                                            #
    # ------------------------------------------------------------------ #

    def set_reminder(self, message: str, when: str, callback=None) -> ExecutionResult:
        """Set a simple time-based reminder."""
        seconds = self._parse_duration(when)
        if seconds is None:
            return ExecutionResult(False, f"I couldn't parse the time '{when}' for the reminder.")
        label = self._human_duration(seconds)

        def _fire():
            msg = f"Reminder: {message}"
            logger.info(msg)
            if callback:
                callback(msg)

        t = threading.Timer(seconds, _fire)
        t.daemon = True
        t.start()
        self._active_timers.append(t)
        return ExecutionResult(True, f"I'll remind you to {message} in {label}.")

    # ------------------------------------------------------------------ #
    # Focus / Pomodoro                                                     #
    # ------------------------------------------------------------------ #

    def start_focus_session(self, minutes_str: str | None = None, callback=None) -> ExecutionResult:
        mins = int(minutes_str) if minutes_str and minutes_str.isdigit() else 25
        result = self.set_timer(f"{mins} minute", callback=callback)
        return ExecutionResult(result.success, f"Focus session started for {mins} minutes. You've got this!")

    # ------------------------------------------------------------------ #
    # To-do                                                                #
    # ------------------------------------------------------------------ #

    def add_task(self, task: str) -> ExecutionResult:
        self._tasks.append(task)
        self._save_tasks()
        return ExecutionResult(True, f"Added to your task list: '{task}'.")

    def list_tasks(self) -> ExecutionResult:
        if not self._tasks:
            return ExecutionResult(True, "Your task list is empty. Either you're very efficient or very neglectful.")
        items = " | ".join(f"{i+1}. {t}" for i, t in enumerate(self._tasks))
        return ExecutionResult(True, f"Your tasks: {items}")

    def clear_tasks(self) -> ExecutionResult:
        count = len(self._tasks)
        self._tasks.clear()
        self._save_tasks()
        return ExecutionResult(True, f"Cleared {count} task{'s' if count != 1 else ''} from your list.")

    # ------------------------------------------------------------------ #
    # Internal                                                             #
    # ------------------------------------------------------------------ #

    def _save_tasks(self) -> None:
        write_json(self._tasks_file, {"tasks": self._tasks, "updated": datetime.now().isoformat()})

    @staticmethod
    def _parse_duration(text: str) -> int | None:
        """Convert '10 minute', '30 second', '1 hour' → seconds."""
        import re
        m = re.search(r"(\d+)\s*(second|sec|minute|min|hour|hr)", text.lower())
        if not m:
            return None
        n, unit = int(m.group(1)), m.group(2)
        if unit.startswith("sec"):
            return n
        if unit.startswith("min"):
            return n * 60
        return n * 3600

    @staticmethod
    def _human_duration(seconds: int) -> str:
        if seconds < 60:
            return f"{seconds} second{'s' if seconds != 1 else ''}"
        if seconds < 3600:
            m = seconds // 60
            return f"{m} minute{'s' if m != 1 else ''}"
        h = seconds // 3600
        return f"{h} hour{'s' if h != 1 else ''}"
