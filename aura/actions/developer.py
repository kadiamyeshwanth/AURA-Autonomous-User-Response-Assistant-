from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

from aura.actions.results import ExecutionResult

logger = logging.getLogger(__name__)


class DeveloperAction:
    """Commands useful for software development workflows."""

    def open_vscode(self, path: str | None = None) -> ExecutionResult:
        """Open VS Code, optionally at a specific project path."""
        code_exe = shutil.which("code") or shutil.which("code.cmd")
        if not code_exe:
            # Try common install paths
            for candidate in [
                Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Microsoft VS Code/Code.exe",
                Path("C:/Program Files/Microsoft VS Code/Code.exe"),
            ]:
                if candidate.exists():
                    code_exe = str(candidate)
                    break
        if not code_exe:
            return ExecutionResult(False, "I couldn't find VS Code on your computer.")
        args = [code_exe]
        if path:
            p = Path(path).expanduser()
            if p.exists():
                args.append(str(p))
            else:
                args.append(path)
        try:
            subprocess.Popen(args, shell=False)
            target = f" at {path}" if path else ""
            return ExecutionResult(True, f"Opening VS Code{target}.")
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't open VS Code: {exc}")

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
        """Run an arbitrary git sub-command (non-destructive only)."""
        SAFE_GIT = {"status", "log", "branch", "diff", "stash", "fetch", "pull"}
        parts = command.strip().split()
        if not parts:
            return ExecutionResult(False, "No git command provided.")
        if parts[0] not in SAFE_GIT:
            return ExecutionResult(False, f"I won't run 'git {parts[0]}' automatically — please run it in the terminal.")
        cwd = Path(project_path).expanduser() if project_path else Path.cwd()
        try:
            result = subprocess.run(
                ["git"] + parts,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=15,
            )
            output = (result.stdout or result.stderr).strip()[:500]
            return ExecutionResult(result.returncode == 0, output or "Done.")
        except Exception as exc:
            return ExecutionResult(False, str(exc))

    def open_terminal(self, path: str | None = None) -> ExecutionResult:
        """Open Windows Terminal or PowerShell at an optional path."""
        cwd = str(Path(path).expanduser()) if path else str(Path.home())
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
        """Open a terminal and run pytest / unittest discover."""
        self.open_terminal(project_path)
        return ExecutionResult(True, "Opened a terminal. You can run your tests there.")
