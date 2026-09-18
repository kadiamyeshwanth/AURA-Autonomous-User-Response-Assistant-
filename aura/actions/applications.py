from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from aura.actions.results import ExecutionResult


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
                try:
                    subprocess.Popen([exe], shell=False)
                    return ExecutionResult(True, f"Opening {display}.")
                except OSError:
                    continue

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
        try:
            if app.kind == "shortcut":
                os.startfile(app.path)  # type: ignore[attr-defined]
            else:
                subprocess.Popen([str(app.path)], shell=False)
            return ExecutionResult(True, f"Opening {app.display}.")
        except OSError as exc:
            return ExecutionResult(False, f"I found {app.display}, but Windows could not open it: {exc}")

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
