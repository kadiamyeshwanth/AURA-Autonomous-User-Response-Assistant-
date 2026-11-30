"""Live evaluation of AURA's brain against a real model.

    python scripts/eval_brain.py                 # whatever providers are configured
    python scripts/eval_brain.py --only ollama   # force one provider
    python scripts/eval_brain.py --report out.md

Runs general, technical, reasoning, casual, context-retention, research and
tool cases through the same Brain the app uses, checks each answer
automatically (facts, tool use, recall, style rules) and times it. Uses a
throwaway AURA_HOME, so your memories and settings are untouched. Real
actions are limited to opening VS Code, reading system status, searching
files and writing one file in a temp folder.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Generic chatbot filler. ("Let me know which subject" is a real question and is allowed.)
BANNED = re.compile(r"how can i (assist|help) you|let me know if|just let me know|feel free to (ask|reach)|"
                    r"i hope this helps|great question|as an ai\b|"
                    r"\bsir\b|\bboss\b", re.I)
CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


def case(name, prompt, *, contains=(), any_of=(), tool=None, min_len=0, category=""):
    return {"name": name, "prompt": prompt, "contains": contains, "any_of": any_of, "tool": tool,
            "min_len": min_len, "category": category}


def cases(tmp: Path) -> list[dict]:
    buggy = "def average(xs):\n    total = 0\n    for i in range(1, len(xs)):\n        total += xs[i]\n    return total / len(xs)"
    two = ("Solution A:\n```python\ndef has_dup(a):\n    return any(a[i] == a[j] for i in range(len(a)) for j in range(i+1, len(a)))\n```\n"
           "Solution B:\n```python\ndef has_dup(a):\n    return len(set(a)) != len(a)\n```\nWhich is better and why?")
    return [
        case("AI", "What is artificial intelligence?", any_of=("learn", "intelligen"), min_len=120, category="general"),
        case("black holes", "Explain how black holes work.", any_of=("gravity", "event horizon"), min_len=150, category="general"),
        case("Einstein", "Who was Albert Einstein?", any_of=("relativity",), category="general"),
        case("socialism", "What is the difference between socialism and capitalism?", contains=("capitalism",),
             any_of=("private", "ownership"), min_len=150, category="general"),
        case("binary search", "Explain binary search.", any_of=("log", "half"), category="technical"),
        case("java list", "Write a Java program to reverse a linked list.", contains=("```",), any_of=("next",),
             category="technical"),
        case("REST", "Explain REST APIs.", any_of=("HTTP", "GET"), category="technical"),
        case("indexing", "What is database indexing?", any_of=("index",), min_len=120, category="technical"),
        case("url shortener", "Design a scalable URL shortener.", any_of=("hash", "base62", "base 62", "database", "cache"),
             min_len=300, category="technical"),
        case("train", "If a train travels 120 km in two hours, what is its average speed?", contains=("60",),
             category="reasoning"),
        case("compare", two, any_of=("set", "O(n)", "O(n^2)", "O(n²)", "quadratic"), category="reasoning"),
        case("bug", f"Find the mistake in this code:\n```python\n{buggy}\n```", any_of=("range(1", "index 0", "first element",
             "skips", "starts at 1", "range(len"), category="reasoning"),
        case("what's up", "Hey, what's up?", category="casual"),
        case("joke", "Tell me a joke.", category="casual"),
        case("bored", "Are you bored?", category="casual"),
        case("humans", "What do you think about humans?", category="casual"),
        case("exam", "I have an exam tomorrow and haven't studied anything.", any_of=("subject", "what", "?"), category="casual"),
        case("ctx 1", "My favourite programming language is Kotlin.", category="context"),
        case("ctx 2", "Explain what a hash map is in two sentences.", any_of=("key",), category="context"),
        case("ctx 3", "Which programming language did I say was my favourite?", contains=("Kotlin",), category="context"),
        case("news", "What's happening in the AI industry today?", contains=("http",), tool="web_search", category="research"),
        case("open vscode", "Open VS Code.", any_of=("VS Code", "Visual Studio Code"), category="tools"),
        case("system info", "How much memory and CPU am I using right now?", any_of=("%",), tool="system_status",
             category="tools"),
        case("find file", f"Find files named eval_marker in {tmp}", any_of=("eval_marker",), tool="find_files",
             category="tools"),
        case("write file", f"Save a file at {tmp / 'aura_eval.txt'} containing the words: TARS was here",
             tool="write_file", category="tools"),
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="use only this provider (groq, ollama, openai, gemini, custom)")
    ap.add_argument("--report", help="write a markdown report here")
    ap.add_argument("--match", help="only run cases whose name or category contains this (comma-separated)")
    ap.add_argument("--pace", type=float, default=0.0,
                    help="seconds between questions, to simulate a person talking (free tiers limit tokens/minute)")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="aura-eval-", dir=Path.home()))
    os.environ["AURA_HOME"] = str(tmp / "home")
    (tmp / "eval_marker.txt").write_text("marker")
    from aura.brain import Brain, ToolActivity
    from aura.config.settings import get_settings
    from aura.core.assistant import Assistant

    settings = get_settings()
    settings.set("first_run_done", True)
    if args.only:
        settings.set("llm_providers", [args.only])
    brain = Brain(Assistant())
    for p in brain.providers.available():
        if p.local and hasattr(p, "warm_up"):
            p.warm_up()
    rows, passed = [], 0
    selected = cases(tmp)
    if args.match:
        keys = [k.strip().lower() for k in args.match.split(",")]
        selected = [c for c in selected if any(k in c["name"].lower() or k in c["category"] for k in keys)]
    for c in selected:
        tools: list[str] = []
        if args.pace and rows:
            time.sleep(args.pace)
        result = brain.respond(c["prompt"], lambda e: tools.append(e.name)
                               if isinstance(e, ToolActivity) and e.phase == "done" else None)
        text = result.text
        problems = []
        for needle in c["contains"]:
            if needle.lower() not in text.lower():
                problems.append(f"missing '{needle}'")
        if c["any_of"] and not any(n.lower() in text.lower() for n in c["any_of"]):
            problems.append(f"none of {c['any_of']}")
        if c["tool"] and c["tool"] not in tools:
            problems.append(f"tool {c['tool']} not used (used {tools or 'none'})")
        if len(text) < c["min_len"]:
            problems.append(f"too short ({len(text)} chars)")
        if BANNED.search(text):
            problems.append(f"banned phrase: {BANNED.search(text).group(0)!r}")
        if CJK.search(text):
            problems.append("language drift")
        if "\\[" in text or "\\frac" in text:
            problems.append("LaTeX")
        if result.source == "offline":
            problems.append("no model answered")
        ok = not problems
        passed += ok
        rows.append((c, result, tools, problems))
        first = f"{result.first_token_s:.1f}s" if result.first_token_s is not None else "-"
        print(f"{'PASS' if ok else 'FAIL'} [{c['category']:9s}] {c['name']:14s} first {first:>6} total {result.total_s:5.1f}s "
              f"{result.source}/{result.provider or '-'} {', '.join(problems)}")
    print(f"\n{passed}/{len(rows)} passed")
    if args.report:
        lines = [f"# AURA brain evaluation\n\n{passed}/{len(rows)} passed. Providers: "
                 f"{', '.join(p.label + ' ' + p.model for p in brain.providers.available())}\n"]
        for c, r, tools, problems in rows:
            lines.append(f"## {'PASS' if not problems else 'FAIL'}: {c['name']} ({c['category']})\n\n**Prompt:** "
                         f"{c['prompt']}\n\n**Time:** first text {r.first_token_s}s, total {r.total_s}s via "
                         f"{r.provider or r.source}; tools: {tools or 'none'}\n\n{r.text}\n\n"
                         + (f"**Problems:** {'; '.join(problems)}\n" if problems else ""))
        Path(args.report).write_text("\n".join(lines), encoding="utf-8")
    import shutil

    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
