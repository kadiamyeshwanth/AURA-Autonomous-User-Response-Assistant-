from __future__ import annotations

import logging
import os
import shutil
from datetime import datetime, timedelta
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

    # "search for pdf files" → match by extension rather than by name.
    _EXTENSION_WORDS = {
        "pdf": ".pdf", "pdfs": ".pdf", "word": ".docx", "docx": ".docx", "doc": ".doc",
        "excel": ".xlsx", "xlsx": ".xlsx", "spreadsheet": ".xlsx", "spreadsheets": ".xlsx",
        "powerpoint": ".pptx", "pptx": ".pptx", "presentation": ".pptx", "presentations": ".pptx",
        "txt": ".txt", "text": ".txt", "csv": ".csv", "png": ".png", "jpg": ".jpg", "jpeg": ".jpeg",
        "photo": ".jpg", "photos": ".jpg", "image": ".png", "images": ".png", "mp3": ".mp3",
        "mp4": ".mp4", "video": ".mp4", "videos": ".mp4", "zip": ".zip", "markdown": ".md", "md": ".md",
    }

    _KNOWN_FOLDERS = {
        "downloads": "Downloads", "documents": "Documents", "desktop": "Desktop",
        "pictures": "Pictures", "music": "Music", "videos": "Videos", "home": "",
    }

    # Where "recent files" and unqualified searches look.
    _USER_FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    # ------------------------------------------------------------------ #
    # Location resolution                                                  #
    # ------------------------------------------------------------------ #

    def resolve_location(self, location: str | None, remembered: str | None = None) -> Path | None:
        """Turn "Projects", "Desktop" or "D:/x" into a real directory, or None.

        *remembered* is a path the memory system found for that word, if any.
        """
        if not location:
            return None
        name = location.strip().strip("\"'")
        if name.lower() in self._KNOWN_FOLDERS:
            return Path.home() / self._KNOWN_FOLDERS[name.lower()]
        for candidate in (remembered, name):
            if not candidate:
                continue
            path = Path(candidate).expanduser()
            if path.is_absolute() and path.is_dir():
                return path
        for base in (Path.home(), *(Path.home() / f for f in self._USER_FOLDERS)):
            candidate = base / name
            if candidate.is_dir():
                return candidate
        return None

    # ------------------------------------------------------------------ #
    # Folder operations                                                    #
    # ------------------------------------------------------------------ #

    def open_folder(self, path_str: str) -> ExecutionResult:
        """Open any folder path in Explorer."""
        path = Path(path_str).expanduser()
        if not path.exists():
            return ExecutionResult(False, f"I couldn't find the folder: {path}")
        if self._dry_run:
            return ExecutionResult(True, f"I would open: {path}", path=str(path))
        try:
            os.startfile(path)  # type: ignore[attr-defined]
            return ExecutionResult(True, f"Opening {path}.", path=str(path))
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't open that folder: {exc}")

    def create_folder(self, name: str, parent: Path | None = None) -> ExecutionResult:
        """Create a new folder, optionally inside *parent* (defaults to the home directory)."""
        base = parent or Path.home()
        target = base / name
        if self._dry_run:
            return ExecutionResult(True, f"I would create the folder {target}.", path=str(target))
        try:
            target.mkdir(parents=True, exist_ok=True)
            return ExecutionResult(True, f"Created folder '{name}' in {target.parent}.", path=str(target))
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't create the folder: {exc}")

    # ------------------------------------------------------------------ #
    # File operations                                                      #
    # ------------------------------------------------------------------ #

    def create_file(self, name: str, parent: Path | None = None) -> ExecutionResult:
        """Create an empty file (``.txt`` when no extension is given)."""
        base = parent or Path.home() / "Documents"
        if not Path(name).suffix:
            name = f"{name}.txt"
        target = base / name
        if self._dry_run:
            return ExecutionResult(True, f"I would create the file {target}.", path=str(target))
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch(exist_ok=True)
            return ExecutionResult(True, f"Created file '{name}' in {target.parent}.", path=str(target))
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't create the file: {exc}")

    def find_file(self, query: str, search_root: str | None = None) -> ExecutionResult:
        """Search for files matching *query* under *search_root* (defaults to home).

        A query that names a file type ("pdf", "spreadsheets") matches by
        extension; anything else matches the file name.
        """
        root = Path(search_root).expanduser() if search_root else Path.home()
        words = query.lower().split()
        suffix = self._EXTENSION_WORDS.get(words[-1]) if words else None
        name_part = "".join(words[:-1] if suffix and len(words) > 1 else words)
        if suffix and len(words) == 1:
            name_part = ""

        matches: list[Path] = []
        scanned = 0
        try:
            for p in root.rglob("*"):
                scanned += 1
                if scanned > 10_000:
                    break
                if not p.is_file():
                    continue
                if suffix and p.suffix.lower() != suffix:
                    continue
                if name_part and name_part not in p.stem.lower().replace(" ", ""):
                    continue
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
                return ExecutionResult(True, f"Found {path}. I don't open that kind of file automatically.", path=str(path))
            if self._dry_run:
                return ExecutionResult(True, f"Found {path}. I would open it.", path=str(path))
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except OSError as exc:
                return ExecutionResult(True, f"Found {path}, but Windows could not open it: {exc}", path=str(path))
            return ExecutionResult(True, f"Found and opened: {path}", path=str(path))
        names = ", ".join(str(m) for m in matches[:3])
        suffix_note = " Search was limited to the first 10,000 items." if scanned > 10_000 else ""
        return ExecutionResult(True, f"Found {len(matches)} matches: {names}.{suffix_note}", path=str(matches[0]))

    def recent_files(self, period: str = "today", limit: int = 5) -> ExecutionResult:
        """List the most recently modified files in the user's main folders."""
        now = datetime.now()
        since = {
            "today": now.replace(hour=0, minute=0, second=0, microsecond=0),
            "yesterday": now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1),
            "this week": now - timedelta(days=7),
            "recently": now - timedelta(days=3),
        }.get(period, now.replace(hour=0, minute=0, second=0, microsecond=0))
        until = since + timedelta(days=1) if period == "yesterday" else None

        found: list[tuple[float, Path]] = []
        for folder in self._USER_FOLDERS:
            root = Path.home() / folder
            if not root.is_dir():
                continue
            try:
                for p in root.rglob("*"):
                    if not p.is_file() or p.name.startswith((".", "~$")):
                        continue
                    mtime = p.stat().st_mtime
                    if mtime < since.timestamp() or (until and mtime >= until.timestamp()):
                        continue
                    found.append((mtime, p))
            except (PermissionError, OSError):
                continue
        if not found:
            return ExecutionResult(True, f"No files were modified {period}.")
        found.sort(reverse=True)
        top = [p for _, p in found[:limit]]
        listing = "; ".join(f"{p.name} in {p.parent.name}" for p in top)
        return ExecutionResult(True, f"Files modified {period}: {listing}.", path=str(top[0]))

    def rename_file(self, old_path: str, new_name: str) -> ExecutionResult:
        src = Path(old_path).expanduser()
        if not src.exists():
            return ExecutionResult(False, f"I couldn't find: {src}")
        dest = src.parent / new_name
        if self._dry_run:
            return ExecutionResult(True, f"I would rename '{src.name}' to '{new_name}'.", path=str(dest))
        try:
            src.rename(dest)
            return ExecutionResult(True, f"Renamed '{src.name}' to '{new_name}'.", path=str(dest))
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't rename the file: {exc}")

    def move_file(self, src_str: str, dest_str: str) -> ExecutionResult:
        src = Path(src_str).expanduser()
        dest = self.resolve_location(dest_str) or Path(dest_str).expanduser()
        if not src.exists():
            return ExecutionResult(False, f"I couldn't find: {src}")
        final = dest / src.name if dest.is_dir() else dest
        if self._dry_run:
            return ExecutionResult(True, f"I would move '{src.name}' to '{dest}'.", path=str(final))
        try:
            shutil.move(str(src), str(dest))
            return ExecutionResult(True, f"Moved '{src.name}' to '{dest}'.", path=str(final))
        except (OSError, shutil.Error) as exc:
            return ExecutionResult(False, f"I couldn't move the file: {exc}")

    def delete_file(self, path_str: str) -> ExecutionResult:
        """Move a file or folder to the Recycle Bin after confirmation."""
        path = Path(path_str).expanduser()
        if not path.exists():
            return ExecutionResult(False, f"I couldn't find: {path}")
        if self._dry_run:
            return ExecutionResult(True, f"I would move {path} to the Recycle Bin.")
        try:
            from send2trash import send2trash
            send2trash(str(path))
            return ExecutionResult(True, f"Moved '{path.name}' to the Recycle Bin.")
        except ImportError:
            return ExecutionResult(False, "Safe deletion is unavailable because send2trash is not installed.")
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't move that item to the Recycle Bin: {exc}")
