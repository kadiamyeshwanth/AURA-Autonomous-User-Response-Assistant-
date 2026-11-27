"""Memory for the brain: long-term facts, retrieval, and the saved conversation.

* Long-term memory is the same ``memory.json`` the command system uses
  ("remember that my city is Hyderabad"), so there is one store. Each item
  is a short topic key and a fact.
* Retrieval picks the memories relevant to the current message (BM25 over
  topic + fact); small stores are included whole. The model never gets
  the entire store blindly once it grows.
* Secrets are refused: passwords, API keys, card or account numbers and
  government IDs are never stored, even when asked.
* The conversation (rolling summary + recent turns) is saved to
  ``conversation.json`` so context survives a restart.
* ``memory_enabled = false`` turns all of it off.
"""
from __future__ import annotations

import logging
import math
import re
import threading
from collections import Counter
from datetime import datetime

from aura.config.paths import aura_home
from aura.config.settings import get_settings
from aura.knowledge import tokenize
from aura.memory.long_term import LongTermMemory
from aura.memory.storage import read_json, write_json

logger = logging.getLogger(__name__)

_SENSITIVE = [
    re.compile(r"\b(pass ?word|passcode|pin|otp|one[- ]time code|cvv|security code|secret key|api[ _-]?key|token)\b", re.I),
    re.compile(r"\b(?:\d[ -]?){13,19}\b"),                        # card / account numbers
    re.compile(r"\b(sk|gsk|ghp|xox[bp]|AKIA)[-_][A-Za-z0-9_-]{8,}"),   # common key prefixes
    re.compile(r"\b(aadhaar|ssn|social security|passport (?:no|number)|pan card)\b", re.I),
    re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"),                     # 12-digit ID numbers
]


def looks_sensitive(text: str) -> bool:
    return any(p.search(text) for p in _SENSITIVE)


def _slug(text: str) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return " ".join(words[:6]) or "note"


class MemoryManager:
    def __init__(self, long_term: LongTermMemory | None = None, settings=None) -> None:
        self.settings = settings or get_settings()
        self.long_term = long_term or LongTermMemory()
        self._conv_path = aura_home() / "conversation.json"
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self.settings.get("memory_enabled", True))

    # ---- long-term facts ---------------------------------------------------

    def items(self) -> dict[str, str]:
        return self.long_term.list_all()

    def remember(self, fact: str, topic: str | None = None) -> str:
        fact = " ".join(str(fact).split())
        if not self.enabled:
            return "Memory is switched off, so nothing was saved."
        if not fact:
            return "Nothing to remember."
        if looks_sensitive(fact) or looks_sensitive(topic or ""):
            return ("Refused: that looks like a password, key, card/account number or ID. I don't store "
                    "secrets; a password manager is the right place for those.")
        key = _slug(topic or fact)
        previous = self.long_term.recall(key)
        self.long_term.remember(key, fact[:500])
        return f"Saved under '{key}'." + (f" (replaced: {previous})" if previous and previous != fact else "")

    def forget(self, what: str) -> str:
        what = what.strip().lower()
        if what in ("everything", "all", "all memories"):
            n = self.long_term.forget_all()
            return f"Forgot all {n} memories."
        if self.long_term.forget(what) or self.long_term.forget(_slug(what)):
            return f"Forgot '{what}'."
        hits = self.relevant(what, limit=3, always_all=False)
        if len(hits) == 1:
            key = next(iter(hits))
            self.long_term.forget(key)
            return f"Forgot '{key}': {hits[key]}"
        if hits:
            return "Several memories match: " + "; ".join(f"'{k}'" for k in hits) + ". Which one?"
        return f"No memory matches '{what}'."

    def relevant(self, query: str, limit: int = 6, *, always_all: bool = True) -> dict[str, str]:
        """The memories that matter for *query*. Small stores come back whole."""
        if not self.enabled:
            return {}
        items = self.items()
        if not items:
            return {}
        if always_all and len(items) <= 8:
            return dict(items)
        docs = {k: tokenize(f"{k} {v}") for k, v in items.items()}
        q = tokenize(query)
        if not q:
            return {}
        n = len(docs)
        avg = sum(len(d) for d in docs.values()) / n
        df = Counter(t for d in docs.values() for t in set(d))
        scores = {}
        for key, terms in docs.items():
            tf = Counter(terms)
            s = 0.0
            for t in q:
                if t in tf:
                    idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                    s += idf * tf[t] * 2.5 / (tf[t] + 1.5 * (0.25 + 0.75 * len(terms) / avg))
            if s > 0:
                scores[key] = s
        best = sorted(scores, key=scores.get, reverse=True)[:limit]
        return {k: items[k] for k in best}

    # ---- conversation persistence -----------------------------------------

    def load_conversation(self) -> tuple[str, list[dict]]:
        if not self.enabled:
            return "", []
        data = read_json(self._conv_path, {}) or {}
        messages = [m for m in data.get("messages", []) if m.get("role") in ("user", "assistant") and m.get("content")]
        return str(data.get("summary", "")), messages[-40:]

    def save_conversation(self, summary: str, messages: list[dict]) -> None:
        if not self.enabled:
            return
        keep = [{"role": m["role"], "content": m["content"]} for m in messages
                if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) and m["content"]]
        with self._lock:
            try:
                write_json(self._conv_path, {"saved_at": datetime.now().isoformat(timespec="seconds"),
                                             "summary": summary, "messages": keep[-40:]})
            except OSError as exc:
                logger.warning("Couldn't save the conversation: %s", exc)

    def clear_conversation(self) -> None:
        with self._lock:
            try:
                self._conv_path.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("Couldn't clear the conversation: %s", exc)
