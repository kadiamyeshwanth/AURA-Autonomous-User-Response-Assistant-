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
from aura.conversation.ai_responder import AIConversation
from aura.conversation.local_responder import LocalAIConversation


class IsolatedAuraTestCase(unittest.TestCase):
    """A private AURA_HOME per test, with the LLM backends switched off."""

    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.aura_home = self._tmp.name

        env = {"AURA_HOME": self.aura_home}
        self._env = patch.dict(os.environ, env)
        self._env.start()
        os.environ.pop("OPENAI_API_KEY", None)  # patch.dict restores it on stop

        # Offline: Ollama is reported unavailable, OpenAI is unconfigured.
        self._ollama = patch.object(LocalAIConversation, "_available", return_value=False)
        self._ollama.start()
        self._openai = patch.object(AIConversation, "respond", return_value=None)
        self._openai.start()

        reset_settings()
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        self._openai.stop()
        self._ollama.stop()
        self._env.stop()
        reset_settings()
        self._tmp.cleanup()
