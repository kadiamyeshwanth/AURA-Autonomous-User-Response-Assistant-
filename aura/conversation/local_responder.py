from __future__ import annotations

from aura.conversation.ollama import OllamaClient
from aura.personality import PersonalityProfile


class LocalAIConversation:
    """Ollama-backed, local-only conversation.

    The caller supplies the recent history (from ``ShortTermMemory``), which
    includes the results of computer actions, so the model knows what AURA
    actually did and never has to guess.
    """

    def __init__(self, client: OllamaClient | None = None) -> None:
        self._client = client or OllamaClient()

    def respond(self, text: str, history: list[dict[str, str]] | None = None) -> str | None:
        system = PersonalityProfile.from_settings().system_prompt()
        messages = [{"role": "system", "content": system}, *(history or []), {"role": "user", "content": text}]
        answer = self._client.chat(messages, timeout=15)
        return answer.strip() if answer else None
