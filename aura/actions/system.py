from __future__ import annotations

import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from aura.actions.results import ExecutionResult


class SystemAction:
    """Safe system-level actions (screenshot, battery, storage, time, lock, shutdown)."""

    def screenshot(self) -> ExecutionResult:
        destination = Path.home() / "Pictures" / "AURA"
        destination.mkdir(parents=True, exist_ok=True)
        file_path = destination / f"screenshot-{datetime.now():%Y%m%d-%H%M%S}.png"
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
            "$bounds=[Windows.Forms.Screen]::PrimaryScreen.Bounds; "
            "$image=New-Object Drawing.Bitmap $bounds.Width,$bounds.Height; "
            "$graphics=[Drawing.Graphics]::FromImage($image); "
            "$graphics.CopyFromScreen($bounds.Location,[Drawing.Point]::Empty,$bounds.Size); "
            f"$image.Save('{file_path.as_posix()}',[Drawing.Imaging.ImageFormat]::Png); $graphics.Dispose(); $image.Dispose()"
        )
        try:
            completed = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", script],
                capture_output=True,
                timeout=15,
            )
            if completed.returncode == 0 and file_path.exists():
                return ExecutionResult(True, f"Screenshot saved to {file_path}.")
        except (OSError, subprocess.TimeoutExpired):
            pass
        return ExecutionResult(False, "I couldn't take a screenshot. Please check Windows screen-capture permissions.")

    def storage(self) -> ExecutionResult:
        usage = shutil.disk_usage(Path.home().anchor)
        free = usage.free // (1024**3)
        total = usage.total // (1024**3)
        return ExecutionResult(True, f"You have {free} gigabytes free out of {total} gigabytes of storage.")

    def battery(self) -> ExecutionResult:
        command = "(Get-CimInstance Win32_Battery | Select-Object -First 1 -ExpandProperty EstimatedChargeRemaining)"
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", command],
                capture_output=True,
                text=True,
                timeout=5,
            )
            value = result.stdout.strip()
            if value.isdigit():
                pct = int(value)
                status = "charging" if pct > 98 else ("low" if pct < 20 else "")
                suffix = f" — {status}" if status else ""
                return ExecutionResult(True, f"Your battery is at {value} percent{suffix}.")
        except (OSError, subprocess.TimeoutExpired):
            pass
        return ExecutionResult(False, "I couldn't read a battery percentage. Your computer may not report one.")

    def check_time(self) -> ExecutionResult:
        now = datetime.now()
        return ExecutionResult(True, f"It is {now.strftime('%I:%M %p').lstrip('0')} on {now.strftime('%A, %B %d')}.")

    def lock_pc(self) -> ExecutionResult:
        """Lock the workstation immediately."""
        try:
            subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"], check=False, timeout=5)
            return ExecutionResult(True, "Locking your computer.")
        except OSError as exc:
            return ExecutionResult(False, f"I couldn't lock the screen: {exc}")

    def open_settings(self) -> ExecutionResult:
        try:
            subprocess.Popen(["ms-settings:"], shell=True)
            return ExecutionResult(True, "Opening Windows Settings.")
        except OSError:
            try:
                subprocess.Popen(["explorer.exe", "ms-settings:"], shell=False)
                return ExecutionResult(True, "Opening Windows Settings.")
            except OSError as exc:
                return ExecutionResult(False, f"I couldn't open Settings: {exc}")

    def shutdown(self, delay_seconds: int = 5) -> ExecutionResult:
        """Shutdown the computer. MUST only be called after explicit confirmation."""
        try:
            subprocess.run(["shutdown", "/s", "/t", str(delay_seconds)], check=False)
            return ExecutionResult(True, f"Shutting down in {delay_seconds} seconds.")
        except OSError as exc:
            return ExecutionResult(False, f"Shutdown failed: {exc}")

    def restart(self, delay_seconds: int = 5) -> ExecutionResult:
        """Restart the computer. MUST only be called after explicit confirmation."""
        try:
            subprocess.run(["shutdown", "/r", "/t", str(delay_seconds)], check=False)
            return ExecutionResult(True, f"Restarting in {delay_seconds} seconds.")
        except OSError as exc:
            return ExecutionResult(False, f"Restart failed: {exc}")

    def sign_out(self) -> ExecutionResult:
        try:
            subprocess.run(["shutdown", "/l"], check=False)
            return ExecutionResult(True, "Signing out.")
        except OSError as exc:
            return ExecutionResult(False, f"Sign out failed: {exc}")
