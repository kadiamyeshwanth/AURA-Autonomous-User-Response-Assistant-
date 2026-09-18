from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


class ApplicationAction:
    """Launch and discover installed applications."""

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

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    def open(self, application: str):
        from aura.actions.results import ExecutionResult

        # Try the key-map first
        candidates = self._COMMANDS.get(application)
        display_name = self._DISPLAY_NAMES.get(application, application.replace("_", " ").title())

        if candidates:
            for cmd in candidates:
                # ms-* URIs use shell=True
                if cmd.startswith("ms-"):
                    if self._dry_run:
                        return ExecutionResult(True, f"I would open {display_name}.")
                    try:
                        subprocess.Popen(["explorer.exe", cmd], shell=False)
                        return ExecutionResult(True, f"Opening {display_name}.")
                    except OSError:
                        continue
                exe = shutil.which(cmd)
                if exe:
                    if self._dry_run:
                        return ExecutionResult(True, f"I would open {display_name}.")
                    try:
                        subprocess.Popen([exe], shell=False)
                        return ExecutionResult(True, f"Opening {display_name}.")
                    except OSError:
                        continue
                # Try as a bare executable name
                if self._dry_run:
                    return ExecutionResult(True, f"I would open {display_name}.")
                try:
                    subprocess.Popen([cmd], shell=False)
                    return ExecutionResult(True, f"Opening {display_name}.")
                except OSError:
                    continue

        # Fallback: discover via PATH + Start Menu
        return self._open_discovered(application)

    def _open_discovered(self, application: str):
        from aura.actions.results import ExecutionResult

        wanted = "".join(c for c in application.lower() if c.isalnum())
        executable = shutil.which(application) or shutil.which(f"{application}.exe")
        if executable:
            if self._dry_run:
                return ExecutionResult(True, f"I would open {application}.")
            try:
                subprocess.Popen([executable], shell=False)
                return ExecutionResult(True, f"Opening {application}.")
            except OSError as exc:
                return ExecutionResult(False, f"I found {application}, but Windows could not open it: {exc}")

        start_menu = [
            Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        ]
        for root in start_menu:
            if root.exists():
                for shortcut in root.rglob("*.lnk"):
                    name = "".join(c for c in shortcut.stem.lower() if c.isalnum())
                    if wanted and (wanted in name or name in wanted):
                        if self._dry_run:
                            return ExecutionResult(True, f"I would open {shortcut.stem}.")
                        try:
                            os.startfile(shortcut)  # type: ignore[attr-defined]
                            return ExecutionResult(True, f"Opening {shortcut.stem}.")
                        except OSError as exc:
                            return ExecutionResult(False, f"I found {shortcut.stem}, but Windows could not open it: {exc}")

        return ExecutionResult(False, f"I couldn't find '{application}' on your computer.")
