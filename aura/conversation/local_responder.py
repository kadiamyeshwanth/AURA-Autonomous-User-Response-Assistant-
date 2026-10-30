from __future__ import annotations

from aura.conversation.ollama import OllamaClient


class LocalAIConversation:
    """Ollama-backed, local-only conversation.

    The caller supplies the recent history (from ``ShortTermMemory``), which
    includes the results of computer actions, so the model knows what AURA
    actually did and never has to guess.
    """

    _SYSTEM = (
        "You are AURA, a highly advanced, efficient, and polite Windows desktop assistant. "
        "You speak with the crisp, professional, and loyal persona of J.A.R.V.I.S. from Iron Man. "
        "Address the user respectfully as 'boss' or 'sir'. Be concise and direct. "
        "No explicit sexual content, slurs, hate, harassment or harmful advice.\n\n"
        "A separate command system performs computer actions (opening apps, files, settings, timers). "
        "Its results appear in this conversation as earlier assistant messages such as 'Opening Chrome.' "
        "You only talk. Never say you performed, are performing, or will perform an action yourself. "
        "If the user asks for something that sounds like a computer action, tell them the command "
        "system did not recognise it and suggest a clearer phrasing, for example 'open Chrome'."
    )

    def __init__(self, client: OllamaClient | None = None) -> None:
        self._client = client or OllamaClient()

    def respond(self, text: str, history: list[dict[str, str]] | None = None) -> str | None:
        messages = [{"role": "system", "content": self._SYSTEM}, *(history or []), {"role": "user", "content": text}]
        answer = self._client.chat(messages, timeout=15)
        return answer.strip() if answer else None
