from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass
class Turn:
    role: str  # "user" or "assistant"
    text: str


class ShortTermMemory:
    """In-process conversation context buffer.

    Keeps the last *maxlen* turns so the AI can reference recent exchanges.
    Thread-safe for simple read/append usage (GIL-protected deque).
    """

    def __init__(self, maxlen: int = 10) -> None:
        self._turns: deque[Turn] = deque(maxlen=maxlen)

    def add(self, role: str, text: str) -> None:
        self._turns.append(Turn(role=role, text=text))

    def get_context(self) -> list[dict[str, str]]:
        """Return conversation history in OpenAI message-dict format."""
        return [{"role": t.role, "content": t.text} for t in self._turns]

    def get_recent_user_text(self) -> str | None:
        """Return the most recent user utterance, or None."""
        for turn in reversed(self._turns):
            if turn.role == "user":
                return turn.text
        return None

    def clear(self) -> None:
        self._turns.clear()

    def __len__(self) -> int:
        return len(self._turns)
