from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from aura.config.paths import aura_home
from aura.core.models import Intent

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Workflow:
    name: str
    triggers: tuple[str, ...]
    steps: tuple[Intent, ...]


class WorkflowRegistry:
    """Loads validated user workflows from ``<aura_home>/skills/*.yaml``.

    Each step is converted into a normal Intent, so the usual security policy
    still approves or asks for confirmation before it can execute.
    """

    _ALLOWED_FIELDS = frozenset({"intent", "application", "query", "key", "value", "destination"})

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or aura_home() / "skills"
        self._workflows: list[Workflow] = []
        self.reload()

    def reload(self) -> None:
        self._workflows = []
        try:
            import yaml
        except ImportError:
            logger.warning("PyYAML is unavailable; custom workflows are disabled.")
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        builtins = Path(__file__).resolve().parents[2] / "skills"
        for source in (builtins, self.directory):
            self._load_directory(source, yaml)

    def _load_directory(self, source: Path, yaml) -> None:
        for path in source.glob("*.yaml"):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                workflow = self._parse(data, path)
                if workflow:
                    self._workflows.append(workflow)
            except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
                logger.warning("Skipping invalid workflow %s: %s", path, exc)

    def match(self, text: str) -> Workflow | None:
        normalized = " ".join(text.lower().split())
        return next((workflow for workflow in self._workflows if normalized in workflow.triggers), None)

    def names(self) -> list[str]:
        return [workflow.name for workflow in self._workflows]

    def _parse(self, data: object, path: Path) -> Workflow | None:
        if not isinstance(data, dict):
            raise ValueError("workflow root must be a mapping")
        name = data.get("name")
        triggers = data.get("triggers")
        steps = data.get("steps")
        if not isinstance(name, str) or not isinstance(triggers, list) or not isinstance(steps, list):
            raise ValueError("name, triggers, and steps are required")
        cleaned_triggers = tuple(trigger.lower().strip() for trigger in triggers if isinstance(trigger, str) and trigger.strip())
        parsed_steps: list[Intent] = []
        for step in steps:
            if not isinstance(step, dict) or not set(step).issubset(self._ALLOWED_FIELDS):
                raise ValueError("each step contains only supported intent fields")
            intent_name = step.get("intent")
            if not isinstance(intent_name, str) or not intent_name:
                raise ValueError("each step needs an intent")
            parsed_steps.append(Intent(
                intent_name.upper(),
                application=step.get("application"),
                query=step.get("query"),
                key=step.get("key"),
                value=step.get("value"),
                destination=step.get("destination"),
            ))
        if not cleaned_triggers or not parsed_steps:
            raise ValueError("workflow needs at least one trigger and one step")
        return Workflow(name=name, triggers=cleaned_triggers, steps=tuple(parsed_steps))
