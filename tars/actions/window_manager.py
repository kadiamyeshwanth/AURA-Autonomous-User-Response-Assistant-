from __future__ import annotations

import logging
import re
import subprocess
import time

from tars.actions.results import ExecutionResult

logger = logging.getLogger(__name__)


class WindowManager:
    """Close applications by name.

    Closing is graceful: the process receives a normal close request (the same
    as clicking the X button), so apps with unsaved work get to prompt the
    user. Nothing is force-killed.
    """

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
        "teams": ["Teams.exe", "ms-teams.exe"],
        "telegram": ["Telegram.exe"],
        "notepad": ["notepad.exe"],
        "calculator": ["CalculatorApp.exe", "calc.exe"],
        "explorer": ["explorer.exe"],       # resolved so the protected-process guard can explain itself
        "file explorer": ["explorer.exe"],
        "powershell": ["powershell.exe", "pwsh.exe"],
        "cmd": ["cmd.exe"],
        "command prompt": ["cmd.exe"],
        "pycharm": ["pycharm64.exe"],
        "zoom": ["Zoom.exe"],
        "vlc": ["vlc.exe"],
        "paint": ["mspaint.exe"],
    }

    # Killing any of these takes the desktop, login session or OS down with it.
    _PROTECTED = frozenset({
        "explorer.exe", "csrss.exe", "winlogon.exe", "wininit.exe", "services.exe",
        "lsass.exe", "svchost.exe", "smss.exe", "dwm.exe", "system", "registry",
        "fontdrvhost.exe", "sihost.exe", "taskhostw.exe", "runtimebroker.exe",
        "startmenuexperiencehost.exe", "shellexperiencehost.exe", "searchhost.exe",
    })

    _SAFE_IMAGE_NAME = re.compile(r"^[A-Za-z0-9._ -]{1,64}$")

    _GRACE_SECONDS = 3.0

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    def refusal(self, application: str) -> str | None:
        """Why *application* can't be closed at all, or None if it may be tried.

        Checked before the confirmation prompt so the user is never asked to
        approve something that would be refused anyway.
        """
        target = application.lower().strip()
        if len(target) < 2:
            return "Tell me which application to close."
        exe_names = self._resolve(target)
        if exe_names is None:
            return f"I don't know how to close '{application}'."
        protected = [exe for exe in exe_names if exe.lower() in self._PROTECTED]
        if protected:
            return (
                f"I won't close {protected[0]} — it is part of the Windows desktop itself. "
                "Close that window manually instead."
            )
        return None

    def close(self, application: str) -> ExecutionResult:
        """Ask every process matching *application* to close, then report."""
        refusal = self.refusal(application)
        if refusal:
            return ExecutionResult(False, refusal)
        exe_names = self._resolve(application.lower().strip()) or []

        running = [exe for exe in exe_names if self._is_running(exe)]
        if not running:
            return ExecutionResult(False, f"I couldn't find {application} running on your computer.")

        if self._dry_run:
            return ExecutionResult(True, f"I would ask {', '.join(running)} to close.")

        requested: list[str] = []
        for exe in running:
            try:
                completed = subprocess.run(
                    ["taskkill", "/IM", exe],  # no /F: a normal close request
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if completed.returncode == 0:
                    requested.append(exe)
                else:
                    logger.warning("taskkill %s returned %s: %s", exe, completed.returncode, completed.stderr.strip())
            except (OSError, subprocess.TimeoutExpired) as exc:
                logger.warning("taskkill failed for %s: %s", exe, exc)

        if not requested:
            return ExecutionResult(False, f"Windows would not let me close {application}.")

        display = application.title()
        if self._wait_for_exit(requested):
            return ExecutionResult(True, f"Closed {display}.")
        return ExecutionResult(
            True,
            f"I asked {display} to close, but it is still open — it may be waiting for you to save your work.",
        )

    # ------------------------------------------------------------------ #
    # Helpers                                                              #
    # ------------------------------------------------------------------ #

    def _resolve(self, target: str) -> list[str] | None:
        """Friendly name → image names. Word-level matching, never substring."""
        if target in self._PROCESS_MAP:
            return self._PROCESS_MAP[target]
        for key, exes in self._PROCESS_MAP.items():
            if target in key.split():
                return exes
        # Last resort: the user named a process image directly ("close obsidian").
        image = target if target.endswith(".exe") else f"{target}.exe"
        if self._SAFE_IMAGE_NAME.match(image):
            return [image]
        return None

    @staticmethod
    def _is_running(image: str) -> bool:
        try:
            import psutil
        except ImportError:
            return True  # cannot check; let taskkill report
        wanted = image.lower()
        for process in psutil.process_iter(["name"]):
            if (process.info.get("name") or "").lower() == wanted:
                return True
        return False

    def _wait_for_exit(self, images: list[str]) -> bool:
        deadline = time.monotonic() + self._GRACE_SECONDS
        while time.monotonic() < deadline:
            if not any(self._is_running(image) for image in images):
                return True
            time.sleep(0.25)
        return not any(self._is_running(image) for image in images)
