from __future__ import annotations

import logging
import subprocess

from aura.actions.results import ExecutionResult

logger = logging.getLogger(__name__)


class MediaAction:
    """Volume control and media key simulation for Windows."""

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    # ------------------------------------------------------------------ #
    # Volume                                                               #
    # ------------------------------------------------------------------ #

    def volume_up(self, steps: int = 5) -> ExecutionResult:
        """Increase volume by pressing the VK_VOLUME_UP virtual key."""
        return self._send_keys("VolumeUp", steps, "Volume increased.")

    def volume_down(self, steps: int = 5) -> ExecutionResult:
        return self._send_keys("VolumeDown", steps, "Volume decreased.")

    def mute(self) -> ExecutionResult:
        return self._send_keys("VolumeMute", 1, "Muted.")

    def unmute(self) -> ExecutionResult:
        return self._send_keys("VolumeMute", 1, "Unmuted.")

    def set_volume(self, level: int) -> ExecutionResult:
        """Set master volume to an absolute percentage (0-100) via PowerShell / pycaw."""
        level = max(0, min(100, level))
        if self._dry_run:
            return ExecutionResult(True, f"I would set the volume to {level} percent.")
        try:
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMasterVolumeLevelScalar(level / 100.0, None)
            return ExecutionResult(True, f"Volume set to {level} percent.")
        except Exception:
            # Fallback: PowerShell nircmd-free approach
            script = (
                f"$obj = New-Object -ComObject WScript.Shell; "
                f"for($i=0;$i -lt 50;$i++){{$obj.SendKeys([char]174)}};"
                f"for($i=0;$i -lt {level // 2};$i++){{$obj.SendKeys([char]175)}}"
            )
            try:
                subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=False, capture_output=True, timeout=5)
                return ExecutionResult(True, f"Volume set to approximately {level} percent.")
            except Exception as exc:
                return ExecutionResult(False, f"I couldn't set the volume: {exc}")

    # ------------------------------------------------------------------ #
    # Media keys                                                           #
    # ------------------------------------------------------------------ #

    def play_pause(self) -> ExecutionResult:
        return self._send_keys("MediaPlayPause", 1, "Play / Pause toggled.")

    def next_track(self) -> ExecutionResult:
        return self._send_keys("MediaNextTrack", 1, "Skipped to the next track.")

    def prev_track(self) -> ExecutionResult:
        return self._send_keys("MediaPreviousTrack", 1, "Went back to the previous track.")

    # ------------------------------------------------------------------ #
    # Internal                                                             #
    # ------------------------------------------------------------------ #

    def _send_keys(self, key_name: str, count: int, success_msg: str) -> ExecutionResult:
        """Use PowerShell SendKeys / WScript to press a virtual key."""
        if self._dry_run:
            return ExecutionResult(True, f"I would press {key_name} {count} time{'s' if count != 1 else ''}.")
        _VK = {
            "VolumeUp": 175,
            "VolumeDown": 174,
            "VolumeMute": 173,
            "MediaPlayPause": 179,
            "MediaNextTrack": 176,
            "MediaPreviousTrack": 177,
        }
        code = _VK.get(key_name)
        if code is None:
            return ExecutionResult(False, f"Unknown key: {key_name}")
        presses = ";".join(f"$wsh.SendKeys([char]{code})" for _ in range(count))
        script = f"$wsh = New-Object -ComObject WScript.Shell; {presses}"
        try:
            subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", script],
                check=False,
                capture_output=True,
                timeout=5,
            )
            return ExecutionResult(True, success_msg)
        except Exception as exc:
            return ExecutionResult(False, f"Media key failed: {exc}")
