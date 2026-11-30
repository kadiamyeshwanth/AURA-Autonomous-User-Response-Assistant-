"""Shared test scaffolding.

Every test that touches ``Assistant``, settings, memory, tasks or the audit
log must run inside ``IsolatedTarsTestCase`` so it never reads or writes the
real ``~/.tars`` and never calls Ollama or OpenAI.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from tars.config.settings import reset_settings
from tars.brain.providers import OllamaProvider
from tars.conversation.ollama import OllamaClient


class IsolatedTarsTestCase(unittest.TestCase):
    """A private TARS_HOME per test, with the LLM backends switched off."""

    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.tars_home = self._tmp.name

        env = {"TARS_HOME": self.tars_home}
        self._env = patch.dict(os.environ, env)
        self._env.start()
        for key in ("OPENAI_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "TARS_LLM_API_KEY"):
            os.environ.pop(key, None)  # patch.dict restores them on stop: cloud providers unconfigured

        # Offline: the local Ollama server is reported unavailable to every client.
        self._ollama = patch.object(OllamaClient, "available", return_value=False)
        self._ollama.start()
        self._openai = patch.object(OllamaProvider, "reachable", return_value=False)
        self._openai.start()

        # Nothing a test does may open a window or a browser tab on the developer's desktop.
        # (A real-mode git test used to open its temporary project folder in Explorer.)
        self.opened: list[str] = []
        self._startfile = patch("os.startfile", create=True, side_effect=lambda p, *a, **k: self.opened.append(str(p)))
        self._startfile.start()
        self._browser = patch("webbrowser.open", side_effect=lambda url, *a, **k: self.opened.append(url) or True)
        self._browser.start()

        reset_settings()
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        self._browser.stop()
        self._startfile.stop()
        self._openai.stop()
        self._ollama.stop()
        self._env.stop()
        reset_settings()
        self._tmp.cleanup()
