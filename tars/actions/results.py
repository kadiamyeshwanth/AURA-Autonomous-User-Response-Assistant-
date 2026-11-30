from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ExecutionResult:
    success: bool
    response: str
    path: str | None = None  # the file/folder an action touched, for follow-ups like "delete it"
