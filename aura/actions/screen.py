from __future__ import annotations

import base64
import io
import logging

from aura.actions.results import ExecutionResult
from aura.conversation.ollama import OllamaClient

logger = logging.getLogger(__name__)


class ScreenAction:
    """Answer questions about what is on the screen, using the local vision model only.

    A screenshot of the active window (or the whole screen) is downscaled,
    attached to a chat request to Ollama and answered by the multimodal
    local model. Nothing leaves the machine: OpenAI is never used for this,
    and the image is not stored. The question is passed through so "what
    does this error say" and "summarise this page" get specific answers.
    """

    _SYSTEM = (
        "You are AURA, a desktop assistant. The image is a screenshot of the user's screen or active window. "
        "Answer the user's question about what is visible, concretely and briefly (two to four sentences). "
        "If there is an error message or code, quote the important part exactly and say what it means. "
        "If the question can't be answered from the screenshot, say what you can see instead."
    )
    _MAX_EDGE = 1280

    def __init__(self, client: OllamaClient | None = None) -> None:
        self._client = client or OllamaClient()

    # ------------------------------------------------------------------ #
    # Capture                                                              #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _active_window_box() -> tuple[int, int, int, int] | None:
        try:
            import win32gui

            hwnd = win32gui.GetForegroundWindow()
            if not hwnd:
                return None
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            if right - left < 50 or bottom - top < 50:
                return None
            return left, top, right, bottom
        except Exception as exc:
            logger.debug("active window lookup failed: %s", exc)
            return None

    def capture(self, scope: str = "window") -> bytes | None:
        """PNG bytes of the active window (``window``) or the whole screen (``screen``)."""
        try:
            from PIL import ImageGrab
        except ImportError:
            return None
        box = self._active_window_box() if scope == "window" else None
        try:
            image = ImageGrab.grab(bbox=box) if box else ImageGrab.grab()
        except Exception as exc:
            logger.warning("Screen capture failed: %s", exc)
            return None
        image.thumbnail((self._MAX_EDGE, self._MAX_EDGE))
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, "PNG", optimize=True)
        return buffer.getvalue()

    # ------------------------------------------------------------------ #
    # Ask                                                                  #
    # ------------------------------------------------------------------ #

    def describe(self, question: str, scope: str = "window") -> ExecutionResult:
        if not self._client.available():
            return ExecutionResult(
                False,
                "Screen awareness needs the local model. Start Ollama (ollama run gemma3) and try again.",
            )
        png = self.capture(scope)
        if png is None:
            return ExecutionResult(False, "I couldn't capture the screen.")
        prompt = question.strip() or "What is on this screen?"
        messages = [
            {"role": "system", "content": self._SYSTEM},
            {"role": "user", "content": prompt, "images": [base64.b64encode(png).decode("ascii")]},
        ]
        answer = self._client.chat(messages, temperature=0, timeout=180)
        if not answer:
            return ExecutionResult(False, "The local model didn't answer. It may not support images — try `ollama pull gemma3`.")
        return ExecutionResult(True, answer.strip())
