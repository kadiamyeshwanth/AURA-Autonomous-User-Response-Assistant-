from __future__ import annotations

from collections.abc import Callable

from tars.core.models import AssistantState


class StateManager:
    """Single source of truth for the UI- and TARS-facing assistant state.
    
    Accepts both ``AssistantState`` enum values and plain strings for
    convenience (strings are coerced to the matching enum member).
    """

    def __init__(self) -> None:
        self._state = AssistantState.IDLE
        self._listeners: list[Callable[[AssistantState], None]] = []

    @property
    def current(self) -> AssistantState:
        return self._state

    def subscribe(self, listener: Callable[[AssistantState], None]) -> None:
        self._listeners.append(listener)

    def set(self, state: AssistantState | str) -> None:
        """Set the current state.

        Args:
            state: An ``AssistantState`` enum member *or* a plain string
                   (e.g. ``"idle"``, ``"listening"``).  Strings are coerced
                   so callers can use either form without crashing.
        """
        if isinstance(state, str):
            try:
                state = AssistantState(state.lower())
            except ValueError:
                # Unknown string value — default to IDLE to prevent crashes
                state = AssistantState.IDLE

        self._state = state
        for listener in tuple(self._listeners):
            try:
                listener(state)
            except Exception:
                # UI listeners are observers; they must not break commands.
                continue
