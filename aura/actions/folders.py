from __future__ import annotations

import os
from pathlib import Path

from aura.actions.results import ExecutionResult


class FolderAction:
    _FOLDERS = {
        "downloads": "Downloads",
        "documents": "Documents",
        "desktop": "Desktop",
        "pictures": "Pictures",
        "music": "Music",
        "videos": "Videos",
    }

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    def open(self, folder: str) -> ExecutionResult:
        folder_name = self._FOLDERS.get(folder)
        if not folder_name:
            return ExecutionResult(False, f"I don't know the '{folder}' folder.")
        path = Path.home() / folder_name
        if self._dry_run:
            return ExecutionResult(True, f"I would open your {folder_name} folder.")
        if not path.exists():
            return ExecutionResult(False, f"I couldn't find your {folder_name} folder.")
        try:
            os.startfile(path)  # type: ignore[attr-defined]
            return ExecutionResult(True, f"Opening your {folder_name} folder.")
        except OSError:
            return ExecutionResult(False, f"I couldn't open your {folder_name} folder.")
