"""A local index over the user's own notes and code, and grounded answers from it.

No embedding model is needed: chunks are ranked with BM25 (a term-frequency
scheme that works well for "find the note where I wrote about X"). The
local chat model then answers a question from the top passages, quoting
what it used. Everything stays on the machine.
"""
from __future__ import annotations

import logging
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from aura.actions.results import ExecutionResult
from aura.conversation.ollama import OllamaClient

logger = logging.getLogger(__name__)

TEXT_SUFFIXES = frozenset({
    ".txt", ".md", ".markdown", ".rst", ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".c", ".h", ".cpp",
    ".cs", ".go", ".rs", ".rb", ".sh", ".ps1", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".csv",
    ".html", ".css", ".sql", ".tex", ".org",
})
_SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".idea", ".vscode"})
_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


@dataclass
class Chunk:
    path: Path
    start_line: int
    text: str
    terms: Counter = field(default_factory=Counter, repr=False)
    length: int = 0


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class KnowledgeIndex:
    """BM25 over line-chunked text files under one or more roots."""

    CHUNK_LINES = 30
    OVERLAP_LINES = 6
    MAX_FILE_BYTES = 2_000_000
    MAX_FILES = 5_000

    def __init__(self, roots: list[Path]) -> None:
        self.roots = [Path(r).expanduser() for r in roots]
        self._chunks: list[Chunk] = []
        self._df: Counter = Counter()
        self._avg_len = 1.0
        self._built_at = 0.0
        self._signature: tuple = ()

    # ------------------------------------------------------------------ #
    # Building                                                             #
    # ------------------------------------------------------------------ #

    def _files(self) -> list[Path]:
        found: list[Path] = []
        for root in self.roots:
            if root.is_file():
                found.append(root)
                continue
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                if any(part in _SKIP_DIRS for part in path.parts):
                    continue
                if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES:
                    try:
                        if path.stat().st_size <= self.MAX_FILE_BYTES:
                            found.append(path)
                    except OSError:
                        continue
                if len(found) >= self.MAX_FILES:
                    return found
        return found

    def _current_signature(self, files: list[Path]) -> tuple:
        stamps = []
        for path in files:
            try:
                stamps.append((str(path), path.stat().st_mtime_ns))
            except OSError:
                continue
        return tuple(stamps)

    def refresh(self, force: bool = False) -> int:
        """Rebuild if any file changed. Returns the number of chunks indexed."""
        files = self._files()
        signature = self._current_signature(files)
        if not force and signature == self._signature and self._chunks:
            return len(self._chunks)
        chunks: list[Chunk] = []
        for path in files:
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            step = max(1, self.CHUNK_LINES - self.OVERLAP_LINES)
            for start in range(0, max(1, len(lines)), step):
                text = "\n".join(lines[start:start + self.CHUNK_LINES]).strip()
                if not text:
                    continue
                terms = Counter(tokenize(text))
                chunks.append(Chunk(path, start + 1, text, terms, sum(terms.values())))
                if start + self.CHUNK_LINES >= len(lines):
                    break
        self._chunks = chunks
        self._df = Counter()
        for chunk in chunks:
            self._df.update(chunk.terms.keys())
        self._avg_len = (sum(c.length for c in chunks) / len(chunks)) if chunks else 1.0
        self._signature = signature
        self._built_at = time.time()
        logger.info("Knowledge index: %d chunks from %d files", len(chunks), len(files))
        return len(chunks)

    @property
    def size(self) -> int:
        return len(self._chunks)

    # ------------------------------------------------------------------ #
    # Searching                                                            #
    # ------------------------------------------------------------------ #

    def search(self, query: str, limit: int = 5, *, k1: float = 1.5, b: float = 0.75) -> list[Hit]:
        self.refresh()
        terms = tokenize(query)
        if not terms or not self._chunks:
            return []
        n = len(self._chunks)
        scored: list[Hit] = []
        for chunk in self._chunks:
            score = 0.0
            for term in terms:
                tf = chunk.terms.get(term)
                if not tf:
                    continue
                idf = math.log(1 + (n - self._df[term] + 0.5) / (self._df[term] + 0.5))
                score += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * chunk.length / self._avg_len))
            if score > 0:
                scored.append(Hit(chunk, score))
        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:limit]


class KnowledgeAction:
    """Voice-facing search and question answering over the index."""

    _SYSTEM = (
        "You answer the user's question using ONLY the passages provided, which come from their own files. "
        "Be brief (two to four sentences). If the passages don't contain the answer, say so plainly. "
        "Mention which file the answer came from."
    )

    def __init__(self, roots_provider, client: OllamaClient | None = None) -> None:
        self._roots_provider = roots_provider  # callable → list[Path]; roots can change (memory/settings)
        self._client = client or OllamaClient()
        self._index: KnowledgeIndex | None = None

    def _get_index(self) -> KnowledgeIndex | None:
        roots = [Path(r) for r in self._roots_provider() if r]
        roots = [r for r in roots if r.exists()]
        if not roots:
            return None
        if self._index is None or [str(r) for r in self._index.roots] != [str(r) for r in roots]:
            self._index = KnowledgeIndex(roots)
        return self._index

    @staticmethod
    def _needs_roots() -> ExecutionResult:
        return ExecutionResult(
            False,
            "I don't know where your notes are yet. Say: remember that my notes folder is [path].",
        )

    def search(self, query: str) -> ExecutionResult:
        index = self._get_index()
        if index is None:
            return self._needs_roots()
        hits = index.search(query, limit=3)
        if not hits:
            return ExecutionResult(False, f"I couldn't find anything about '{query}' in your notes.")
        parts = []
        for hit in hits:
            snippet = " ".join(hit.chunk.text.split())[:160]
            parts.append(f"{hit.chunk.path.name} line {hit.chunk.start_line}: {snippet}")
        return ExecutionResult(True, f"Found {len(hits)} match{'es' if len(hits) != 1 else ''}: " + " | ".join(parts),
                               path=str(hits[0].chunk.path))

    def ask(self, question: str) -> ExecutionResult:
        index = self._get_index()
        if index is None:
            return self._needs_roots()
        hits = index.search(question, limit=4)
        if not hits:
            return ExecutionResult(False, f"Nothing in your notes seems to cover '{question}'.")
        if not self._client.available():
            return self.search(question)  # still useful without the model
        passages = "\n\n".join(
            f"[{hit.chunk.path.name}, line {hit.chunk.start_line}]\n{hit.chunk.text[:1500]}" for hit in hits
        )
        messages = [
            {"role": "system", "content": self._SYSTEM},
            {"role": "user", "content": f"Passages:\n{passages}\n\nQuestion: {question}"},
        ]
        answer = self._client.chat(messages, temperature=0, timeout=90)
        if not answer:
            return self.search(question)
        return ExecutionResult(True, answer.strip(), path=str(hits[0].chunk.path))
