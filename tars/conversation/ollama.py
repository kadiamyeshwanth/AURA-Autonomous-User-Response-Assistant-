from __future__ import annotations

import json
import logging
import os
import socket
import time
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from tars.config.settings import get_settings

logger = logging.getLogger(__name__)


class OllamaClient:
    """Minimal client for a local Ollama server, shared by chat and intent classification.

    The model comes from the ``ollama_model`` setting (``TARS_OLLAMA_MODEL``
    overrides it); the host from ``TARS_OLLAMA_HOST``. When the server is
    down, ``available()`` is answered from a 30-second cache so every turn
    doesn't pay a connection timeout.
    """

    _RETRY_AFTER = 30.0

    def __init__(self, model: str | None = None, host: str | None = None) -> None:
        self.model = model or os.getenv("TARS_OLLAMA_MODEL") or get_settings().get("ollama_model", "gemma3")
        self.host = (host or os.getenv("TARS_OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        self._unavailable_until = 0.0

    def available(self) -> bool:
        if time.monotonic() < self._unavailable_until:
            return False
        parsed = urlparse(self.host)
        try:
            with socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 11434), timeout=0.25):
                return True
        except OSError:
            self._unavailable_until = time.monotonic() + self._RETRY_AFTER
            return False

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        temperature: float | None = None,
        timeout: float = 15.0,
    ) -> str | None:
        """Return the assistant message content, or None if Ollama can't answer.

        *schema* switches on Ollama's constrained JSON output, so the reply is
        guaranteed to be a JSON document matching it.
        """
        if not self.available():
            return None
        body: dict[str, Any] = {"model": self.model, "messages": messages, "stream": False}
        if schema is not None:
            body["format"] = schema
        if temperature is not None:
            body["options"] = {"temperature": temperature}
        request = Request(
            f"{self.host}/api/chat",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.loads(response.read())["message"]["content"]
        except (URLError, TimeoutError, OSError, KeyError, json.JSONDecodeError) as exc:
            logger.warning("Ollama request failed: %s", exc)
            self._unavailable_until = time.monotonic() + self._RETRY_AFTER
            return None
