"""Turning a displayed reply into something worth hearing, one sentence at a time.

Replies are written for the screen (markdown, code, links) and spoken at
the same time. ``to_speech`` strips what shouldn't be read aloud and expands
what a synthesizer mispronounces; ``SentenceChunker`` cuts a token stream
into speakable sentences so audio can start on the first one while the
model is still writing the rest.
"""
from __future__ import annotations

import re

_ABBREVIATIONS = {
    r"\be\.g\.": "for example", r"\bi\.e\.": "that is", r"\betc\.": "et cetera", r"\bvs\.?": "versus",
    r"\bapprox\.": "approximately", r"\bw/o\b": "without", r"\bw/": "with ",
}
# Technical terms a TTS front end tends to mangle (spoken form).
_PRONOUNCE = {
    "SQL": "sequel", "JSON": "jason", "GUI": "gooey", "YAML": "yamel", "WiFi": "wifi", "Wi-Fi": "wifi",
    "npm": "N P M", "kubectl": "cube control", "nginx": "engine X", "PyTorch": "pie torch", "NumPy": "num pie",
    "macOS": "mac O S", "iOS": "eye O S", "async": "a-sync", "OAuth": "oh auth", "regex": "rej ex",
    "SQLite": "sequel lite", "PostgreSQL": "postgres", "TARS": "tars", "AURA": "aura", "LLM": "L L M",
    "C++": "C plus plus", "C#": "C sharp", ".NET": "dot net", "F#": "F sharp",
}
_UNITS = {"km/h": "kilometres per hour", "km": "kilometres", "kg": "kilograms", "GB": "gigabytes",
          "MB": "megabytes", "TB": "terabytes", "GHz": "gigahertz", "MHz": "megahertz", "ms": "milliseconds",
          "°C": "degrees Celsius", "°F": "degrees Fahrenheit", "%": " percent"}


def to_speech(text: str) -> str:
    """Speakable form of a (partial) markdown reply."""
    t = text
    # Code blocks are for the screen; say so once instead of reading them.
    t = re.sub(r"```.*?(```|$)", " (code on screen) ", t, flags=re.S)
    t = re.sub(r"`([^`]{1,40})`", r"\1", t)             # short inline code: read it
    t = re.sub(r"`[^`]*`", " that code ", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)           # images
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", t)   # links: keep the label
    t = re.sub(r"<?https?://\S+>?", " (link on screen) ", t)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)   # headings
    t = re.sub(r"^\s*[-*+]\s+", "", t, flags=re.M)        # bullets
    t = re.sub(r"^\s*(\d+)[.)]\s+", r"\1. ", t, flags=re.M)
    t = re.sub(r"^\s*>\s?", "", t, flags=re.M)            # quotes
    t = re.sub(r"\|", " ", t)                              # tables
    t = re.sub(r"^[\s:-]{3,}$", "", t, flags=re.M)
    t = re.sub(r"(\*\*|__|\*|_|~~)(?=\S)(.+?)(?<=\S)\1", r"\2", t)   # emphasis
    t = t.replace("*", " ")
    for pattern, spoken in _ABBREVIATIONS.items():
        t = re.sub(pattern, spoken, t, flags=re.I)
    for term, spoken in _PRONOUNCE.items():
        t = re.sub(rf"(?<![\w]){re.escape(term)}(?![\w+#])", spoken, t)
    for unit, spoken in _UNITS.items():
        t = re.sub(rf"(?<=\d)\s?{re.escape(unit)}(?![\w/])", " " + spoken.strip() if unit != "%" else spoken, t)
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)               # 1,000 → 1000
    t = re.sub(r"\s*\(code on screen\)(\s*\(code on screen\))+", " (code on screen)", t)
    t = re.sub(r"\s*\(link on screen\)(\s*\(link on screen\))+", " (link on screen)", t)
    t = t.replace("(code on screen)", "The code is on screen.").replace("(link on screen)", "")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s*\n\s*", " ", t)
    return t.strip()


class SentenceChunker:
    """Feed streamed text; get complete, speakable sentences back.

    Sentences end at . ! ? : or a paragraph break, but not inside a code
    fence, after a common abbreviation, or in a number like 3.14. The first
    chunk may be short (fast first audio); later ones are merged up to a
    comfortable length so the voice doesn't stop-start.
    """

    _ABBR = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|mr|mrs|ms|dr|st|approx|no|fig)\.|\b[A-Z]\.)$", re.I)

    def __init__(self, min_chars: int = 18, target_chars: int = 140) -> None:
        self._buf = ""
        self._in_code = False
        self._first = True
        self.min_chars = min_chars
        self.target_chars = target_chars
        # Kokoro on CPU is ~0.3x real time for short inputs but ~0.65x for long ones (attention
        # cost grows with length), so pieces stay short (<= ~110 chars), starting smaller still
        # so the first audio comes quickly. Measured: no gaps after the first piece.
        self._max_piece = 70.0

    def feed(self, text: str) -> list[str]:
        self._buf += text
        out: list[str] = []
        while True:
            cut = self._find_boundary()
            if cut is None:
                break
            piece, self._buf = self._buf[:cut], self._buf[cut:]
            spoken = to_speech(piece)
            if spoken:
                out.append(spoken)
                self._first = False
        return self._merge(out)

    def _find_boundary(self) -> int | None:
        buf = self._buf
        i = 0
        while i < len(buf):
            if buf.startswith("```", i):
                end = buf.find("```", i + 3)
                if end == -1:
                    self._in_code = True
                    return None if i else None
                self._in_code = False
                i = end + 3
                continue
            ch = buf[i]
            if ch == "\n" and buf.startswith("\n\n", i) and i >= self.min_chars:
                return i + 2
            if ch in ".!?:" and i + 1 < len(buf) and buf[i + 1] in " \n\"')":
                head = buf[: i + 1]
                if ch == "." and (self._ABBR.search(head) or re.search(r"\d\.$", head) and i + 1 < len(buf) and buf[i + 1:i + 2].isdigit()):
                    i += 1
                    continue
                if ch == ":" and buf[i + 1] != "\n":
                    i += 1
                    continue
                limit = self.min_chars if self._first else self.min_chars * 2
                if len(head.strip()) >= limit:
                    return i + 1
            i += 1
        return None

    def _merge(self, pieces: list[str]) -> list[str]:
        merged: list[str] = []
        for piece in pieces:
            if merged and len(merged[-1]) + len(piece) < min(self.target_chars, self._max_piece) \
                    and not merged[-1].endswith("screen."):
                merged[-1] += " " + piece
            else:
                merged.append(piece)
        out: list[str] = []
        for piece in merged:
            for part in split_long(piece, int(self._max_piece)):
                out.append(part)
                self._max_piece = min(110.0, max(self._max_piece, len(part)) * 1.3)
        return out

    def flush(self) -> list[str]:
        piece, self._buf = self._buf, ""
        if self._in_code:
            piece += "\n```"
            self._in_code = False
        spoken = to_speech(piece)
        return self._merge([spoken]) if spoken else []


def split_long(sentence: str, limit: int) -> list[str]:
    """Split a long sentence at clause boundaries (, ; : —) into pieces of at most ~limit chars."""
    if len(sentence) <= limit:
        return [sentence]
    parts: list[str] = []
    rest = sentence
    while len(rest) > limit:
        window = rest[:limit]
        cut = max(window.rfind(", "), window.rfind("; "), window.rfind(": "), window.rfind(" - "), window.rfind(" — "))
        if cut < limit * 0.4:                    # no good clause break: cut at a word boundary
            cut = window.rfind(" ")
            if cut < limit * 0.4:
                break
        parts.append(rest[:cut + 1].strip())
        rest = rest[cut + 1:].strip()
    if rest:
        parts.append(rest)
    return parts
