from __future__ import annotations

import os
from pathlib import Path


def aura_home() -> Path:
    """Directory holding AURA's user data: config, memory, tasks, logs, skills.

    Defaults to ``~/.aura``. The ``AURA_HOME`` environment variable overrides
    it so tests (and portable installs) never touch the real user's data.
    Resolved on every call so an override set after import still applies.
    """
    override = os.environ.get("AURA_HOME")
    return Path(override).expanduser() if override else Path.home() / ".aura"


def asset_path(name: str) -> Path:
    """A bundled asset (icon, built-in skill): works from source and from a PyInstaller build."""
    import sys

    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / "assets" / name


def builtin_skills_dir() -> Path:
    import sys

    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / "skills"
