"""LLM providers: one streaming, tool-calling interface over OpenAI-compatible APIs.

Groq, Ollama, OpenAI, Gemini (its OpenAI-compatible endpoint) and any other
compatible server (``custom``) all speak the same Chat Completions protocol,
so one implementation covers them; a preset only fixes the base URL, the
environment variable holding the key and the default model.

``ProviderManager`` walks the configured order (``llm_providers``), skips
providers that are unconfigured or cooling down after an error, and falls
back to the next one when a request fails before any text was produced.
Errors are classified so the user hears *why* ("the Groq key was rejected")
instead of a silent canned answer. Keys are read from the environment only
and never logged.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from aura.config.settings import get_settings

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Stream events                                                                 #
# --------------------------------------------------------------------------- #

@dataclass
class TextDelta:
    text: str


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""


@dataclass
class StreamEnd:
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str | None = None


class ProviderError(Exception):
    """A classified provider failure. ``kind`` drives cooldown and wording."""

    COOLDOWN = {"auth": 3600.0, "quota": 900.0, "rate_limit": 30.0, "network": 15.0, "timeout": 10.0,
                "model": 3600.0, "server": 20.0, "bad_request": 0.0, "unconfigured": 0.0, "empty": 0.0}

    def __init__(self, provider: str, kind: str, detail: str = "") -> None:
        self.provider = provider
        self.kind = kind
        self.detail = detail
        super().__init__(f"{provider}: {kind} {detail}".strip())

    def explain(self) -> str:
        name = PRESETS.get(self.provider, {}).get("label", self.provider)
        env = PRESETS.get(self.provider, {}).get("key_env")
        return {
            "unconfigured": f"{name} has no API key (set {env})." if env else f"{name} isn't configured.",
            "auth": f"{name} rejected the API key.",
            "quota": f"{name} says the account is out of credit or quota.",
            "rate_limit": f"{name} is rate-limiting requests.",
            "network": f"{name} can't be reached.",
            "timeout": f"{name} timed out.",
            "model": f"{name} doesn't have the model '{self.detail}'.",
            "server": f"{name} had a server error.",
            "bad_request": f"{name} rejected the request ({self.detail[:120]}).",
            "empty": f"{name} returned an empty reply.",
        }.get(self.kind, f"{name} failed: {self.kind}.")


# --------------------------------------------------------------------------- #
# Presets                                                                       #
# --------------------------------------------------------------------------- #

PRESETS: dict[str, dict[str, Any]] = {
    "groq": {"label": "Groq", "base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY",
             "model_setting": "groq_model", "default_model": "openai/gpt-oss-120b", "timeout": 30.0},
    "ollama": {"label": "Ollama (local)", "base_url": "http://localhost:11434/v1", "key_env": None,
               "model_setting": "local_chat_model", "default_model": "qwen2.5:7b", "timeout": 60.0},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "key_env": "OPENAI_API_KEY",
               "model_setting": "openai_model", "default_model": "gpt-4o-mini", "timeout": 30.0},
    "gemini": {"label": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
               "key_env": "GEMINI_API_KEY", "model_setting": "gemini_model", "default_model": "gemini-flash-latest",
               "timeout": 30.0},
    "custom": {"label": "Custom endpoint", "base_url": None, "key_env": "AURA_LLM_API_KEY",
               "model_setting": "custom_llm_model", "default_model": "", "timeout": 60.0},
}


class Provider:
    """One OpenAI-compatible chat endpoint."""

    def __init__(self, name: str, settings=None) -> None:
        preset = PRESETS[name]
        s = settings or get_settings()
        self.name = name
        self.label = preset["label"]
        self.base_url = (os.getenv(f"AURA_{name.upper()}_BASE_URL") or s.get(f"{name}_base_url")
                         or preset["base_url"] or "").rstrip("/")
        if name == "ollama" and os.getenv("AURA_OLLAMA_HOST"):
            self.base_url = os.getenv("AURA_OLLAMA_HOST", "").rstrip("/") + "/v1"
        self.key_env = preset["key_env"]
        self.model = str(s.get(preset["model_setting"]) or preset["default_model"])
        self.timeout = float(preset["timeout"])
        self.local = name == "ollama"
        self._client = None
        self._lock = threading.Lock()

    # ---- configuration ------------------------------------------------------

    @property
    def api_key(self) -> str | None:
        if self.key_env is None:
            return "ollama"            # the local server ignores it, the SDK wants one
        return os.getenv(self.key_env) or None

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model and self.api_key)

    def reachable(self) -> bool:
        """Cheap check for local servers (a TCP connect); cloud is assumed reachable."""
        if not self.local:
            return True
        parsed = urlparse(self.base_url)
        try:
            with socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 11434), timeout=0.3):
                return True
        except OSError:
            return False

    def client(self):
        with self._lock:
            if self._client is None:
                from openai import OpenAI

                # One client per provider: its HTTP connection pool is reused across turns.
                self._client = OpenAI(api_key=self.api_key, base_url=self.base_url,
                                      timeout=self.timeout, max_retries=0)
            return self._client

    # ---- requests -----------------------------------------------------------

    def stream(self, messages: list[dict], tools: list[dict] | None = None, *, temperature: float = 0.7,
               max_tokens: int | None = None, cancel: threading.Event | None = None) -> Iterator[TextDelta | StreamEnd]:
        if not self.configured:
            raise ProviderError(self.name, "unconfigured")
        if not self.reachable():
            raise ProviderError(self.name, "network", "not running")
        kwargs: dict[str, Any] = {"model": self.model, "messages": messages, "stream": True,
                                  "temperature": temperature}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        if "gpt-oss" in self.model:
            kwargs["extra_body"] = {"reasoning_effort": "low"}   # keep time-to-first-word low for voice
        try:
            response = self.client().chat.completions.create(**kwargs)
        except Exception as exc:
            raise self._classify(exc) from exc

        calls: dict[int, dict[str, str]] = {}
        finish = None
        try:
            for chunk in response:
                if cancel is not None and cancel.is_set():
                    response.close()
                    return
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                delta = choice.delta
                if delta is not None:
                    if delta.content:
                        yield TextDelta(delta.content)
                    for tc in delta.tool_calls or []:
                        slot = calls.setdefault(tc.index or 0, {"id": "", "name": "", "args": ""})
                        if tc.id:
                            slot["id"] = tc.id
                        if tc.function is not None:
                            if tc.function.name:
                                slot["name"] += tc.function.name
                            if tc.function.arguments:
                                slot["args"] += tc.function.arguments
                if choice.finish_reason:
                    finish = choice.finish_reason
        except ProviderError:
            raise
        except Exception as exc:
            raise self._classify(exc) from exc

        tool_calls = []
        for index in sorted(calls):
            slot = calls[index]
            if not slot["name"]:
                continue
            try:
                args = json.loads(slot["args"]) if slot["args"].strip() else {}
                if not isinstance(args, dict):
                    args = {"value": args}
            except json.JSONDecodeError:
                args = {"_invalid_json": slot["args"][:500]}
            tool_calls.append(ToolCall(slot["id"] or f"call_{index}", slot["name"], args, slot["args"]))
        yield StreamEnd(tool_calls, finish)

    def complete(self, messages: list[dict], *, temperature: float = 0.3, max_tokens: int = 400) -> str:
        """Non-streaming helper (summaries)."""
        text = []
        for event in self.stream(messages, None, temperature=temperature, max_tokens=max_tokens):
            if isinstance(event, TextDelta):
                text.append(event.text)
        return "".join(text).strip()

    def list_models(self) -> list[str]:
        if not self.configured:
            raise ProviderError(self.name, "unconfigured")
        try:
            return sorted(m.id for m in self.client().models.list().data)
        except Exception as exc:
            raise self._classify(exc) from exc

    def _classify(self, exc: Exception) -> ProviderError:
        import openai

        name = type(exc).__name__
        body = getattr(exc, "body", None)
        code = ""
        if isinstance(body, dict):
            code = str(body.get("code") or (body.get("error") or {}).get("code") or "")
        message = str(getattr(exc, "message", "") or exc)[:300]
        if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
            kind = "auth"
        elif isinstance(exc, openai.RateLimitError):
            kind = "quota" if any(k in (code + message) for k in ("quota", "credit", "billing")) else "rate_limit"
        elif isinstance(exc, openai.APITimeoutError):
            kind = "timeout"
        elif isinstance(exc, openai.APIConnectionError):
            kind = "network"
        elif isinstance(exc, openai.NotFoundError):
            kind = "model"
            message = self.model
        elif isinstance(exc, openai.BadRequestError):
            kind = "model" if "model" in message.lower() and "not" in message.lower() else "bad_request"
            if kind == "model":
                message = self.model
        elif isinstance(exc, openai.InternalServerError):
            kind = "server"
        else:
            kind = "server"
        logger.warning("LLM %s failed: %s (%s) %s", self.name, kind, name, code)
        return ProviderError(self.name, kind, message)


class OllamaProvider(Provider):
    """Local Ollama through its native API.

    The OpenAI-compatible endpoint can't set the context window (Ollama's
    default 4096 tokens is mostly used up by AURA's prompt and tool schemas,
    and overflow is silently truncated) or keep the model loaded; the native
    ``/api/chat`` can. ``warm_up`` loads the model at startup so the first
    question doesn't pay a cold load.
    """

    NUM_CTX = 8192
    KEEP_ALIVE = "10m"

    @property
    def root(self) -> str:
        return self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url

    def _post(self, path: str, body: dict, timeout: float):
        from urllib.request import Request, urlopen

        request = Request(self.root + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        return urlopen(request, timeout=timeout)

    def warm_up(self) -> bool:
        if not self.reachable():
            return False
        try:
            with self._post("/api/generate", {"model": self.model, "prompt": "", "keep_alive": self.KEEP_ALIVE,
                                              "options": {"num_ctx": self.NUM_CTX}}, 180) as response:
                response.read()
            logger.info("Local model %s loaded", self.model)
            return True
        except Exception as exc:
            logger.warning("Couldn't preload %s: %s", self.model, exc)
            return False

    @staticmethod
    def _native_messages(messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            n = {"role": m["role"], "content": m.get("content") or ""}
            if m.get("tool_calls"):
                n["tool_calls"] = [{"function": {"name": c["function"]["name"],
                                                 "arguments": _loads(c["function"].get("arguments") or "{}")}}
                                   for c in m["tool_calls"]]
            out.append(n)
        return out

    def stream(self, messages: list[dict], tools: list[dict] | None = None, *, temperature: float = 0.7,
               max_tokens: int | None = None, cancel: threading.Event | None = None) -> Iterator[TextDelta | StreamEnd]:
        from urllib.error import HTTPError, URLError

        if not self.reachable():
            raise ProviderError(self.name, "network", "not running")
        body: dict[str, Any] = {"model": self.model, "messages": self._native_messages(messages), "stream": True,
                                "keep_alive": self.KEEP_ALIVE,
                                "options": {"temperature": temperature, "num_ctx": self.NUM_CTX}}
        if tools:
            body["tools"] = tools
        if max_tokens:
            body["options"]["num_predict"] = max_tokens
        try:
            response = self._post("/api/chat", body, self.timeout)
        except HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            raise ProviderError(self.name, "model" if exc.code == 404 else "bad_request",
                                self.model if exc.code == 404 else detail) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderError(self.name, "timeout" if isinstance(exc, TimeoutError) else "network", str(exc)) from exc

        calls: list[ToolCall] = []
        finish = None
        try:
            with response:
                for line in response:
                    if cancel is not None and cancel.is_set():
                        return
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if data.get("error"):
                        raise ProviderError(self.name, "server", str(data["error"])[:200])
                    message = data.get("message") or {}
                    if message.get("content"):
                        yield TextDelta(message["content"])
                    for i, call in enumerate(message.get("tool_calls") or []):
                        fn = call.get("function") or {}
                        args = fn.get("arguments") or {}
                        if isinstance(args, str):
                            args = _loads(args)
                        calls.append(ToolCall(f"call_{len(calls)}_{i}", fn.get("name", ""), args, json.dumps(args)))
                    if data.get("done"):
                        finish = data.get("done_reason")
        except ProviderError:
            raise
        except (TimeoutError, OSError) as exc:
            raise ProviderError(self.name, "timeout", str(exc)) from exc
        except json.JSONDecodeError as exc:
            raise ProviderError(self.name, "server", "malformed stream") from exc
        yield StreamEnd([c for c in calls if c.name], finish)

    def list_models(self) -> list[str]:
        from urllib.request import urlopen

        try:
            with urlopen(self.root + "/api/tags", timeout=3) as response:
                return sorted(m["name"] for m in json.loads(response.read()).get("models", []))
        except Exception as exc:
            raise ProviderError(self.name, "network", str(exc)) from exc


def _loads(text: str) -> dict:
    try:
        value = json.loads(text) if text.strip() else {}
        return value if isinstance(value, dict) else {"value": value}
    except json.JSONDecodeError:
        return {"_invalid_json": text[:500]}


def make_provider(name: str, settings=None) -> Provider:
    return OllamaProvider(name, settings) if name == "ollama" else Provider(name, settings)


class ProviderManager:
    """Ordered providers with cooldowns and fallback."""

    def __init__(self, settings=None) -> None:
        self.settings = settings or get_settings()
        self._cooldown: dict[str, float] = {}
        self._errors: dict[str, ProviderError] = {}
        self._providers: dict[str, Provider] = {}
        self.last_used: Provider | None = None

    def order(self) -> list[str]:
        names = self.settings.get("llm_providers") or ["groq", "ollama"]
        return [n for n in names if n in PRESETS]

    def provider(self, name: str) -> Provider:
        p = self._providers.get(name)
        fresh = make_provider(name, self.settings)
        # Rebuild when the model, URL or key changed (settings edited live).
        if p is None or (p.model, p.base_url, p.api_key) != (fresh.model, fresh.base_url, fresh.api_key):
            self._providers[name] = p = fresh
            self._cooldown.pop(name, None)
        return p

    def available(self) -> list[Provider]:
        now = time.monotonic()
        result = []
        for name in self.order():
            p = self.provider(name)
            if not p.configured:
                self._errors[name] = ProviderError(name, "unconfigured")
                continue
            if self._cooldown.get(name, 0) > now:
                continue
            result.append(p)
        return result

    def fail(self, error: ProviderError) -> None:
        self._errors[error.provider] = error
        if PRESETS.get(error.provider, {}).get("key_env", "x") is None and error.kind != "model":
            # The local server: if it isn't running, reachable() says so cheaply on every turn;
            # a slow or failed generation must not lock AURA out of its only brain (measured: one
            # 120 s stall turned the next six questions into instant "offline" replies).
            return
        seconds = ProviderError.COOLDOWN.get(error.kind, 15.0)
        if seconds:
            self._cooldown[error.provider] = time.monotonic() + seconds

    def succeed(self, provider: Provider) -> None:
        self._errors.pop(provider.name, None)
        self._cooldown.pop(provider.name, None)
        self.last_used = provider

    def explain_unavailable(self) -> str:
        reasons = []
        for name in self.order():
            p = self.provider(name)
            err = self._errors.get(name)
            if not p.configured:
                err = ProviderError(name, "unconfigured")
            elif p.local and not p.reachable():
                err = ProviderError(name, "network")
            if err:
                reasons.append(err.explain())
        return " ".join(reasons) or "No language model is configured."

    def status(self) -> list[dict[str, Any]]:
        out = []
        for name in self.order():
            p = self.provider(name)
            err = self._errors.get(name)
            out.append({"name": name, "label": p.label, "model": p.model, "configured": p.configured,
                        "cooling": self._cooldown.get(name, 0) > time.monotonic(),
                        "error": err.explain() if err else None})
        return out
