from __future__ import annotations

import logging
import subprocess

from aura.actions.results import ExecutionResult

logger = logging.getLogger(__name__)


class WindowManager:
    """Close applications by name, title, or process using psutil + taskkill."""

    # Map friendly names → process exe names
    _PROCESS_MAP: dict[str, list[str]] = {
        "chrome": ["chrome.exe"],
        "google chrome": ["chrome.exe"],
        "edge": ["msedge.exe"],
        "firefox": ["firefox.exe"],
        "brave": ["brave.exe"],
        "vscode": ["Code.exe"],
        "vs code": ["Code.exe"],
        "visual studio code": ["Code.exe"],
        "spotify": ["Spotify.exe"],
        "discord": ["Discord.exe"],
        "slack": ["slack.exe"],
        "teams": ["Teams.exe"],
        "telegram": ["Telegram.exe"],
        "notepad": ["notepad.exe"],
        "calculator": ["CalculatorApp.exe", "calc.exe"],
        "explorer": ["explorer.exe"],
        "file explorer": ["explorer.exe"],
        "powershell": ["powershell.exe", "pwsh.exe"],
        "cmd": ["cmd.exe"],
        "command prompt": ["cmd.exe"],
        "pycharm": ["pycharm64.exe"],
        "zoom": ["Zoom.exe"],
        "vlc": ["vlc.exe"],
        "paint": ["mspaint.exe"],
    }

    def close(self, application: str) -> ExecutionResult:
        """Terminate all processes matching the given application name."""
        target = application.lower().strip()
        exe_names = self._PROCESS_MAP.get(target)

        # If not in map, try fuzzy match
        if not exe_names:
            for key, exes in self._PROCESS_MAP.items():
                if target in key or key in target:
                    exe_names = exes
                    break

        # Last resort: treat the input itself as a process name
        if not exe_names:
            exe_names = [application if application.endswith(".exe") else f"{application}.exe"]

        closed = []
        failed = []
        for exe in exe_names:
            try:
                result = subprocess.run(
                    ["taskkill", "/F", "/IM", exe],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode == 0:
                    closed.append(exe)
                else:
                    failed.append(exe)
            except Exception as exc:
                logger.warning("taskkill failed for %s: %s", exe, exc)
                failed.append(exe)

        if closed:
            display = application.title()
            return ExecutionResult(True, f"Closed {display}.")
        return ExecutionResult(False, f"I couldn't find {application} running on your computer.")
