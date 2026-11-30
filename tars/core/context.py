from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_PLACEHOLDER = re.compile(r"^(?:this|that|it|this one|that one|the file|the folder|(?:this|that) (?:file|folder|directory|item))$", re.I)


@dataclass
class ConversationContext:
    """What recent turns were about, so short follow-ups resolve.

    "find my resume" → "open it" / "delete this file" / "move that to Documents"
    all refer to ``last_path``; "remember that my X is Y" → "forget that"
    refers to ``last_memory_key``.
    """

    last_path: Path | None = None
    last_memory_key: str | None = None
    last_project: Path | None = None  # where git commands and "run the tests" apply

    @staticmethod
    def is_placeholder(text: str | None) -> bool:
        return bool(text) and bool(_PLACEHOLDER.match(text.strip()))

    def resolve_path(self, text: str | None) -> str | None:
        """Return a concrete path for *text*, or None if it is an unresolvable placeholder."""
        if not self.is_placeholder(text):
            return text
        return str(self.last_path) if self.last_path else None
