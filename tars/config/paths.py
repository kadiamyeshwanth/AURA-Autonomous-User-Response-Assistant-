from __future__ import annotations

import os
from pathlib import Path


def tars_home() -> Path:
    """Directory holding TARS's user data: config, memory, tasks, logs, skills.

    Defaults to ``~/.tars``. The ``TARS_HOME`` environment variable overrides
    it so tests (and portable installs) never touch the real user's data.
    Resolved on every call so an override set after import still applies.
    """
    override = os.environ.get("TARS_HOME")
    if override:
        return Path(override).expanduser()
    home = Path.home() / ".tars"
    legacy = Path.home() / ".aura"          # where this app kept its data when it was called AURA
    if not home.exists() and legacy.is_dir():
        try:
            legacy.rename(home)             # same drive: instant, nothing is copied or lost
        except OSError:
            return legacy                   # in use (e.g. the old AURA build is running): keep using it
    return home


def asset_path(name: str) -> Path:
    """A bundled asset (icon, built-in skill): works from source and from a PyInstaller build."""
    import sys

    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / "assets" / name


def builtin_skills_dir() -> Path:
    import sys

    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / "skills"
