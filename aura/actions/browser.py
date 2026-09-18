from __future__ import annotations

from urllib.parse import quote_plus
import webbrowser

from aura.actions.results import ExecutionResult


class BrowserAction:
    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    def open(self, url: str, response: str) -> ExecutionResult:
        if self._dry_run:
            return ExecutionResult(True, f"I would {response.lower()}")
        if not webbrowser.open(url):
            return ExecutionResult(False, "I couldn't open your browser.")
        return ExecutionResult(True, response)

    def search(self, query: str) -> ExecutionResult:
        return self.open(f"https://www.google.com/search?q={quote_plus(query)}", f"Searching the web for {query}.")

    def youtube(self, query: str | None = None) -> ExecutionResult:
        if query:
            return self.open(f"https://www.youtube.com/results?search_query={quote_plus(query)}", f"Searching YouTube for {query}.")
        return self.open("https://www.youtube.com", "Opening YouTube.")
