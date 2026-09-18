from __future__ import annotations

import json
import logging

from aura.conversation.ollama import OllamaClient
from aura.core.models import Intent
from aura.nlp.llm_intent import LLMIntentClassifier

logger = logging.getLogger(__name__)


class LLMPlanner:
    """Break a multi-step request into AURA's own intents, in order.

    Used only when the regex parser found nothing and the single-intent
    classifier passed: "set up my morning — open Spotify, then my BTP
    project, and start a 25 minute focus session". The model may only use
    intents from the catalog; every step is validated exactly like a
    single classification, and the assistant reads the plan back before
    running any of it.
    """

    _SYSTEM = (
        "You break one user request for a Windows desktop assistant into an ordered list of steps. "
        "Each step must be exactly one intent from the catalog with its slots filled; "
        "use as few steps as the request needs (usually 2 to 5). "
        "If the request is not a sequence of computer actions, return an empty list. "
        "Return only the JSON object.\n\n" + LLMIntentClassifier._SYSTEM.split("Catalog:\n", 1)[1]
    )

    _STEP_SCHEMA = {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": sorted(LLMIntentClassifier._ALLOWED)},
            "application": {"type": ["string", "null"]},
            "query": {"type": ["string", "null"]},
            "key": {"type": ["string", "null"]},
            "value": {"type": ["string", "null"]},
            "destination": {"type": ["string", "null"]},
        },
        "required": ["intent", "application", "query", "key", "value", "destination"],
    }
    _SCHEMA = {
        "type": "object",
        "properties": {"steps": {"type": "array", "items": _STEP_SCHEMA, "maxItems": 8}, "confidence": {"type": "number"}},
        "required": ["steps", "confidence"],
    }

    _EXAMPLE_IN = "get me set up for work: spotify, my BTP project and a 25 minute focus session"
    _EXAMPLE_OUT = {
        "steps": [
            {"intent": "OPEN_APPLICATION", "application": "spotify", "query": None, "key": None, "value": None, "destination": None},
            {"intent": "OPEN_PROJECT", "application": None, "query": "BTP", "key": None, "value": None, "destination": None},
            {"intent": "START_FOCUS", "application": None, "query": "25", "key": None, "value": None, "destination": None},
        ],
        "confidence": 0.9,
    }

    def __init__(self, client: OllamaClient | None = None, *, min_confidence: float = 0.6) -> None:
        self._client = client or OllamaClient()
        self._min_confidence = min_confidence

    def plan(self, text: str) -> list[Intent]:
        """Validated steps for *text*, or an empty list when it isn't a plannable request."""
        messages = [
            {"role": "system", "content": self._SYSTEM},
            {"role": "user", "content": self._EXAMPLE_IN},
            {"role": "assistant", "content": json.dumps(self._EXAMPLE_OUT)},
            {"role": "user", "content": text},
        ]
        raw = self._client.chat(messages, schema=self._SCHEMA, temperature=0, timeout=30)
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("Planner reply was not JSON: %r", raw[:200])
            return []
        try:
            confidence = float(data.get("confidence", 0))
        except (TypeError, ValueError):
            confidence = 0.0
        if confidence < self._min_confidence:
            return []
        steps: list[Intent] = []
        for item in data.get("steps") or []:
            if not isinstance(item, dict):
                continue
            intent = LLMIntentClassifier.intent_from_reply({**item, "confidence": confidence})
            if intent is not None:
                steps.append(intent)
        logger.info("Planner for %r: %s", text, [s.name for s in steps])
        return steps
