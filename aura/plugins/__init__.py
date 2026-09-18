"""User plugins: Python files in ``~/.aura/plugins`` that add voice commands.

A plugin file defines a ``PLUGIN`` (or a ``PLUGINS`` list)::

    from aura.plugins import Plugin

    def handle(match, ctx):
        return f"Hello, {match.group(1)}!"

    PLUGIN = Plugin(
        name="greeter",
        patterns=[r"^say hello to (.+)$"],
        handle=handle,
        description="Greets someone by name",
        risk="safe",          # or "confirm" to ask the user first
    )

``handle`` receives the regex match and a ``PluginContext`` (long-term
memory, settings, dry-run flag) and returns the sentence AURA should say,
or an ``ExecutionResult``. Plugins are the user's own code and run with
the user's rights; ``risk="confirm"`` routes them through the same
confirmation prompt as built-in actions.
"""
from __future__ import annotations

import importlib.util
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aura.actions.results import ExecutionResult
from aura.config.paths import aura_home

logger = logging.getLogger(__name__)


@dataclass
class PluginContext:
    """What a plugin may touch: memory, settings, and whether this is a dry run."""

    recall: Callable[[str], str | None]
    remember: Callable[[str, str], None]
    setting: Callable[[str], Any]
    dry_run: bool = False


@dataclass
class Plugin:
    name: str
    patterns: list[str]
    handle: Callable[[re.Match[str], PluginContext], str | ExecutionResult]
    description: str = ""
    risk: str = "safe"  # "safe" | "confirm"
    compiled: list[re.Pattern[str]] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        if self.risk not in {"safe", "confirm"}:
            raise ValueError(f"plugin {self.name!r}: risk must be 'safe' or 'confirm'")
        if not self.patterns:
            raise ValueError(f"plugin {self.name!r}: at least one pattern is required")
        self.compiled = [re.compile(p, re.IGNORECASE) for p in self.patterns]

    def match(self, text: str) -> re.Match[str] | None:
        for pattern in self.compiled:
            found = pattern.search(text)
            if found:
                return found
        return None


@dataclass(frozen=True)
class PluginMatch:
    plugin: Plugin
    match: re.Match[str]


class PluginRegistry:
    """Loads ``*.py`` from the plugins directory and matches utterances against them."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or aura_home() / "plugins"
        self._plugins: list[Plugin] = []
        self.errors: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        self._plugins = []
        self.errors = {}
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.warning("Plugin directory unavailable: %s", exc)
            return
        for path in sorted(self.directory.glob("*.py")):
            if path.name.startswith("_"):
                continue
            try:
                self._plugins.extend(self._load(path))
            except Exception as exc:
                self.errors[path.name] = str(exc)
                logger.warning("Skipping plugin %s: %s", path.name, exc)

    @staticmethod
    def _load(path: Path) -> list[Plugin]:
        spec = importlib.util.spec_from_file_location(f"aura_plugin_{path.stem}", path)
        if spec is None or spec.loader is None:
            raise ImportError("cannot load module")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        found: list[Plugin] = []
        single = getattr(module, "PLUGIN", None)
        if isinstance(single, Plugin):
            found.append(single)
        for item in getattr(module, "PLUGINS", []) or []:
            if isinstance(item, Plugin):
                found.append(item)
        if not found:
            raise ValueError("defines no PLUGIN or PLUGINS")
        return found

    def names(self) -> list[str]:
        return [plugin.name for plugin in self._plugins]

    def match(self, text: str) -> PluginMatch | None:
        cleaned = " ".join(text.split()).strip(" .?!")
        for plugin in self._plugins:
            found = plugin.match(cleaned)
            if found:
                return PluginMatch(plugin, found)
        return None

    def run(self, name: str, text: str, ctx: PluginContext) -> ExecutionResult:
        plugin = next((p for p in self._plugins if p.name == name), None)
        if plugin is None:
            return ExecutionResult(False, f"The plugin '{name}' is no longer loaded.")
        found = plugin.match(" ".join(text.split()).strip(" .?!"))
        if found is None:
            return ExecutionResult(False, f"The plugin '{name}' didn't match that anymore.")
        try:
            outcome = plugin.handle(found, ctx)
        except Exception as exc:  # a broken plugin must not crash AURA
            logger.exception("Plugin %s failed", name)
            return ExecutionResult(False, f"The plugin '{name}' failed: {exc}")
        if isinstance(outcome, ExecutionResult):
            return outcome
        return ExecutionResult(True, str(outcome) if outcome is not None else f"{name} done.")
