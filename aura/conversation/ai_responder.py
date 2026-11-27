from __future__ import annotations

import logging
import os
import time

from aura.config.settings import get_settings
from aura.personality import PersonalityProfile

logger = logging.getLogger(__name__)


class AIConversation:
    """Optional OpenAI-backed conversation, used when Ollama is unavailable."""

    def __init__(self) -> None:
        self._api_key = os.getenv("OPENAI_API_KEY")
        self._model = os.getenv("AURA_MODEL") or get_settings().get("openai_model", "gpt-4o-mini")
        self._unavailable_until = 0.0

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def respond(self, text: str, history: list[dict[str, str]] | None = None) -> str | None:
        if not self.configured or time.monotonic() < self._unavailable_until:
            return None
        try:
            from openai import OpenAI
            # Bounded: a spoken reply can't wait on the SDK's default retries.
            client = OpenAI(api_key=self._api_key, timeout=8.0, max_retries=0)
            response = client.responses.create(
                model=self._model,
                instructions=PersonalityProfile.from_settings().system_prompt(),
                input=[*(history or []), {"role": "user", "content": text}],
            )
            answer = response.output_text.strip()
            return answer or "I drew a blank. Ask me again."
        except Exception as exc:
            # Let the local responder handle the response instead of exposing
            # an API failure as the assistant's only answer. Quota and key
            # problems don't clear up in a minute, so they back off longer.
            kind = type(exc).__name__
            pause = 900 if kind in {"RateLimitError", "AuthenticationError", "PermissionDeniedError"} else 60
            logger.warning("OpenAI conversation failed (%s); using local replies for %d s", kind, pause)
            self._unavailable_until = time.monotonic() + pause
            return None
