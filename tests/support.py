"""Shared test scaffolding.

Every test that touches ``Assistant``, settings, memory, tasks or the audit
log must run inside ``IsolatedAuraTestCase`` so it never reads or writes the
real ``~/.aura`` and never calls Ollama or OpenAI.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from aura.config.settings import reset_settings
from aura.brain.providers import OllamaProvider
from aura.conversation.ollama import OllamaClient


class IsolatedAuraTestCase(unittest.TestCase):
    """A private AURA_HOME per test, with the LLM backends switched off."""

    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.aura_home = self._tmp.name

        env = {"AURA_HOME": self.aura_home}
        self._env = patch.dict(os.environ, env)
        self._env.start()
        for key in ("OPENAI_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "AURA_LLM_API_KEY"):
            os.environ.pop(key, None)  # patch.dict restores them on stop: cloud providers unconfigured

        # Offline: the local Ollama server is reported unavailable to every client.
        self._ollama = patch.object(OllamaClient, "available", return_value=False)
        self._ollama.start()
        self._openai = patch.object(OllamaProvider, "reachable", return_value=False)
        self._openai.start()

        reset_settings()
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        self._openai.stop()
        self._ollama.stop()
        self._env.stop()
        reset_settings()
        self._tmp.cleanup()
