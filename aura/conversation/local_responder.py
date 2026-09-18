from __future__ import annotations

import json
import os
import socket
import time
from collections import deque
from urllib.error import URLError
from urllib.request import Request, urlopen


class LocalAIConversation:
    """Ollama-backed, local-only conversation with session memory."""

    _SYSTEM = "You are AURA, a helpful Windows desktop assistant. Be concise and remember context. Use dry adult dark humor, but no explicit sexual content, slurs, hate, harassment, or harmful advice. Never claim you executed a computer action."

    def __init__(self) -> None:
        self._history: deque[dict[str, str]] = deque(maxlen=12)
        self._model = os.getenv("AURA_OLLAMA_MODEL", "gemma3")
        self._unavailable_until = 0.0

    def _available(self) -> bool:
        """Avoid blocking every conversation turn when Ollama is not running."""
        if time.monotonic() < self._unavailable_until:
            return False
        try:
            with socket.create_connection(("127.0.0.1", 11434), timeout=0.25):
                return True
        except OSError:
            self._unavailable_until = time.monotonic() + 30
            return False

    def respond(self, text: str) -> str | None:
        if not self._available():
            return None
        messages = [{"role": "system", "content": self._SYSTEM}, *self._history, {"role": "user", "content": text}]
        data = json.dumps({"model": self._model, "messages": messages, "stream": False}).encode()
        request = Request("http://localhost:11434/api/chat", data=data, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=15) as response:
                answer = json.loads(response.read())["message"]["content"].strip()
        except (URLError, TimeoutError, OSError, KeyError, json.JSONDecodeError):
            self._unavailable_until = time.monotonic() + 30
            return None
        self._history.extend(({"role": "user", "content": text}, {"role": "assistant", "content": answer}))
        return answer
