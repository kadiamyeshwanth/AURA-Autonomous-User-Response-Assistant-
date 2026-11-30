"""A small HTTP API so scripts and a phone on the same Wi-Fi can drive TARS.

    POST /command   {"text": "open chrome", "speak": true}   → the assistant's response
    GET  /status                                            → state, version, safe mode
    GET  /health                                            → 200 when up

Every request needs ``Authorization: Bearer <token>``; the token is created
on first start and stored in the settings (``api_token``). The server binds
to 127.0.0.1 unless ``api_bind`` says otherwise, so exposing it to the LAN
is a deliberate choice. Commands run one at a time through the same
Assistant - same policy, confirmations and safe mode - and a pending
confirmation can be answered with a following "yes"/"no" request.
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tars import __version__
from tars.config.settings import get_settings

logger = logging.getLogger(__name__)


class ApiServer:
    def __init__(self, assistant, *, speak: Callable[[str], None] | None = None,
                 host: str | None = None, port: int | None = None, brain=None) -> None:
        settings = get_settings()
        self.assistant = assistant
        self.brain = brain              # same intelligence as voice and text when present
        self.speak = speak
        self.host = host or str(settings.get("api_bind", "127.0.0.1"))
        self.port = int(port or settings.get("api_port", 8765))
        token = settings.get("api_token") or ""
        if not token:
            token = secrets.token_urlsafe(24)
            settings.set("api_token", token)
        self.token = token
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ #

    def start(self) -> bool:
        api = self

        class Handler(BaseHTTPRequestHandler):
            server_version = f"TARS/{__version__}"

            def log_message(self, fmt, *args):  # route through logging, quietly
                logger.debug("api: " + fmt, *args)

            def _send(self, code: int, payload: dict) -> None:
                body = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _authorised(self) -> bool:
                header = self.headers.get("Authorization", "")
                return header.startswith("Bearer ") and secrets.compare_digest(header[7:].strip(), api.token)

            def do_GET(self):
                if self.path == "/health":
                    return self._send(200, {"ok": True})
                if not self._authorised():
                    return self._send(401, {"error": "missing or invalid token"})
                if self.path == "/status":
                    return self._send(200, api.status())
                self._send(404, {"error": "not found"})

            def do_POST(self):
                # Read the body before any reply. Answering early and closing with unread data
                # makes Windows reset the connection, so the client sees "connection aborted"
                # instead of the 401/404 (this was the intermittent API test failure).
                try:
                    length = max(0, int(self.headers.get("Content-Length", "0") or 0))
                except ValueError:
                    length = 0
                if length > 10_000:
                    self.close_connection = True
                    if length <= 1_000_000:
                        self.rfile.read(length)
                    return self._send(413, {"error": "request too large"})
                raw = self.rfile.read(length) if length else b""
                if not self._authorised():
                    return self._send(401, {"error": "missing or invalid token"})
                if self.path != "/command":
                    return self._send(404, {"error": "not found"})
                try:
                    data = json.loads(raw or b"{}")
                    text = str(data.get("text", "")).strip()
                except (ValueError, AttributeError):
                    return self._send(400, {"error": "body must be JSON with a text field"})
                if not text:
                    return self._send(400, {"error": "text is required"})
                self._send(200, api.command(text, speak=bool(data.get("speak", False))))

        try:
            self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        except OSError as exc:
            logger.warning("API server could not bind %s:%s: %s", self.host, self.port, exc)
            return False
        self._thread = threading.Thread(target=self._server.serve_forever, name="tars-api", daemon=True)
        self._thread.start()
        logger.info("API listening on http://%s:%s (token in config.json)", self.host, self.port)
        return True

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    # ------------------------------------------------------------------ #

    def status(self) -> dict:
        return {
            "version": __version__,
            "state": self.assistant.state.current.value,
            "safe_mode": self.assistant.safe_mode,
            "pending_confirmation": self.assistant._pending_intent is not None,
        }

    def command(self, text: str, *, speak: bool = False) -> dict:
        with self._lock:  # one command at a time, like a single voice
            if self.brain is not None:
                turn = self.brain.respond(text)
                response, success, confirm = turn.text, turn.ok, turn.needs_confirmation
                extra = {"source": turn.source, "provider": turn.provider, "model": turn.model,
                         "seconds": turn.total_s}
            else:
                result = self.assistant.handle(text)
                response, success, confirm = result.response, result.success, result.requires_confirmation
                extra = {}
        if speak and self.speak:
            self.speak(response)
        return {
            "text": text,
            "response": response,
            "success": success,
            "requires_confirmation": confirm,
            "state": self.assistant.state.current.value,
            **extra,
        }
