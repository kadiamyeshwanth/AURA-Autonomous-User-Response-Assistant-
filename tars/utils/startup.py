from __future__ import annotations

import logging
import sys
from pathlib import Path
import winreg

logger = logging.getLogger(__name__)

_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_NAME = "TARS_Assistant"
_LEGACY_NAMES = ("AURA_Assistant",)     # entries written when this app was called AURA


def _registered_names() -> list[str]:
    found = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_READ) as key:
            for name in (_APP_NAME, *_LEGACY_NAMES):
                try:
                    winreg.QueryValueEx(key, name)
                    found.append(name)
                except OSError:
                    pass
    except OSError:
        pass
    return found


def is_registered() -> bool:
    """Check if TARS (or the same app under its old name, AURA) starts with Windows."""
    return bool(_registered_names())

def register_startup() -> bool:
    """Register TARS to run when Windows starts."""
    try:
        if getattr(sys, "frozen", False):
            # Packaged build: the executable itself.
            command = f'"{sys.executable}"'
        else:
            # From source: pythonw.exe (no console window) running main.py.
            pythonw = Path(sys.executable).parent / "pythonw.exe"
            if not pythonw.exists():
                pythonw = Path(sys.executable)
            main_py = Path(__file__).parent.parent.parent / "main.py"
            command = f'"{pythonw}" "{main_py}"'
        
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, _APP_NAME, 0, winreg.REG_SZ, command)
        
        logger.info("TARS registered for Windows startup.")
        return True
    except Exception as exc:
        logger.error("Failed to register startup: %s", exc)
        return False

def unregister_startup() -> bool:
    """Remove TARS from Windows startup, including an entry left from when it was called AURA."""
    names = _registered_names()
    if not names:
        return True
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_WRITE) as key:
            for name in names:
                winreg.DeleteValue(key, name)
        logger.info("TARS removed from Windows startup (%s).", ", ".join(names))
        return True
    except OSError as exc:
        logger.warning("Failed to unregister startup: %s", exc)
        return False
