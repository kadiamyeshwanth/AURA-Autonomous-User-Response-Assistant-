from __future__ import annotations

import base64
import subprocess
import threading
from collections.abc import Callable


class WindowsTextToSpeech:
    """Local Windows SAPI speech output, run away from the UI thread."""

    def speak_async(self, text: str, on_finished: Callable[[], None]) -> None:
        thread = threading.Thread(target=self._speak, args=(text, on_finished), daemon=True)
        thread.start()

    @staticmethod
    def _speak(text: str, on_finished: Callable[[], None]) -> None:
        # Encoding avoids inserting user-controlled text into PowerShell source.
        encoded_text = base64.b64encode(text.encode("utf-16le")).decode("ascii")
        script = (
            "$text = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('"
            + encoded_text
            + "')); Add-Type -AssemblyName System.Speech; "
            "$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer; $speaker.Speak($text)"
        )
        try:
            subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=False, capture_output=True)
        finally:
            on_finished()
