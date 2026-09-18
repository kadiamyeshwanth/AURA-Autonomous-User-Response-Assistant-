from __future__ import annotations

import logging
from dataclasses import dataclass

from aura.core.models import ActionResult, AssistantState, Intent

logger = logging.getLogger(__name__)


class CommandPlanner:
    """Splits compound commands into individual Intents and executes them.

    Example:
        "Open Chrome and VS Code" → [OPEN_BROWSER, OPEN_APPLICATION(vscode)]
        Each sub-intent is executed in sequence; responses are combined.
    """

    def __init__(self, executor) -> None:
        """
        Args:
            executor: An object with a ``_execute_intent(intent) -> ActionResult`` method.
        """
        self._executor = executor
        self.remaining: list[Intent] = []  # steps not run because one needed confirmation

    def plan_and_execute(self, intents: list[Intent]) -> ActionResult:
        """Execute a list of intents sequentially; aggregate results."""
        if not intents:
            return ActionResult(False, "I didn't understand that command.", AssistantState.ERROR)

        self.remaining = []
        if len(intents) == 1:
            return self._executor._execute_intent(intents[0])

        results: list[ActionResult] = []
        for index, intent in enumerate(intents):
            logger.info("Planner executing: %s", intent)
            result = self._executor._execute_intent(intent)
            results.append(result)
            # Stop the chain at a confirmation; the assistant resumes the rest once answered.
            # What already happened is reported alongside the question.
            if result.requires_confirmation:
                self.remaining = list(intents[index + 1:])
                done = " ".join(r.response for r in results[:-1])
                return ActionResult(result.success, f"{done} {result.response}".strip(), result.state,
                                    True, result.confirmation_intent)

        successes = [r for r in results if r.success]
        failures = [r for r in results if not r.success]

        if not failures:
            combined = " ".join(r.response for r in results)
            return ActionResult(True, combined, AssistantState.SUCCESS)
        if not successes:
            combined = " ".join(r.response for r in results)
            return ActionResult(False, combined, AssistantState.ERROR)

        # Mixed
        msgs = " ".join(r.response for r in results)
        return ActionResult(True, msgs, AssistantState.SUCCESS)
