from __future__ import annotations

import re
import subprocess
from pathlib import Path

from tars.actions.browser import BrowserAction
from tars.actions.results import ExecutionResult


class GitHubAction:
    """GitHub without a token: open the right page for the current project.

    "open this repo on github", "open my pull requests", "open the issues" —
    the repository slug comes from the project's ``origin`` remote (https or
    ssh). Account-wide pages (github.com/pulls, /issues/assigned) need no
    repository at all.
    """

    _REMOTE = re.compile(r"(?:https?://github\.com/|git@github\.com:|ssh://git@github\.com/)(?P<slug>[^/\s]+/[^/\s]+?)(?:\.git)?/?$", re.I)

    def __init__(self, browser: BrowserAction) -> None:
        self._browser = browser

    @classmethod
    def slug_from_remote(cls, remote_url: str) -> str | None:
        match = cls._REMOTE.match(remote_url.strip())
        return match.group("slug") if match else None

    def slug(self, repo: Path | None) -> str | None:
        if repo is None:
            return None
        try:
            result = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(repo),
                                    capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return self.slug_from_remote(result.stdout) if result.returncode == 0 else None

    def open_repo(self, repo: Path | None, page: str = "") -> ExecutionResult:
        slug = self.slug(repo)
        if slug is None:
            return ExecutionResult(False, "The current project doesn't have a GitHub remote. Open a project first, or say 'open GitHub'.")
        suffix = f"/{page}" if page else ""
        what = {"": "the repository", "pulls": "its pull requests", "issues": "its issues", "actions": "its workflow runs"}.get(page, page)
        return self._browser.open(f"https://github.com/{slug}{suffix}", f"Opening {what} for {slug} on GitHub.",
                                  planned=f"open {what} for {slug} on GitHub")

    def open_my(self, page: str) -> ExecutionResult:
        url, what = {
            "pulls": ("https://github.com/pulls", "your pull requests"),
            "issues": ("https://github.com/issues/assigned", "the issues assigned to you"),
            "notifications": ("https://github.com/notifications", "your GitHub notifications"),
        }[page]
        return self._browser.open(url, f"Opening {what}.", planned=f"open {what}")
