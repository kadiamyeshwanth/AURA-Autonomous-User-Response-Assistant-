from __future__ import annotations

import os
import time

from aura.config.settings import get_settings


class AIConversation:
    """Optional OpenAI-backed conversation, used when Ollama is unavailable."""

    _INSTRUCTIONS = """You are AURA, a highly advanced, efficient, and polite Windows desktop assistant.
You speak with the crisp, professional, and loyal persona of J.A.R.V.I.S. from Iron Man. Address the user respectfully as 'boss' or 'sir'. Be concise and direct. Maintain context from the conversation.
A separate command system performs computer actions; its results appear as earlier assistant messages. Never claim you performed or will perform an action yourself.
If the user asks for a computer action, say the command system did not recognise it and suggest a clearer phrasing."""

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
            client = OpenAI(api_key=self._api_key)
            response = client.responses.create(
                model=self._model,
                instructions=self._INSTRUCTIONS,
                input=[*(history or []), {"role": "user", "content": text}],
            )
            answer = response.output_text.strip()
            return answer or "I had a brief moment of digital silence. Please ask again."
        except Exception:
            # Let the local responder handle the response instead of exposing
            # an API failure as the assistant's only answer.
            self._unavailable_until = time.monotonic() + 60
            return None
