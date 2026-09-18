from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

from aura.actions.results import ExecutionResult

logger = logging.getLogger(__name__)


class ProjectAction:
    """Find a project by name and open it in the editor.

    Resolution order: a path the user remembered ("remember that my BTP
    project is D:/x"), then a folder named like the project under the
    project roots — the remembered "projects folder" plus the usual places
    (~/Projects, ~/source, ~/dev, D:/Projects, ...). A hit found by search is
    remembered by the assistant so the next time is instant.
    """

    _ROOT_NAMES = ("Projects", "projects", "Project", "project", "source", "src", "repos", "dev", "code", "work",
                   "Documents/Projects", "Documents/GitHub", "Desktop")

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    # ------------------------------------------------------------------ #
    # Finding                                                              #
    # ------------------------------------------------------------------ #

    def default_roots(self) -> list[Path]:
        roots: list[Path] = []
        home = Path.home()
        for name in self._ROOT_NAMES:
            roots.append(home / name)
        for drive in "DEFG":
            for name in ("Projects", "projects", "project", "dev", "code", "repos"):
                roots.append(Path(f"{drive}:/{name}"))
        return [root for root in roots if root.is_dir()]

    @staticmethod
    def _key(text: str) -> str:
        return "".join(c for c in text.lower() if c.isalnum())

    def find(self, name: str, roots: list[Path]) -> Path | None:
        """Best folder named like *name* directly under any root (exact > prefix > contains)."""
        wanted = self._key(name)
        if len(wanted) < 2:
            return None
        best: tuple[int, int, Path] | None = None
        for root in roots:
            try:
                children = [c for c in root.iterdir() if c.is_dir() and not c.name.startswith(".")]
            except OSError:
                continue
            for child in children:
                key = self._key(child.name)
                if key == wanted:
                    score = 3
                elif key.startswith(wanted):
                    score = 2
                elif len(wanted) >= 3 and wanted in key:
                    score = 1
                else:
                    continue
                candidate = (score, -len(key), child)
                if best is None or candidate[:2] > best[:2]:
                    best = candidate
        return best[2] if best else None

    # ------------------------------------------------------------------ #
    # Opening                                                              #
    # ------------------------------------------------------------------ #

    @staticmethod
    def editor_command() -> list[str] | None:
        code = shutil.which("code") or shutil.which("code.cmd")
        if code:
            return [code]
        for candidate in (
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Microsoft VS Code/Code.exe",
            Path("C:/Program Files/Microsoft VS Code/Code.exe"),
        ):
            if candidate.exists():
                return [str(candidate)]
        return None

    def open(self, path: Path, display: str) -> ExecutionResult:
        """Open *path* in VS Code, or in Explorer if no editor is installed."""
        editor = self.editor_command()
        if self._dry_run:
            where = "VS Code" if editor else "File Explorer"
            return ExecutionResult(True, f"I would open {display} ({path}) in {where}.", path=str(path))
        try:
            if editor:
                subprocess.Popen([*editor, str(path)], shell=False)
                return ExecutionResult(True, f"Opening {display} in VS Code.", path=str(path))
            os.startfile(path)  # type: ignore[attr-defined]
            return ExecutionResult(True, f"VS Code isn't installed, so I opened {display} in File Explorer.", path=str(path))
        except OSError as exc:
            return ExecutionResult(False, f"I found {display} at {path}, but couldn't open it: {exc}")
