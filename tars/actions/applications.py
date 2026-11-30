from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from tars.actions.results import ExecutionResult


@dataclass(frozen=True)
class DiscoveredApplication:
    """Something discovery found on this machine that could be launched.

    Discovery never launches; the assistant asks the user to confirm first.
    """

    display: str
    path: Path
    kind: str  # "executable" (found on PATH) or "shortcut" (Start Menu .lnk)


class ApplicationAction:
    """Launch known applications and discover unknown ones safely."""

    # Known executables / shell commands
    _COMMANDS: dict[str, list[str]] = {
        # System tools
        "calculator": ["calc.exe"],
        "notepad": ["notepad.exe"],
        "file_explorer": ["explorer.exe"],
        "command_prompt": ["cmd.exe"],
        "powershell": ["powershell.exe"],
        "task_manager": ["taskmgr.exe"],
        "paint": ["mspaint.exe"],
        "snipping_tool": ["SnippingTool.exe"],
        "control_panel": ["control.exe"],
        "windows_settings": ["ms-settings:"],
        "windows_store": ["ms-windows-store:"],
        "clock": ["ms-clock:"],
        "calendar_app": ["outlookcal:"],
        "windows_terminal": ["wt.exe"],
        # Browsers
        "chrome": ["chrome.exe"],
        "edge": ["msedge.exe"],
        "firefox": ["firefox.exe"],
        "brave": ["brave.exe"],
        "opera": ["opera.exe"],
        # Dev tools
        "vscode": ["code", "code.cmd"],
        "visual_studio": ["devenv.exe"],
        "pycharm": ["pycharm64.exe", "pycharm.exe"],
        "intellij": ["idea64.exe"],
        "git_bash": ["git-bash.exe"],
        "postman": ["Postman.exe"],
        "docker": ["Docker Desktop.exe"],
        "android_studio": ["studio64.exe"],
        # Communication
        "discord": ["Discord.exe"],
        "slack": ["slack.exe"],
        "teams": ["Teams.exe"],
        "telegram": ["Telegram.exe"],
        "whatsapp": ["WhatsApp.exe"],
        "zoom": ["Zoom.exe"],
        # Media
        "spotify": ["Spotify.exe"],
        "vlc": ["vlc.exe"],
        "windows_media_player": ["wmplayer.exe"],
        # Productivity
        "word": ["WINWORD.EXE"],
        "excel": ["EXCEL.EXE"],
        "powerpoint": ["POWERPNT.EXE"],
        "onenote": ["ONENOTE.EXE"],
        "outlook": ["OUTLOOK.EXE"],
        "notion": ["Notion.exe"],
        "obsidian": ["Obsidian.exe"],
    }

    _DISPLAY_NAMES: dict[str, str] = {
        "calculator": "Calculator",
        "notepad": "Notepad",
        "file_explorer": "File Explorer",
        "command_prompt": "Command Prompt",
        "powershell": "PowerShell",
        "task_manager": "Task Manager",
        "paint": "Paint",
        "snipping_tool": "Snipping Tool",
        "control_panel": "Control Panel",
        "windows_settings": "Windows Settings",
        "windows_terminal": "Windows Terminal",
        "chrome": "Chrome",
        "edge": "Edge",
        "firefox": "Firefox",
        "brave": "Brave",
        "vscode": "VS Code",
        "visual_studio": "Visual Studio",
        "pycharm": "PyCharm",
        "discord": "Discord",
        "slack": "Slack",
        "teams": "Microsoft Teams",
        "telegram": "Telegram",
        "whatsapp": "WhatsApp",
        "zoom": "Zoom",
        "spotify": "Spotify",
        "vlc": "VLC",
        "word": "Microsoft Word",
        "excel": "Microsoft Excel",
        "powerpoint": "PowerPoint",
        "onenote": "OneNote",
        "outlook": "Outlook",
        "notion": "Notion",
        "obsidian": "Obsidian",
    }

    # Shortcut names that must never be picked by fuzzy discovery.
    _SHORTCUT_DENY_WORDS = ("uninstall", "remove", "repair")

    # Single-window apps: if one of these is running, "open X" means "show me X",
    # not "start a second copy". Multi-instance tools (Notepad, terminals) are absent.
    _PROCESSES: dict[str, tuple[str, ...]] = {
        "chrome": ("chrome.exe",), "edge": ("msedge.exe",), "firefox": ("firefox.exe",),
        "brave": ("brave.exe",), "opera": ("opera.exe",), "vscode": ("Code.exe",),
        "spotify": ("Spotify.exe",), "discord": ("Discord.exe",), "slack": ("slack.exe",),
        "teams": ("ms-teams.exe", "Teams.exe"), "telegram": ("Telegram.exe",), "whatsapp": ("WhatsApp.exe",),
        "zoom": ("Zoom.exe",), "notion": ("Notion.exe",), "obsidian": ("Obsidian.exe",),
        "word": ("WINWORD.EXE",), "excel": ("EXCEL.EXE",), "powerpoint": ("POWERPNT.EXE",),
        "outlook": ("OUTLOOK.EXE",), "onenote": ("ONENOTE.EXE",), "vlc": ("vlc.exe",),
        "pycharm": ("pycharm64.exe",), "postman": ("Postman.exe",), "docker": ("Docker Desktop.exe",),
    }

    # How long a freshly launched process gets before "it exited" counts as a failure.
    _LAUNCH_GRACE_SECONDS = 0.8

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    # ------------------------------------------------------------------ #
    # Known applications                                                   #
    # ------------------------------------------------------------------ #

    @classmethod
    def is_known(cls, application: str) -> bool:
        return application in cls._COMMANDS

    def display_name(self, application: str) -> str:
        return self._DISPLAY_NAMES.get(application, application.replace("_", " ").title())

    def open(self, application: str) -> ExecutionResult:
        """Launch an application from the known allow-list.

        Unknown names are refused here on purpose: the assistant must route
        them through ``discover`` so the user confirms what will be launched.
        """
        candidates = self._COMMANDS.get(application)
        display = self.display_name(application)
        if not candidates:
            return ExecutionResult(False, f"'{application}' isn't one of my known applications.")
        if self._dry_run:
            # A plan, not a launch: independent of what this machine has installed.
            return ExecutionResult(True, f"I would open {display}.")

        running = self._running_image(application)
        if running:
            focused = self._bring_to_front(display)
            note = " I brought it to the front." if focused else ""
            return ExecutionResult(True, f"{display} is already open.{note}")

        for cmd in candidates:
            # ms-* URIs are handed to the shell by explorer.exe
            if cmd.endswith(":"):
                try:
                    subprocess.Popen(["explorer.exe", cmd], shell=False)
                    return ExecutionResult(True, f"Opening {display}.")
                except OSError:
                    continue
            exe = shutil.which(cmd)
            if exe:
                result = self._start([exe], display)
                if result is not None:
                    return result

        # Known app that isn't on PATH (Chrome, Spotify, ...): use its Start
        # Menu shortcut. This is still the allow-listed app, so no confirmation.
        found = self._find_shortcut(display)
        if found is None:
            return ExecutionResult(False, f"I couldn't find {display} on your computer.")
        return self.launch(found)

    # ------------------------------------------------------------------ #
    # Discovery (never launches)                                           #
    # ------------------------------------------------------------------ #

    def discover(self, application: str) -> DiscoveredApplication | None:
        """Resolve an unknown name to something launchable, without launching.

        Executables that live inside the Windows directory are refused: tools
        such as format, diskpart, regedit and shutdown must be explicit
        allow-list entries, never reachable by "open <word>".
        """
        wanted = self._alnum(application)
        if len(wanted) < 2:
            return None

        for candidate in (application, f"{application}.exe"):
            executable = shutil.which(candidate)
            if executable and not self._inside_windows_dir(Path(executable)):
                return DiscoveredApplication(Path(executable).stem, Path(executable), "executable")

        return self._find_shortcut(application)

    def launch(self, app: DiscoveredApplication) -> ExecutionResult:
        """Launch something previously returned by ``discover``."""
        if self._dry_run:
            return ExecutionResult(True, f"I would open {app.display}.")
        if app.kind == "shortcut":
            try:
                os.startfile(app.path)  # type: ignore[attr-defined]
                return ExecutionResult(True, f"Opening {app.display}.")
            except OSError as exc:
                return ExecutionResult(False, f"I found {app.display}, but Windows could not open it: {exc}")
        result = self._start([str(app.path)], app.display)
        return result if result is not None else ExecutionResult(False, f"I found {app.display}, but it failed to start.")

    def _start(self, command: list[str], display: str) -> ExecutionResult | None:
        """Start *command*; None if it couldn't be started at all (caller tries the next candidate)."""
        try:
            process = subprocess.Popen(command, shell=False)
        except OSError:
            return None
        # A launcher that hands off to a running instance exits 0 at once (Chrome,
        # VS Code); a crash on startup exits non-zero. Only the latter is a failure.
        time.sleep(self._LAUNCH_GRACE_SECONDS)
        code = process.poll()
        if code not in (None, 0):
            return ExecutionResult(False, f"{display} appears to have failed to start (exit code {code}).")
        return ExecutionResult(True, f"Opening {display}.")

    # ------------------------------------------------------------------ #
    # Running-instance detection                                           #
    # ------------------------------------------------------------------ #

    @classmethod
    def _running_image(cls, application: str) -> str | None:
        images = cls._PROCESSES.get(application)
        if not images:
            return None
        try:
            import psutil
        except ImportError:
            return None
        wanted = {image.lower() for image in images}
        for process in psutil.process_iter(["name"]):
            name = (process.info.get("name") or "").lower()
            if name in wanted:
                return name
        return None

    @staticmethod
    def _bring_to_front(display: str) -> bool:
        """Best effort: focus the first visible window whose title mentions the app."""
        try:
            import win32con
            import win32gui
        except ImportError:
            return False
        wanted = display.lower()
        found: list[int] = []

        def collect(hwnd: int, _extra: object) -> None:
            if win32gui.IsWindowVisible(hwnd) and wanted in win32gui.GetWindowText(hwnd).lower():
                found.append(hwnd)

        try:
            win32gui.EnumWindows(collect, None)
            if not found:
                return False
            win32gui.ShowWindow(found[0], win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(found[0])
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ #
    # Helpers                                                              #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _alnum(text: str) -> str:
        return "".join(c for c in text.lower() if c.isalnum())

    @staticmethod
    def _inside_windows_dir(path: Path) -> bool:
        windows_dir = Path(os.environ.get("SystemRoot") or os.environ.get("WINDIR") or "C:/Windows")
        try:
            return path.resolve().is_relative_to(windows_dir.resolve())
        except OSError:
            return True  # unreadable path: refuse rather than guess

    @classmethod
    def _start_menu_roots(cls) -> list[Path]:
        return [
            Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        ]

    def _find_shortcut(self, application: str) -> DiscoveredApplication | None:
        """Best-ranked Start Menu shortcut: exact stem, then prefix, then substring."""
        wanted = self._alnum(application)
        if len(wanted) < 2:
            return None

        best: tuple[int, int, Path] | None = None  # (score, -len(name), path)
        for root in self._start_menu_roots():
            if not root.exists():
                continue
            for shortcut in root.rglob("*.lnk"):
                stem = shortcut.stem
                if any(word in stem.lower() for word in self._SHORTCUT_DENY_WORDS):
                    continue
                name = self._alnum(stem)
                if name == wanted:
                    score = 3
                elif name.startswith(wanted):
                    score = 2
                elif len(wanted) >= 3 and wanted in name:
                    score = 1
                else:
                    continue
                key = (score, -len(name), shortcut)
                if best is None or key[:2] > best[:2]:
                    best = key
        if best is None:
            return None
        return DiscoveredApplication(best[2].stem, best[2], "shortcut")
