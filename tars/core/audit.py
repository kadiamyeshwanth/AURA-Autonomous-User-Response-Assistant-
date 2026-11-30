from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from tars.config.paths import tars_home


class CommandAudit:
    """Small local append-only history with basic secret masking."""

    _SECRET = re.compile(r"(?i)\b(api[_ -]?key|password|token|secret)\b\s*(?:is|=|:)?\s*\S+")

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or tars_home() / "logs" / "commands.jsonl"
        self._lock = threading.Lock()

    def record(self, text: str, intent: str, success: bool, response: str) -> None:
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "command": self._mask(text),
            "intent": intent,
            "success": success,
            "response": self._mask(response),
        }
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def recent(self, limit: int = 10) -> list[dict[str, object]]:
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()[-limit:]
            return [json.loads(line) for line in reversed(lines)]
        except (OSError, json.JSONDecodeError):
            return []

    @classmethod
    def _mask(cls, value: str) -> str:
        return cls._SECRET.sub(r"\1 [redacted]", value)
