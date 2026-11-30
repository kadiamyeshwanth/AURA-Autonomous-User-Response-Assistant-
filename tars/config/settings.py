from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from tars.config.paths import tars_home

logger = logging.getLogger(__name__)

_DEFAULTS: dict[str, Any] = {
    "wake_word_enabled": True,
    "wake_word": "tars",
    "wake_ack": "Yes?",
    "follow_up_seconds": 5,      # after TARS answers, keep listening this long without the wake word (0 = off)
    "stt_engine": "auto",        # auto | whisper | vosk | google
    "whisper_model": "base.en",
    "microphone_index": None,
    # Brain: providers are tried in order; keys come from environment variables only
    "llm_providers": ["groq", "ollama"],   # any of groq, ollama, openai, gemini, custom
    "groq_model": "openai/gpt-oss-120b",
    # Tried in turn when the primary hits its free-tier limit (each model has its own budget)
    "groq_fallback_models": ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"],
    "local_chat_model": "qwen2.5:7b",      # Ollama model for conversation (pulled with: ollama pull qwen2.5:7b)
    "gemini_model": "gemini-flash-latest",
    "custom_base_url": "",                 # any OpenAI-compatible endpoint (key in TARS_LLM_API_KEY)
    "custom_llm_model": "",
    "memory_enabled": True,                # long-term memory + saved conversation
    # Voice
    "tts_engine": "kokoro",      # kokoro (neural, local) | sapi (Windows voices)
    "kokoro_voice": "am_onyx:0.6,bm_lewis:0.4",  # a fixed blend = TARS's own consistent voice
    "tts_voice": "default",      # SAPI fallback: substring of a Windows voice name
    "tts_rate": -1,              # pace, -10 (slow) .. 10 (fast)
    "voice_pitch": -2,           # pitch shift, -10 (deep) .. 10
    "voice_character": 35,       # 0 = plain voice, 100 = strongly mechanical (TARS-style processing)
    "continuous_conversation": False,      # keep listening after every reply until you go quiet
    "barge_in": True,            # saying the wake word while TARS talks interrupts it
    # Personality dials (also settable by voice: "set humor to 60 percent")
    "humor": 75,
    "sarcasm": 40,
    "honesty": 90,
    "professionalism": 60,
    "response_length": "balanced",  # brief | balanced | detailed
    "formality": "balanced",     # casual | balanced | professional
    # Window and 3D stage
    "window_visible": True,
    "window_geometry": None,     # [x, y, width, height]
    "conversation_panel": True,
    "stage_auto_orbit": True,    # slow cinematic camera drift when idle
    "stage_reflections": True,
    "stage_floor_grid": True,
    "stage_renderer": "auto",    # auto | opengl | software
    "debug_mode": False,
    "startup_greeting": True,
    "confirm_dangerous_actions": True,
    "ollama_model": "gemma3",
    "llm_intent_enabled": True,
    "first_run_done": False,
    "startup_briefing": False,   # speak the daily briefing after the greeting
    "screen_awareness_enabled": True,  # "what's this error?" sends a screenshot to the LOCAL model only
    "safe_mode": False,          # only read-only actions until "exit safe mode"
    "notes_roots": [],           # folders indexed for "search my notes"; or: remember that my notes folder is ...
    "api_enabled": False,        # local HTTP API for scripts / a phone (POST /command)
    "api_bind": "127.0.0.1",     # "0.0.0.0" to allow other devices on the network
    "api_port": 8765,
    "api_token": "",             # generated on first start; send as Authorization: Bearer <token>
    "weather_city": "",          # or say: remember that my city is Hyderabad
    "calendar_ics": "",          # private iCal URL or .ics path; or say: remember that my calendar link is ...
    "project_roots": [],         # extra folders to search for "open my X project"
    "openai_model": "gpt-4o-mini",
}


class Settings:
    """Persistent user settings backed by <tars_home>/config.json."""

    def __init__(self) -> None:
        self._path: Path = tars_home() / "config.json"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = dict(_DEFAULTS)
        self._load()

    def _load(self) -> None:
        if self._path.exists():
            try:
                with self._path.open(encoding="utf-8") as f:
                    stored = json.load(f)
                self._data.update({k: v for k, v in stored.items() if k in _DEFAULTS})
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("Could not load config: %s", exc)
            # The app was called AURA, and its wake word was "aura": follow the rename.
            if str(self._data.get("wake_word", "")).strip().lower() in ("aura", "hey aura"):
                self._data["wake_word"] = "tars"
                self.save()

    def save(self) -> None:
        try:
            tmp = self._path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
            tmp.replace(self._path)
        except OSError as exc:
            logger.error("Could not save config: %s", exc)

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self.save()

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)


# Module-level singleton
_instance: Settings | None = None


def get_settings() -> Settings:
    global _instance
    if _instance is None:
        _instance = Settings()
    return _instance


def reset_settings() -> None:
    """Drop the cached singleton so the next get_settings() re-reads disk.

    Used by tests after pointing TARS_HOME at a temporary directory.
    """
    global _instance
    _instance = None
