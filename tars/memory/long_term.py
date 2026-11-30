from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from tars.config.paths import tars_home
from tars.memory.storage import read_json, write_json

logger = logging.getLogger(__name__)


class LongTermMemory:
    """Persistent key-value store backed by <tars_home>/memory.json.

    The store holds arbitrary string values under user-chosen keys.
    All writes are immediately flushed to disk (atomic via temp file).

    Usage:
        mem.remember("project_folder", "D:\\Projects")
        mem.recall("project_folder")   # → "D:\\Projects"
        mem.forget("project_folder")
        mem.forget_all()
        mem.list_all()                  # → dict of all memories
    """

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or tars_home() / "memory.json"
        raw: dict[str, Any] = read_json(self._path, {})
        # Normalise legacy format — support both flat and versioned
        self._store: dict[str, dict[str, Any]] = (
            raw if raw.get("_version") else {"_version": 1, "items": raw}
        )
        if "items" not in self._store:
            self._store["items"] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def remember(self, key: str, value: str) -> None:
        """Store *value* under *key*, replacing any previous entry."""
        self._store["items"][key.lower().strip()] = {
            "value": value,
            "saved_at": datetime.now().isoformat(timespec="seconds"),
        }
        self._flush()
        logger.info("Memory stored: %r = %r", key, value)

    def recall(self, key: str) -> str | None:
        """Return the stored value for *key*, or None if absent."""
        entry = self._store["items"].get(key.lower().strip())
        return entry["value"] if entry else None

    def forget(self, key: str) -> bool:
        """Remove a single memory. Returns True if it existed."""
        existed = key.lower().strip() in self._store["items"]
        self._store["items"].pop(key.lower().strip(), None)
        if existed:
            self._flush()
        return existed

    def forget_all(self) -> int:
        """Delete all memories. Returns the number removed."""
        count = len(self._store["items"])
        self._store["items"] = {}
        self._flush()
        return count

    def list_all(self) -> dict[str, str]:
        """Return all memories as {key: value} without metadata."""
        return {k: v["value"] for k, v in self._store["items"].items()}

    def search(self, query: str) -> dict[str, str]:
        """Return memories whose key or value contain *query* (case-insensitive)."""
        q = query.lower()
        return {
            k: v["value"]
            for k, v in self._store["items"].items()
            if q in k or q in v["value"].lower()
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _flush(self) -> None:
        write_json(self._path, self._store)
