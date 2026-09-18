from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_AURA_DIR = Path.home() / ".aura"
_CONFIG_FILE = _AURA_DIR / "config.json"

_DEFAULTS: dict[str, Any] = {
    "wake_word_enabled": True,
    "wake_word": "aura",
    "microphone_index": None,
    "tts_voice": "default",
    "avatar_visible": True,
    "avatar_x": None,
    "avatar_y": None,
    "avatar_size": 180,
    "debug_mode": False,
    "theme": "dark",
    "startup_greeting": True,
    "confirm_dangerous_actions": True,
    "ollama_model": "gemma3",
    "openai_model": "gpt-4o-mini",
}


class Settings:
    """Persistent user settings backed by ~/.aura/config.json."""

    def __init__(self) -> None:
        _AURA_DIR.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = dict(_DEFAULTS)
        self._load()

    def _load(self) -> None:
        if _CONFIG_FILE.exists():
            try:
                with _CONFIG_FILE.open(encoding="utf-8") as f:
                    stored = json.load(f)
                self._data.update({k: v for k, v in stored.items() if k in _DEFAULTS})
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("Could not load config: %s", exc)

    def save(self) -> None:
        try:
            tmp = _CONFIG_FILE.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
            tmp.replace(_CONFIG_FILE)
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
