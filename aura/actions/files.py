from __future__ import annotations

import logging
import os
import re
import shutil
from pathlib import Path

from aura.actions.results import ExecutionResult

logger = logging.getLogger(__name__)


class FileAction:
    """File and folder operations: create, find, rename, move, delete.

    Delete goes to the Recycle Bin and, like rename and move, only runs after
    the security layer has obtained the user's confirmation.
    """

    # A single search hit is opened automatically only if it is a document or
    # media file. Anything else (exe, bat, ps1, lnk, ...) is reported, never run.
    _OPENABLE_SUFFIXES = frozenset({
        ".pdf", ".txt", ".md", ".rtf", ".csv", ".json", ".xml", ".yaml", ".yml",
        ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods",
        ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg",
        ".mp3", ".wav", ".flac", ".m4a", ".mp4", ".mkv", ".mov", ".avi",
    })

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    # ------------------------------------------------------------------ #
    # Folder operations                                                    #
    # ------------------------------------------------------------------ #

    def open_folder(self, path_str: str) -> ExecutionResult:
        """Open any folder path in Explorer."""
        path = Path(path_str).expanduser()
        if not path.exists():
            return ExecutionResult(False, f"I couldn't find the folder: {path}")
        if self._dry_run:
            return ExecutionResult(True, f"I would open: {path}")
        try:
            os.startfile(path)  # type: ignore[attr-defined]
            return ExecutionResult(True, f"Opening {path}.")
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't open that folder: {exc}")

    def create_folder(self, name: str, parent: str | None = None) -> ExecutionResult:
        """Create a new folder, optionally inside *parent*."""
        base = Path(parent).expanduser() if parent else Path.home()
        target = base / name
        if self._dry_run:
            return ExecutionResult(True, f"I would create: {target}")
        try:
            target.mkdir(parents=True, exist_ok=True)
            return ExecutionResult(True, f"Created folder '{name}' at {target.parent}.")
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't create the folder: {exc}")

    # ------------------------------------------------------------------ #
    # File operations                                                      #
    # ------------------------------------------------------------------ #

    def create_file(self, name: str, parent: str | None = None) -> ExecutionResult:
        """Create an empty file."""
        base = Path(parent).expanduser() if parent else Path.home() / "Documents"
        target = base / name
        if self._dry_run:
            return ExecutionResult(True, f"I would create: {target}")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch(exist_ok=True)
            return ExecutionResult(True, f"Created file '{name}' in {target.parent}.")
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't create the file: {exc}")

    def find_file(self, query: str, search_root: str | None = None) -> ExecutionResult:
        """Search for a file matching *query* under *search_root* (defaults to home)."""
        root = Path(search_root).expanduser() if search_root else Path.home()
        q = query.lower().replace(" ", "")
        matches: list[Path] = []
        scanned = 0
        try:
            for p in root.rglob("*"):
                scanned += 1
                if scanned > 10_000:
                    break
                if p.is_file() and q in p.stem.lower().replace(" ", ""):
                    matches.append(p)
                    if len(matches) >= 5:
                        break
        except (PermissionError, OSError):
            pass

        if not matches:
            return ExecutionResult(False, f"I couldn't find any file matching '{query}'.")
        if len(matches) == 1:
            path = matches[0]
            if path.suffix.lower() not in self._OPENABLE_SUFFIXES:
                return ExecutionResult(True, f"Found {path}. I don't open that kind of file automatically.")
            if self._dry_run:
                return ExecutionResult(True, f"Found {path}. I would open it.")
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except OSError as exc:
                return ExecutionResult(True, f"Found {path}, but Windows could not open it: {exc}")
            return ExecutionResult(True, f"Found and opened: {path}")
        names = ", ".join(str(m) for m in matches[:3])
        suffix = " Search was limited to the first 10,000 items." if scanned > 10_000 else ""
        return ExecutionResult(True, f"Found {len(matches)} matches: {names}.{suffix}")

    def rename_file(self, old_path: str, new_name: str) -> ExecutionResult:
        src = Path(old_path).expanduser()
        if not src.exists():
            return ExecutionResult(False, f"I couldn't find: {src}")
        dest = src.parent / new_name
        if self._dry_run:
            return ExecutionResult(True, f"I would rename '{src.name}' to '{new_name}'.")
        try:
            src.rename(dest)
            return ExecutionResult(True, f"Renamed '{src.name}' to '{new_name}'.")
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't rename the file: {exc}")

    def move_file(self, src_str: str, dest_str: str) -> ExecutionResult:
        src = Path(src_str).expanduser()
        dest = Path(dest_str).expanduser()
        if not src.exists():
            return ExecutionResult(False, f"I couldn't find: {src}")
        if self._dry_run:
            return ExecutionResult(True, f"I would move '{src.name}' to '{dest}'.")
        try:
            shutil.move(str(src), str(dest))
            return ExecutionResult(True, f"Moved '{src.name}' to '{dest}'.")
        except (OSError, shutil.Error) as exc:
            return ExecutionResult(False, f"I couldn't move the file: {exc}")

    def delete_file(self, path_str: str) -> ExecutionResult:
        """Move a file or folder to the Recycle Bin after confirmation."""
        path = Path(path_str).expanduser()
        if not path.exists():
            return ExecutionResult(False, f"I couldn't find: {path}")
        if self._dry_run:
            return ExecutionResult(True, f"I would delete: {path}")
        try:
            from send2trash import send2trash
            send2trash(str(path))
            return ExecutionResult(True, f"Moved '{path.name}' to the Recycle Bin.")
        except ImportError:
            return ExecutionResult(False, "Safe deletion is unavailable because send2trash is not installed.")
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't move that item to the Recycle Bin: {exc}")
