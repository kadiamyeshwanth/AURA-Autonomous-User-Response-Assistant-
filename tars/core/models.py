from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class AssistantState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    EXECUTING = "executing"
    SPEAKING = "speaking"
    SUCCESS = "success"
    ERROR = "error"


class RiskLevel(str, Enum):
    SAFE = "safe"
    CONFIRMATION_REQUIRED = "confirmation_required"
    HIGH_RISK = "high_risk"


@dataclass(frozen=True)
class Intent:
    name: str
    application: str | None = None
    query: str | None = None
    key: str | None = None    # used by memory intents
    value: str | None = None  # used by memory intents
    destination: str | None = None  # used by move/rename intents


@dataclass(frozen=True)
class ActionResult:
    success: bool
    response: str
    state: AssistantState
    requires_confirmation: bool = False
    confirmation_intent: Intent | None = None
