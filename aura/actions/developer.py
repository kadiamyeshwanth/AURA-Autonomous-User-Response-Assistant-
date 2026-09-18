from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path

from aura.actions.results import ExecutionResult

logger = logging.getLogger(__name__)


class DeveloperAction:
    """Commands useful for software development workflows."""

    # Git sub-commands AURA may run by voice, with the only flags each accepts.
    # Everything is validated token by token: an unknown flag, or a positional
    # argument where none is allowed, rejects the whole command. This is what
    # keeps "git branch -D main" and "git fetch --upload-pack=cmd" out.
    _GIT_ALLOWED: dict[str, dict[str, object]] = {
        "status": {"flags": {"-s", "--short", "-b", "--branch", "--porcelain"}, "positional": False},
        "log": {"flags": {"--oneline", "--graph", "--stat", "--all", "--decorate", "-p", "--patch"}, "positional": True},
        "diff": {"flags": {"--stat", "--cached", "--staged", "--name-only", "--name-status", "-p"}, "positional": True},
        "show": {"flags": {"--stat", "--name-only", "--oneline"}, "positional": True},
        "branch": {"flags": {"-a", "--all", "-v", "-vv", "--list", "--show-current", "-r", "--remotes"}, "positional": False},
        "stash": {"flags": set(), "positional": True, "first": {"list", "show"}},
        "remote": {"flags": {"-v", "--verbose"}, "positional": False},
        "fetch": {"flags": {"--all", "-p", "--prune", "--dry-run"}, "positional": True},
        "pull": {"flags": {"--ff-only", "--rebase"}, "positional": True},
    }
    _GIT_COUNT_FLAG = re.compile(r"^-(n)?\d{1,3}$")          # -5, -n10
    _GIT_POSITIONAL = re.compile(r"^[A-Za-z0-9._/@{}~^\-]{1,128}$")  # refs, paths, remotes

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    def git_status(self, project_path: str | None = None) -> ExecutionResult:
        """Run git status in the given path (or CWD)."""
        cwd = Path(project_path).expanduser() if project_path else Path.cwd()
        if not shutil.which("git"):
            return ExecutionResult(False, "Git is not installed or not on your PATH.")
        try:
            result = subprocess.run(
                ["git", "status", "--short"],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=10,
            )
            output = result.stdout.strip() or "Working tree is clean."
            return ExecutionResult(True, f"Git status: {output}")
        except (subprocess.TimeoutExpired, OSError) as exc:
            return ExecutionResult(False, f"Git status failed: {exc}")

    def git_command(self, command: str, project_path: str | None = None) -> ExecutionResult:
        """Run a validated, read-only-or-fast-forward git command."""
        parts = command.strip().split()
        if not parts:
            return ExecutionResult(False, "No git command provided.")
        problem = self.validate_git(parts)
        if problem:
            return ExecutionResult(False, problem)
        if not shutil.which("git"):
            return ExecutionResult(False, "Git is not installed or not on your PATH.")
        cwd = Path(project_path).expanduser() if project_path else Path.cwd()
        if self._dry_run:
            return ExecutionResult(True, f"I would run: git {' '.join(parts)} (in {cwd}).")
        try:
            result = subprocess.run(
                ["git", *parts],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=15,
            )
            output = (result.stdout or result.stderr).strip()[:500]
            return ExecutionResult(result.returncode == 0, output or "Done.")
        except (subprocess.TimeoutExpired, OSError) as exc:
            return ExecutionResult(False, str(exc))

    @classmethod
    def validate_git(cls, parts: list[str]) -> str | None:
        """Return a refusal message, or None when *parts* is safe to run."""
        sub, args = parts[0], parts[1:]
        rule = cls._GIT_ALLOWED.get(sub)
        if rule is None:
            return f"I won't run 'git {sub}' automatically — please run it in the terminal."
        flags: set[str] = rule["flags"]  # type: ignore[assignment]
        positional_ok: bool = rule["positional"]  # type: ignore[assignment]
        first_allowed: set[str] | None = rule.get("first")  # type: ignore[assignment]

        if first_allowed is not None:
            if not args or args[0] not in first_allowed:
                return f"I only run 'git {sub}' with {' or '.join(sorted(first_allowed))}."
            args = args[1:]

        for arg in args:
            if arg.startswith("-"):
                if arg in flags or (sub == "log" and cls._GIT_COUNT_FLAG.match(arg)):
                    continue
                return f"I won't run 'git {sub}' with the option '{arg}'."
            if not positional_ok:
                return f"I won't run 'git {sub} {arg}' — that would change your repository."
            if not cls._GIT_POSITIONAL.match(arg):
                return f"'{arg}' doesn't look like a branch, path or remote name I can pass safely."
        return None

    def open_terminal(self, path: str | None = None) -> ExecutionResult:
        """Open Windows Terminal or PowerShell at an optional path."""
        cwd = str(Path(path).expanduser()) if path else str(Path.home())
        if self._dry_run:
            return ExecutionResult(True, f"I would open a terminal at {cwd}.")
        wt = shutil.which("wt")
        if wt:
            try:
                subprocess.Popen([wt, "--startingDirectory", cwd], shell=False)
                return ExecutionResult(True, "Opening Windows Terminal.")
            except OSError:
                pass
        # Fallback to PowerShell
        try:
            subprocess.Popen(
                ["powershell.exe", "-NoExit", "-Command", f"Set-Location '{cwd}'"],
                shell=False,
            )
            return ExecutionResult(True, "Opening PowerShell.")
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't open a terminal: {exc}")

    def run_tests(self, project_path: str | None = None) -> ExecutionResult:
        """Open a terminal for the user to run tests in.

        Actually executing a project's test suite by voice is deferred until
        AURA knows which project is meant (see the developer-mode roadmap).
        """
        result = self.open_terminal(project_path)
        if not result.success:
            return result
        if self._dry_run:
            return ExecutionResult(True, "I would open a terminal for you to run your tests in.")
        return ExecutionResult(True, "Opened a terminal. You can run your tests there.")
