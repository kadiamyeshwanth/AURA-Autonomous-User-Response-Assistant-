"""Tools the model can call, and the rules around them.

Every tool declares a JSON schema and returns a ``ToolResult``. Anything
that changes the machine in a way that is hard to undo comes back as
``needs_confirmation`` with a deferred action instead of running: the
brain asks the user and runs it only on an explicit yes.

* ``computer`` hands a plain-English command to AURA's existing command
  system (apps, windows, media, timers, reminders, folders, git, ...), so
  that system's parser, safety policy and confirmations apply unchanged.
* Files: ``find_files``, ``list_folder``, ``read_file`` (read-only), and
  ``write_file`` (new files in your folders run; overwrites and anything
  outside them ask first).
* ``run_command``: read-only commands from an allowlist run directly;
  anything else asks first; destructive patterns are refused outright.
* ``system_status``, ``web_search``, ``read_webpage``, ``remember``,
  ``forget``, ``list_memories``.
"""
from __future__ import annotations

import fnmatch
import json
import logging
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aura.brain import research
from aura.config.settings import get_settings

logger = logging.getLogger(__name__)

MAX_RESULT_CHARS = 9000


@dataclass
class ToolResult:
    ok: bool
    content: str                         # what the model reads
    summary: str = ""                    # one line for the UI
    needs_confirmation: str | None = None
    pending: Callable[[], ToolResult] | None = None
    assistant_pending: bool = False      # the command system holds the pending action


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., ToolResult]
    timeout_note: str = ""

    def schema(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": self.parameters}}


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


def _str(desc: str, enum: list[str] | None = None) -> dict:
    d: dict[str, Any] = {"type": "string", "description": desc}
    if enum:
        d["enum"] = enum
    return d


# --------------------------------------------------------------------------- #
# Paths                                                                         #
# --------------------------------------------------------------------------- #

def _home() -> Path:
    return Path.home()


def _resolve(path: str) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(str(path).strip().strip('"'))))
    if not p.is_absolute():
        aliases = {"desktop": _home() / "Desktop", "documents": _home() / "Documents",
                   "downloads": _home() / "Downloads", "home": _home()}
        first = p.parts[0].lower() if p.parts else ""
        p = aliases[first].joinpath(*p.parts[1:]) if first in aliases else _home() / p
    return p.resolve()


_SYSTEM_DIRS = ("c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata", "c:\\$recycle.bin")


def _is_system(p: Path) -> bool:
    s = str(p).lower()
    return s.startswith(_SYSTEM_DIRS) or "\\appdata\\" in s and "\\temp" not in s


def _user_roots() -> list[Path]:
    roots = [_home()]
    for r in get_settings().get("project_roots") or []:
        try:
            roots.append(Path(r).resolve())
        except OSError:
            pass
    return roots


def _inside(p: Path, roots: list[Path]) -> bool:
    return any(p == r or r in p.parents for r in roots)


_TEXT_EXT = {".txt", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
             ".csv", ".log", ".html", ".css", ".java", ".c", ".cpp", ".h", ".hpp", ".cs", ".go", ".rs", ".rb", ".php",
             ".sql", ".sh", ".ps1", ".bat", ".xml", ".kt", ".swift", ".r", ".m", ".tex", ".env.example", ".gitignore"}
_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "appdata", "$recycle.bin", ".cache", "site-packages"}


# --------------------------------------------------------------------------- #
# Terminal safety                                                               #
# --------------------------------------------------------------------------- #

_BLOCKED = [re.compile(p, re.I) for p in (
    r"\bformat(\.com)?\s+[a-z]:", r"\bdiskpart\b", r"\bbcdedit\b", r"\bmkfs\b", r"\bdd\s+if=",
    r"\brm\s+-[a-z]*r[a-z]*f?\s+(/|~|[a-z]:\\?\s*$|\*)", r"\bdel\s+(/[a-z]\s+)*[a-z]:\\\s*$",
    r"remove-item\s+.*-recurse.*\s[a-z]:\\?\s*($|-)", r"\brd\s+/s\s+/q\s+[a-z]:\\\s*$",
    r"\breg\s+delete\s+hk(lm|ey_local_machine)", r"\bvssadmin\s+delete", r"\bcipher\s+/w",
    r"set-executionpolicy\s+unrestricted", r"(iwr|invoke-webrequest|curl|wget)[^|]*\|\s*(iex|invoke-expression|sh|bash)",
    r"-enc(odedcommand)?\s+[a-z0-9+/=]{20,}", r"\bnet\s+user\s+\S+\s+\S+\s*/add", r"\bshutdown\b.*\s/[sr]\b",
    r"\btakeown\b.*\\windows", r"\bicacls\b.*everyone:\(?f",
)]
_SAFE_PREFIXES = (
    "git status", "git log", "git diff", "git branch", "git remote -v", "git show", "python --version",
    "python -V", "py --version", "node -v", "node --version", "npm -v", "npm --version", "npm ls", "pip list",
    "pip show", "pip --version", "java -version", "javac -version", "dir", "ls", "where ", "where.exe", "whoami",
    "hostname", "ipconfig", "systeminfo", "tasklist", "nvidia-smi", "echo ", "type ", "cat ", "get-childitem",
    "get-content", "get-process", "get-date", "get-location", "test-connection", "ping ", "nslookup", "ver",
    "wsl --list", "docker ps", "docker images", "dotnet --version", "go version", "rustc --version", "cargo --version",
)


def command_risk(command: str) -> str:
    """'blocked', 'safe' (read-only allowlist) or 'confirm'."""
    c = " ".join(command.strip().split())
    if any(p.search(c) for p in _BLOCKED):
        return "blocked"
    if re.search(r"[;&|<>`]|\$\(", c):     # chaining / redirection: never auto-run
        return "confirm"
    low = c.lower()
    if any(low == p.strip() or low.startswith(p) for p in _SAFE_PREFIXES):
        return "safe"
    return "confirm"


def _run_powershell(command: str, cwd: Path, timeout: float = 90.0) -> ToolResult:
    started = time.monotonic()
    try:
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                              cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return ToolResult(False, f"Timed out after {int(timeout)} s.", "command timed out")
    except OSError as exc:
        return ToolResult(False, f"Couldn't start PowerShell: {exc}", "command failed to start")
    out = (proc.stdout or "") + (("\nSTDERR:\n" + proc.stderr) if proc.stderr.strip() else "")
    if len(out) > 6000:
        out = out[:3000] + "\n...[truncated]...\n" + out[-2500:]
    took = time.monotonic() - started
    return ToolResult(proc.returncode == 0, f"exit code {proc.returncode} ({took:.1f}s)\n{out.strip() or '(no output)'}",
                      f"ran `{command[:60]}` → exit {proc.returncode}")


# --------------------------------------------------------------------------- #
# Registry                                                                      #
# --------------------------------------------------------------------------- #

class ToolRegistry:
    def __init__(self, assistant=None, memory=None) -> None:
        self.assistant = assistant
        self.memory = memory
        self.tools: dict[str, Tool] = {}
        self._register_builtins()

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self.tools.values()]

    def run(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        tool = self.tools.get(name)
        if tool is None:
            return ToolResult(False, f"Unknown tool '{name}'. Available: {', '.join(self.tools)}.", f"unknown tool {name}")
        if "_invalid_json" in arguments:
            return ToolResult(False, "The tool arguments were not valid JSON. Call the tool again with valid JSON.",
                              f"{name}: bad arguments")
        try:
            result = tool.handler(**arguments)
        except TypeError as exc:
            return ToolResult(False, f"Bad arguments for {name}: {exc}. Schema: {json.dumps(tool.parameters)}",
                              f"{name}: bad arguments")
        except Exception as exc:
            logger.exception("Tool %s failed", name)
            return ToolResult(False, f"{name} failed: {type(exc).__name__}: {exc}", f"{name} failed")
        if len(result.content) > MAX_RESULT_CHARS:
            result.content = result.content[:MAX_RESULT_CHARS] + "\n...[truncated]"
        return result

    def add(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    # ---- built-ins ---------------------------------------------------------

    def _register_builtins(self) -> None:
        self.add(Tool("computer",
                      "Perform an action on the user's Windows PC through AURA's command system. Pass one plain "
                      "English command, e.g. 'open vs code', 'open chrome', 'close notepad', 'open downloads folder', "
                      "'open youtube.com', 'search youtube for lofi', 'set a timer for 10 minutes', 'remind me at 6 pm "
                      "to call mom', 'pause music', 'next track', 'volume up', 'mute', 'minimize all windows', "
                      "'take a screenshot', 'lock the computer', 'battery status', 'what's my IP', 'open my BTP "
                      "project', 'git status', 'commit with message fix typo', 'add task buy milk', 'list my tasks', "
                      "'start a focus session for 25 minutes', 'empty the recycle bin', 'create a file called x.txt "
                      "in documents', 'move report.docx to desktop', 'delete old.txt'. The system asks the user to "
                      "confirm risky actions itself. One action per call.",
                      _obj({"command": _str("A single plain-English command.")}, ["command"]), self._computer))
        self.add(Tool("system_status",
                      "Current CPU, memory, disk, battery, GPU, uptime and the top processes of this PC.",
                      _obj({}), self._system_status))
        self.add(Tool("web_search",
                      "Search the web. Use for anything current (news, prices, releases, events, sports, weather "
                      "trends), facts you're unsure of, or anything after your training data. Returns titles, URLs "
                      "and snippets; read promising pages with read_webpage before answering in depth.",
                      _obj({"query": _str("Search query."),
                            "recency": _str("Restrict to recent results.", ["any", "day", "week", "month", "year"]),
                            "kind": _str("'news' for news articles, else 'web'.", ["web", "news"])}, ["query"]),
                      self._web_search))
        self.add(Tool("read_webpage", "Download a public web page and return its main text.",
                      _obj({"url": _str("Full http(s) URL.")}, ["url"]), self._read_webpage))
        self.add(Tool("find_files",
                      "Find files by name (wildcards allowed, e.g. '*resume*', '*.pdf') under the user's folders "
                      "(or a given folder). Returns full paths, newest first.",
                      _obj({"pattern": _str("File name or wildcard pattern."),
                            "folder": _str("Optional folder to search in.")}, ["pattern"]), self._find_files))
        self.add(Tool("list_folder", "List a folder's contents with sizes and dates.",
                      _obj({"path": _str("Folder path (absolute, or desktop/documents/downloads/...).")}, ["path"]),
                      self._list_folder))
        self.add(Tool("read_file",
                      "Read a text, code, CSV, PDF or DOCX file. Large files are returned in parts; use 'offset' "
                      "to continue.",
                      _obj({"path": _str("File path."), "offset": {"type": "integer", "description": "Character offset."}},
                           ["path"]), self._read_file))
        self.add(Tool("write_file",
                      "Create a text file, or overwrite/append to one (overwrite/append ask the user first). Use for "
                      "notes, code, drafts the user asked to save.",
                      _obj({"path": _str("File path."), "content": _str("Full text to write."),
                            "mode": _str("create (fail if exists), overwrite, or append.", ["create", "overwrite", "append"])},
                           ["path", "content"]), self._write_file))
        self.add(Tool("run_command",
                      "Run a PowerShell command on the user's PC and return its output, e.g. to run a project's "
                      "tests, check versions, or inspect git. Read-only commands run immediately; anything that "
                      "changes things asks the user first; destructive commands are refused.",
                      _obj({"command": _str("The PowerShell command."),
                            "cwd": _str("Working folder (default: user's home).")}, ["command"]), self._run_command))
        self.add(Tool("remember",
                      "Save a lasting fact about the user or an instruction for the future (preferences, projects, "
                      "names, routines). Never secrets. Use when the user states something worth keeping or asks "
                      "you to remember.",
                      _obj({"fact": _str("The fact, written as a full sentence."),
                            "topic": _str("2-4 word topic key, e.g. 'favourite language'.")}, ["fact"]), self._remember))
        self.add(Tool("forget", "Delete a saved memory by topic or description ('everything' clears all).",
                      _obj({"what": _str("Topic or description of the memory.")}, ["what"]), self._forget))
        self.add(Tool("list_memories", "List everything currently saved in long-term memory.", _obj({}),
                      self._list_memories))

    # ---- handlers ----------------------------------------------------------

    def _computer(self, command: str) -> ToolResult:
        if self.assistant is None:
            return ToolResult(False, "The command system isn't connected.", "no command system")
        result = self.assistant.handle(command, use_llm=False)
        if getattr(result, "requires_confirmation", False):
            return ToolResult(True, f"NOT DONE YET. The command system needs the user's confirmation: "
                                    f"\"{result.response}\" Ask the user this yes/no question and stop.",
                              f"{command} → awaiting confirmation", needs_confirmation=result.response,
                              assistant_pending=True)
        if not result.success and "recognis" in result.response.lower():
            return ToolResult(False, f"The command system didn't recognise '{command}'. Rephrase it as one of the "
                                     "example commands, or use another tool.", f"{command} → not recognised")
        return ToolResult(result.success, result.response, f"{command} → {result.response[:80]}")

    def _system_status(self) -> ToolResult:
        import platform

        import psutil

        lines = [f"OS: {platform.system()} {platform.release()} ({platform.version()})",
                 f"CPU: {psutil.cpu_percent(interval=0.3):.0f}% across {psutil.cpu_count()} threads"]
        vm = psutil.virtual_memory()
        lines.append(f"Memory: {vm.percent:.0f}% used ({vm.used / 2**30:.1f} of {vm.total / 2**30:.1f} GB)")
        for part in psutil.disk_partitions(all=False):
            try:
                du = psutil.disk_usage(part.mountpoint)
                lines.append(f"Disk {part.mountpoint}: {du.free / 2**30:.0f} GB free of {du.total / 2**30:.0f} GB")
            except OSError:
                pass
        battery = psutil.sensors_battery()
        if battery:
            lines.append(f"Battery: {battery.percent:.0f}% {'charging' if battery.power_plugged else 'on battery'}")
        lines.append(f"Uptime: {(time.time() - psutil.boot_time()) / 3600:.1f} h")
        if shutil.which("nvidia-smi"):
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                                      "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
                for row in out.splitlines():
                    name, util, used, total, temp = [x.strip() for x in row.split(",")]
                    lines.append(f"GPU {name}: {util}% load, {used}/{total} MB VRAM, {temp} °C")
            except Exception:
                pass
        procs = sorted(psutil.process_iter(["name", "memory_info"]),
                       key=lambda p: p.info["memory_info"].rss if p.info.get("memory_info") else 0, reverse=True)[:6]
        lines.append("Top memory users: " + ", ".join(
            f"{p.info['name']} {p.info['memory_info'].rss / 2**20:.0f} MB" for p in procs if p.info.get("memory_info")))
        return ToolResult(True, "\n".join(lines), "read system status")

    def _web_search(self, query: str, recency: str = "any", kind: str = "web") -> ToolResult:
        try:
            if kind == "news":
                hits = research.news(query, recency=recency if recency != "any" else "week")
            else:
                hits = research.search(query, recency=recency)
        except research.ResearchError as exc:
            return ToolResult(False, str(exc), "search failed")
        if not hits:
            return ToolResult(True, "No results.", f"searched '{query}': nothing")
        body = "\n\n".join(f"[{i + 1}] {h['title']}\n{h['url']}\n{h.get('date', '')} {h['snippet']}".strip()
                           for i, h in enumerate(hits))
        return ToolResult(True, f"Results for '{query}' (fetched {time.strftime('%Y-%m-%d %H:%M')}):\n\n{body}",
                          f"searched '{query}' ({len(hits)} results)")

    def _read_webpage(self, url: str) -> ToolResult:
        try:
            page = research.fetch(url)
        except research.ResearchError as exc:
            return ToolResult(False, str(exc), "page unreadable")
        return ToolResult(True, f"{page['title']}\n{page['url']}\n\n{page['text']}", f"read {page['url'][:70]}")

    def _find_files(self, pattern: str, folder: str | None = None) -> ToolResult:
        roots = [_resolve(folder)] if folder else [_home() / d for d in ("Desktop", "Documents", "Downloads", "OneDrive",
                                                                          "Pictures", "Videos", "Music")] + \
            [Path(r) for r in get_settings().get("project_roots") or []]
        pat = pattern if any(c in pattern for c in "*?[") else f"*{pattern}*"
        found: list[tuple[float, Path]] = []
        deadline = time.monotonic() + 6.0
        for root in roots:
            if not root.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d.lower() not in _SKIP_DIRS and not d.startswith(".")]
                for name in filenames:
                    if fnmatch.fnmatch(name.lower(), pat.lower()):
                        p = Path(dirpath) / name
                        try:
                            found.append((p.stat().st_mtime, p))
                        except OSError:
                            pass
                if time.monotonic() > deadline or len(found) > 400:
                    break
        found.sort(reverse=True)
        if not found:
            return ToolResult(True, f"No files matching '{pattern}' in {', '.join(str(r) for r in roots if r.exists())}.",
                              f"no files for '{pattern}'")
        lines = [f"{time.strftime('%Y-%m-%d', time.localtime(m))}  {p}" for m, p in found[:25]]
        return ToolResult(True, f"{len(found)} match(es), newest first:\n" + "\n".join(lines),
                          f"found {len(found)} file(s) for '{pattern}'")

    def _list_folder(self, path: str) -> ToolResult:
        p = _resolve(path)
        if not p.is_dir():
            return ToolResult(False, f"{p} is not a folder.", "not a folder")
        rows = []
        for child in sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower()))[:200]:
            try:
                st = child.stat()
                size = "" if child.is_dir() else f"{st.st_size / 1024:.0f} KB"
                rows.append(f"{'[dir] ' if child.is_dir() else ''}{child.name}  {size}  "
                            f"{time.strftime('%Y-%m-%d', time.localtime(st.st_mtime))}")
            except OSError:
                rows.append(child.name)
        return ToolResult(True, f"{p} ({len(rows)} entries):\n" + "\n".join(rows), f"listed {p}")

    def _read_file(self, path: str, offset: int = 0) -> ToolResult:
        p = _resolve(path)
        if not p.is_file():
            return ToolResult(False, f"No such file: {p}", "file not found")
        if p.stat().st_size > 50 * 2**20:
            return ToolResult(False, "File is over 50 MB; too large to read.", "file too large")
        ext = p.suffix.lower()
        try:
            if ext == ".pdf":
                text = _read_pdf(p)
            elif ext == ".docx":
                text = _read_docx(p)
            elif ext in _TEXT_EXT or p.stat().st_size < 2_000_000:
                raw = p.read_bytes()
                if b"\x00" in raw[:4096] and ext not in _TEXT_EXT:
                    return ToolResult(False, f"{p.name} is a binary file.", "binary file")
                text = raw.decode("utf-8", errors="replace")
            else:
                return ToolResult(False, f"Can't read {ext} files.", "unsupported file")
        except RuntimeError as exc:
            return ToolResult(False, str(exc), "file unreadable")
        chunk = text[offset: offset + 8000]
        more = f"\n...[{len(text) - offset - len(chunk)} more characters; call again with offset={offset + len(chunk)}]" \
            if offset + len(chunk) < len(text) else ""
        return ToolResult(True, f"{p} ({len(text)} chars):\n{chunk}{more}", f"read {p.name}")

    def _write_file(self, path: str, content: str, mode: str = "create") -> ToolResult:
        p = _resolve(path)
        if _is_system(p):
            return ToolResult(False, f"Refused: {p} is a system location.", "refused system path")
        if len(content) > 500_000:
            return ToolResult(False, "Content over 500 KB; refused.", "content too large")
        exists = p.exists()

        def do_write() -> ToolResult:
            p.parent.mkdir(parents=True, exist_ok=True)
            if mode == "append":
                with p.open("a", encoding="utf-8") as f:
                    f.write(content)
            else:
                p.write_text(content, encoding="utf-8")
            return ToolResult(True, f"Wrote {len(content)} characters to {p}.", f"wrote {p.name}")

        if mode == "create" and exists:
            return ToolResult(False, f"{p} already exists. Use mode 'overwrite' or 'append' (the user will be asked).",
                              "file exists")
        if exists or not _inside(p, _user_roots()):
            verb = {"append": "Append to", "overwrite": "Overwrite"}.get(mode, "Create")
            question = f"{verb} {p}?"
            return ToolResult(True, f"NOT DONE YET. Needs the user's confirmation: \"{question}\" Ask and stop.",
                              f"awaiting confirmation: {question}", needs_confirmation=question, pending=do_write)
        return do_write()

    def _run_command(self, command: str, cwd: str | None = None) -> ToolResult:
        folder = _resolve(cwd) if cwd else _home()
        if not folder.is_dir():
            return ToolResult(False, f"No such folder: {folder}", "bad folder")
        risk = command_risk(command)
        if risk == "blocked":
            return ToolResult(False, "Refused: that command could destroy data or weaken the system. Explain the "
                                     "risk to the user and let them run it themselves if they really mean it.",
                              "refused destructive command")
        if risk == "safe":
            return _run_powershell(command, folder)
        question = f"Run `{command}` in {folder}?"
        return ToolResult(True, f"NOT DONE YET. Needs the user's confirmation: \"{question}\" Ask and stop.",
                          f"awaiting confirmation: run {command[:50]}", needs_confirmation=question,
                          pending=lambda: _run_powershell(command, folder))

    def _remember(self, fact: str, topic: str | None = None) -> ToolResult:
        if self.memory is None:
            return ToolResult(False, "Memory isn't available.", "no memory")
        msg = self.memory.remember(fact, topic)
        return ToolResult(not msg.startswith(("Refused", "Memory is switched off")), msg, f"memory: {msg[:60]}")

    def _forget(self, what: str) -> ToolResult:
        if self.memory is None:
            return ToolResult(False, "Memory isn't available.", "no memory")
        msg = self.memory.forget(what)
        return ToolResult(True, msg, f"memory: {msg[:60]}")

    def _list_memories(self) -> ToolResult:
        if self.memory is None:
            return ToolResult(False, "Memory isn't available.", "no memory")
        if not self.memory.enabled:
            return ToolResult(True, "Memory is switched off.", "memory off")
        items = self.memory.items()
        if not items:
            return ToolResult(True, "Nothing saved yet.", "no memories")
        return ToolResult(True, "\n".join(f"- {k}: {v}" for k, v in items.items()), f"{len(items)} memories")


def _read_pdf(p: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF reading needs the pypdf package (pip install pypdf).") from exc
    reader = PdfReader(str(p))
    return "\n\n".join(f"[page {i + 1}]\n{page.extract_text() or ''}" for i, page in enumerate(reader.pages[:200]))


def _read_docx(p: Path) -> str:
    import zipfile

    try:
        with zipfile.ZipFile(p) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise RuntimeError("Not a valid .docx file.") from exc
    xml = re.sub(r"</w:p>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


@dataclass
class PendingAction:
    question: str
    run: Callable[[], ToolResult] | None = None
    assistant: bool = False
    tool_call_id: str = ""
    created: float = field(default_factory=time.monotonic)
