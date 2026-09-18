from __future__ import annotations

import base64
import subprocess
import threading
from collections.abc import Callable


class WindowsTextToSpeech:
    """Local Windows SAPI speech output, run away from the UI thread.

    ``before``/``after`` hooks bracket every utterance; the voice listener
    uses them to mute the microphone so AURA never reacts to its own voice.
    """

    def __init__(self, before: Callable[[], None] | None = None, after: Callable[[], None] | None = None) -> None:
        self._before = before or (lambda: None)
        self._after = after or (lambda: None)

    def speak_async(self, text: str, on_finished: Callable[[], None]) -> None:
        thread = threading.Thread(target=self._speak, args=(text, on_finished), daemon=True)
        thread.start()

    def _speak(self, text: str, on_finished: Callable[[], None]) -> None:
        # Encoding avoids inserting user-controlled text into PowerShell source.
        encoded_text = base64.b64encode(text.encode("utf-16le")).decode("ascii")
        script = (
            "$text = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('"
            + encoded_text
            + "')); Add-Type -AssemblyName System.Speech; "
            "$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer; $speaker.Speak($text)"
        )
        self._before()
        try:
            subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=False, capture_output=True)
        finally:
            self._after()
            on_finished()
