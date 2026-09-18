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
    # A branch name AURA will create or switch to: no leading dash, no "..", no spaces.
    _BRANCH = re.compile(r"^(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._/-]{0,79}$")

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

    # ------------------------------------------------------------------ #
    # Write operations (only reached after the user confirmed)             #
    # ------------------------------------------------------------------ #

    @classmethod
    def valid_branch(cls, name: str | None) -> bool:
        return bool(name) and bool(cls._BRANCH.match(name))

    @staticmethod
    def is_repository(path: Path | None) -> bool:
        return bool(path) and (Path(path) / ".git").exists()

    def _git(self, args: list[str], cwd: Path, timeout: float = 30) -> tuple[int, str]:
        result = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
        return result.returncode, (result.stdout or result.stderr).strip()

    def current_branch(self, cwd: Path) -> str | None:
        try:
            code, out = self._git(["branch", "--show-current"], cwd, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return out or None if code == 0 else None

    def create_branch(self, name: str, cwd: Path) -> ExecutionResult:
        if not self.valid_branch(name):
            return ExecutionResult(False, f"'{name}' isn't a valid branch name.")
        if self._dry_run:
            return ExecutionResult(True, f"I would create and switch to the branch '{name}' in {cwd.name}.")
        try:
            code, out = self._git(["switch", "-c", name], cwd)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ExecutionResult(False, f"Creating the branch failed: {exc}")
        if code != 0:
            return ExecutionResult(False, f"Git wouldn't create the branch: {out[:200]}")
        return ExecutionResult(True, f"Created and switched to '{name}' in {cwd.name}.")

    def checkout(self, name: str, cwd: Path) -> ExecutionResult:
        if not self.valid_branch(name):
            return ExecutionResult(False, f"'{name}' isn't a valid branch name.")
        if self._dry_run:
            return ExecutionResult(True, f"I would switch to the branch '{name}' in {cwd.name}.")
        try:
            code, out = self._git(["switch", name], cwd)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ExecutionResult(False, f"Switching branches failed: {exc}")
        if code != 0:
            return ExecutionResult(False, f"Git wouldn't switch: {out[:200]}")
        return ExecutionResult(True, f"Switched to '{name}'.")

    def commit_all(self, message: str, cwd: Path) -> ExecutionResult:
        message = (message or "").strip()
        if not message:
            return ExecutionResult(False, "Say: commit with message [your message].")
        if self._dry_run:
            return ExecutionResult(True, f"I would stage everything in {cwd.name} and commit with the message '{message}'.")
        try:
            code, out = self._git(["add", "-A"], cwd)
            if code != 0:
                return ExecutionResult(False, f"Staging failed: {out[:200]}")
            code, out = self._git(["commit", "-m", message], cwd)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ExecutionResult(False, f"Commit failed: {exc}")
        if code != 0:
            if "nothing to commit" in out:
                return ExecutionResult(False, "There's nothing to commit.")
            return ExecutionResult(False, f"Git wouldn't commit: {out[:200]}")
        return ExecutionResult(True, f"Committed '{message}' in {cwd.name}.")

    def push(self, cwd: Path) -> ExecutionResult:
        branch = self.current_branch(cwd)
        if not branch:
            return ExecutionResult(False, "I couldn't tell which branch you're on.")
        if self._dry_run:
            return ExecutionResult(True, f"I would push '{branch}' from {cwd.name} to its remote.")
        try:
            code, out = self._git(["push", "-u", "origin", branch], cwd, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ExecutionResult(False, f"Push failed: {exc}")
        if code != 0:
            return ExecutionResult(False, f"Git wouldn't push: {out[:200]}")
        return ExecutionResult(True, f"Pushed '{branch}'.")

    def pull(self, cwd: Path) -> ExecutionResult:
        if self._dry_run:
            return ExecutionResult(True, f"I would pull the latest changes into {cwd.name}.")
        try:
            code, out = self._git(["pull", "--ff-only"], cwd, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ExecutionResult(False, f"Pull failed: {exc}")
        if code != 0:
            return ExecutionResult(False, f"Git wouldn't pull (a fast-forward wasn't possible): {out[:200]}")
        return ExecutionResult(True, "Already up to date." if "Already up to date" in out else "Pulled the latest changes.")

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
