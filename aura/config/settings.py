from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from aura.config.paths import aura_home

logger = logging.getLogger(__name__)

_DEFAULTS: dict[str, Any] = {
    "wake_word_enabled": True,
    "wake_word": "aura",
    "wake_ack": "Sir?",
    "follow_up_seconds": 5,      # after AURA answers, keep listening this long without the wake word (0 = off)
    "stt_engine": "auto",        # auto | whisper | vosk | google
    "whisper_model": "base.en",
    "microphone_index": None,
    "tts_voice": "default",      # substring of a Windows voice name, e.g. "zira"
    "tts_rate": 0,               # SAPI rate, -10 (slow) .. 10 (fast)
    "avatar_visible": True,
    "avatar_x": None,
    "avatar_y": None,
    "avatar_size": 180,
    "avatar_style": "live2d",    # "live2d" (anime character) or "orb"
    "avatar_model": "Haru",      # a Live2D sample character: Haru, Hiyori, Mao, Natori
    "avatar_zoom": 2.5,          # bust framing for the character
    "avatar_offset_y": -1.5,
    "debug_mode": False,
    "theme": "dark",
    "startup_greeting": True,
    "confirm_dangerous_actions": True,
    "ollama_model": "gemma3",
    "llm_intent_enabled": True,
    "first_run_done": False,
    "startup_briefing": False,   # speak the daily briefing after the greeting
    "screen_awareness_enabled": True,
    "safe_mode": False,          # only read-only actions until "exit safe mode"
    "notes_roots": [],           # folders indexed for "search my notes"; or: remember that my notes folder is ...
    "api_enabled": False,        # local HTTP API for scripts / a phone (POST /command)
    "api_bind": "127.0.0.1",     # "0.0.0.0" to allow other devices on the network
    "api_port": 8765,
    "api_token": "",             # generated on first start; send as Authorization: Bearer <token>  # "what's this error?" sends a screenshot to the LOCAL model only
    "weather_city": "",          # or say: remember that my city is Hyderabad
    "calendar_ics": "",          # private iCal URL or .ics path; or say: remember that my calendar link is ...
    "project_roots": [],         # extra folders to search for "open my X project"
    "openai_model": "gpt-4o-mini",
}


class Settings:
    """Persistent user settings backed by <aura_home>/config.json."""

    def __init__(self) -> None:
        self._path: Path = aura_home() / "config.json"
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

    Used by tests after pointing AURA_HOME at a temporary directory.
    """
    global _instance
    _instance = None
