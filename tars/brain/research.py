"""Web research for the model: search (DuckDuckGo, no key) and page reading.

``search`` returns titles, URLs and snippets; ``news`` the same for recent
articles; ``fetch`` downloads one page and extracts its readable text. Page
fetches refuse private and loopback addresses, so a prompt can't steer the
model into probing the local network (or TARS's own API).
"""
from __future__ import annotations

import ipaddress
import logging
import re
import socket
from urllib.parse import urlparse
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
_TIMELIMIT = {"day": "d", "week": "w", "month": "m", "year": "y"}


class ResearchError(Exception):
    pass


def search(query: str, max_results: int = 6, recency: str = "any") -> list[dict]:
    try:
        from ddgs import DDGS
    except ImportError as exc:
        raise ResearchError("Web search isn't installed (pip install ddgs).") from exc
    # Individual engines come and go (measured: some return nothing for valid queries),
    # so try a few before giving up.
    last: Exception | None = None
    for backend in ("auto", "yahoo", "google"):
        try:
            hits = DDGS(timeout=10).text(query, max_results=max_results, timelimit=_TIMELIMIT.get(recency),
                                         backend=backend)
        except Exception as exc:
            last = exc
            logger.info("Search backend %s failed: %s", backend, str(exc)[:80])
            continue
        if hits:
            return [{"title": h.get("title", ""), "url": h.get("href", ""), "snippet": h.get("body", "")} for h in hits]
    if last is not None and "no results" not in str(last).lower():
        raise ResearchError(f"Search failed: {type(last).__name__}")
    return []


def news(query: str, max_results: int = 6, recency: str = "week") -> list[dict]:
    try:
        from ddgs import DDGS
    except ImportError as exc:
        raise ResearchError("Web search isn't installed (pip install ddgs).") from exc
    try:
        hits = DDGS(timeout=10).news(query, max_results=max_results, timelimit=_TIMELIMIT.get(recency, "w"))
    except Exception as exc:
        raise ResearchError(f"News search failed: {type(exc).__name__}") from exc
    return [{"title": h.get("title", ""), "url": h.get("url", ""), "snippet": h.get("body", ""),
             "date": h.get("date", ""), "source": h.get("source", "")} for h in hits or []]


def _public(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ResearchError("Only http(s) web pages can be read.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ResearchError(f"Can't resolve {parsed.hostname}.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ResearchError("That address is on a private network; I only read public web pages.")


def fetch(url: str, max_chars: int = 9000) -> dict:
    _public(url)
    request = Request(url, headers={"User-Agent": _UA, "Accept": "text/html,application/xhtml+xml,text/plain"})
    try:
        with urlopen(request, timeout=12) as response:
            ctype = response.headers.get("Content-Type", "")
            final = response.geturl()
            _public(final)                                  # no redirect into the LAN either
            raw = response.read(2_000_000)
    except ResearchError:
        raise
    except Exception as exc:
        raise ResearchError(f"Couldn't open the page ({type(exc).__name__}).") from exc
    charset = re.search(r"charset=([\w-]+)", ctype)
    html = raw.decode(charset.group(1) if charset else "utf-8", errors="replace")
    if "html" not in ctype and "<html" not in html[:2000].lower():
        return {"url": final, "title": "", "text": html[:max_chars]}
    title, text = extract_text(html)
    return {"url": final, "title": title, "text": text[:max_chars], "truncated": len(text) > max_chars}


def extract_text(html: str) -> tuple[str, str]:
    """Title and main readable text of an HTML page."""
    try:
        import lxml.html

        doc = lxml.html.fromstring(html)
        for bad in doc.xpath("//script|//style|//noscript|//nav|//footer|//header|//aside|//form|//svg|//iframe"):
            bad.drop_tree()
        title = (doc.findtext(".//title") or "").strip()
        main = doc.xpath("//article") or doc.xpath("//main") or [doc.body if doc.body is not None else doc]
        blocks = []
        for el in main[0].iter("h1", "h2", "h3", "p", "li", "pre", "td"):
            line = " ".join(el.text_content().split())
            if len(line) > 25 or el.tag in ("h1", "h2", "h3"):
                blocks.append(line)
        text = "\n".join(dict.fromkeys(blocks))       # drop repeated boilerplate lines
        if len(text) < 200:
            text = " ".join(main[0].text_content().split())
        return title, text
    except Exception:
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        title = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        return (title.group(1).strip() if title else ""), " ".join(text.split())
