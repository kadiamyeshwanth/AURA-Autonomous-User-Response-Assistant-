from __future__ import annotations

import os
import time
from collections import deque


class AIConversation:
    """Optional OpenAI-backed conversation with session-only short-term memory."""

    _INSTRUCTIONS = """You are AURA, a Windows desktop assistant. Reply naturally and concisely.
You have a dry, dark-adult-comedy tone, but never use explicit sexual content, slurs, hate, self-harm encouragement, or harassment. Maintain context from the conversation.
Do not claim you performed a computer action: AURA's separate command system handles that.
If asked for a dangerous computer action, explain that confirmation is required."""

    def __init__(self) -> None:
        self._history: deque[dict[str, str]] = deque(maxlen=12)
        self._api_key = os.getenv("OPENAI_API_KEY")
        self._model = os.getenv("AURA_MODEL", "gpt-5")
        self._unavailable_until = 0.0

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def respond(self, text: str) -> str | None:
        if not self.configured or time.monotonic() < self._unavailable_until:
            return None
        try:
            from openai import OpenAI
            client = OpenAI(api_key=self._api_key)
            response = client.responses.create(model=self._model, instructions=self._INSTRUCTIONS, input=[*self._history, {"role": "user", "content": text}])
            answer = response.output_text.strip()
            if not answer:
                return "I had a brief moment of digital silence. Please ask again."
            self._history.extend(({"role": "user", "content": text}, {"role": "assistant", "content": answer}))
            return answer
        except Exception:
            # Let the local responder handle the response instead of exposing
            # an API failure as the assistant's only answer.
            self._unavailable_until = time.monotonic() + 60
            return None
