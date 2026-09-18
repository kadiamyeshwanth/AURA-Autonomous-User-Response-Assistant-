from __future__ import annotations

import logging
import sys
from pathlib import Path
import winreg

logger = logging.getLogger(__name__)

_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_NAME = "AURA_Assistant"

def is_registered() -> bool:
    """Check if AURA is registered to run on startup."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, _APP_NAME)
            return True
    except OSError:
        return False

def register_startup() -> bool:
    """Register AURA to run when Windows starts."""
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
        
        logger.info("AURA registered for Windows startup.")
        return True
    except Exception as exc:
        logger.error("Failed to register startup: %s", exc)
        return False

def unregister_startup() -> bool:
    """Remove AURA from Windows startup."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_WRITE) as key:
            winreg.DeleteValue(key, _APP_NAME)
        logger.info("AURA removed from Windows startup.")
        return True
    except OSError as exc:
        logger.warning("Failed to unregister startup (may not exist): %s", exc)
        return False
