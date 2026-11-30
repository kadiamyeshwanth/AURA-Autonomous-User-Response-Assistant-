"""AURA's brain: one conversation manager for text, voice and the API.

Per user message:

1. Instant paths with no model call: personality dials ("set humor to 60
   percent") and answers to a pending yes/no confirmation.
2. Otherwise the language model handles it, streaming. It sees the persona
   and this turn's humor/sarcasm directive, the date and environment, the
   memories relevant to this message, a rolling summary of older
   conversation, the recent turns, and the tools. It may call tools (up to
   ``MAX_STEPS`` rounds); results go back to it and it explains what
   happened. Text streams out as it is produced (``Delta`` events), so the
   UI can show and speak it immediately.
3. If a provider fails before producing text, the next one is tried
   (Groq → local Ollama by default). If none can answer, AURA says why and
   still runs plain commands through the command system; it never fakes a
   conversational answer.

The brain is synchronous and thread-agnostic: call ``respond`` from a worker
thread with an ``on_event`` callback; ``cancel()`` stops the turn.
"""
from __future__ import annotations

import logging
import platform
import random
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from aura.brain.memory import MemoryManager
from aura.brain.providers import ProviderError, ProviderManager, StreamEnd, TextDelta
from aura.brain.tools import PendingAction, ToolRegistry
from aura.config.settings import get_settings
from aura.core.models import AssistantState
from aura.personality import PersonalityProfile, handle_setting_command, style_corrections

logger = logging.getLogger(__name__)

MAX_STEPS = 6
MAX_RATE_WAIT = 12.0     # seconds worth waiting for a rate limit to reset rather than going offline
_ACTION_TOOLS = {"computer", "write_file", "run_command", "confirmed"}
_CLAIMS_ACTION = re.compile(
    r"\b(?:is now (?:open|running|closed|playing|muted|set)|has been (?:created|opened|saved|deleted|moved|launched|"
    r"started|closed|written|set)|i'?ve (?:opened|created|launched|started|closed|deleted|moved|written|"
    r"saved (?:the|your|it|that|a)|set (?:a|the|up))|"
    r"i (?:opened|created|launched|closed|deleted|moved|saved (?:the|your|it))|"
    r"(?:opening|launching|starting) (?:it|that|[\w .-]{2,30}) now|"
    r"(?:saved|created|written|deleted|moved) successfully|(?:file|it) (?:is|was) (?:saved|created)|"
    r"file (?:saved|created|written)|saved (?:it |the file )?(?:to|at|as|in))\b",
    re.I)
_CLAIMS_LOOKUP = re.compile(
    r"\b(?:no (?:files?|matches|results) (?:named|called|matching|were found|found)|"
    r"i (?:found|searched|looked up|checked) (?:your|the|for|on)|here(?: are|'s| is) your (?:current|system)|"
    r"your (?:cpu|memory|ram|battery|disk) (?:usage )?is (?:at |currently )?\d|"
    r"\b(?:cpu|memory|ram|disk)\W{0,6}(?:usage\W{0,4})?\d{1,3}\s?%)", re.I)
_CLAIMS_MEMORY = re.compile(r"\b(remembered|i'?ll remember|i will remember|i'?ve (?:saved|stored|noted)|"
                            r"saved (?:that|it|this) (?:to|in) (?:my )?memory|noted for (?:later|the future))\b", re.I)


# --------------------------------------------------------------------------- #
# Events                                                                        #
# --------------------------------------------------------------------------- #

@dataclass
class Delta:
    text: str


@dataclass
class ToolActivity:
    name: str
    phase: str            # "start" | "done"
    summary: str = ""
    ok: bool = True


@dataclass
class TurnResult:
    text: str
    ok: bool = True
    source: str = "llm"   # llm | command | personality | confirmation | offline | cancelled
    provider: str = ""
    model: str = ""
    first_token_s: float | None = None
    total_s: float = 0.0
    needs_confirmation: bool = False
    tools: list[str] = field(default_factory=list)


Event = Delta | ToolActivity | TurnResult


_GUIDE = """\
## How you work
- You have tools. When the user wants something done on this PC or looked up, do it with a tool \
instead of explaining how. Never claim something happened unless a tool result says it did. If a \
tool fails, say so plainly and suggest the next step. Only act when the user asked for an action; \
if an action would merely help (a reminder, a timer, opening something), offer it instead of doing it.
- Current information: anything time-sensitive (news, prices, releases, versions, sports, "today", \
"latest") or facts you aren't sure of: use web_search (kind "news" for news), read the best pages \
with read_webpage when snippets aren't enough, then answer and list the sources you used as markdown \
links at the end. If you can't search, say your information may be out of date; never invent current events.
- Confirmations: some actions come back "NOT DONE YET". Then ask the user the short yes/no question \
and stop; the system runs it when they say yes.
- Memory: when the user shares a lasting fact or preference (name, favourite language, projects, \
routines) or asks you to remember something, call remember and mention it in a few words. Save stable, \
high-level facts about the user as short statements ("building a Pac-Man clone", "prefers Python"): not \
facts about yourself, not moods, not passing states or progress steps, not details of something already \
saved. Never store passwords, keys, card or account numbers, or health/financial details. Use the \
memories below when they're relevant; don't recite them unprompted.
- Follow-ups refer to what was just discussed: after a weather answer, "and tomorrow?" means tomorrow's \
weather; after an explanation, "show me an example" means an example of that. If the last turn used a \
tool, a related follow-up uses the same tool rather than memory. The user should never have to repeat \
the topic.
- Your reply is shown on screen and spoken aloud at the same time. Put the spoken essentials in plain \
sentences; keep the first sentence short. Code goes in fenced code blocks (it is displayed, not \
read). Avoid tables unless asked. No emoji.
- For maths and logic, work it out step by step and double-check the result before stating it."""


class Brain:
    def __init__(self, assistant, *, settings=None, providers: ProviderManager | None = None,
                 memory: MemoryManager | None = None, tools: ToolRegistry | None = None,
                 rng: random.Random | None = None) -> None:
        self.assistant = assistant
        self.settings = settings or get_settings()
        self.providers = providers or ProviderManager(self.settings)
        self.memory = memory or MemoryManager(getattr(assistant, "long_term", None), self.settings)
        self.tools = tools or ToolRegistry(assistant, self.memory)
        self._rng = rng or random.Random()
        self.summary, self.history = self.memory.load_conversation()
        self._pending: PendingAction | None = None
        self._cancel = threading.Event()
        self._lock = threading.Lock()                # one turn at a time
        self._summarizing = False
        self.last_reply = ""

    # ------------------------------------------------------------------ #
    # Public                                                               #
    # ------------------------------------------------------------------ #

    def cancel(self) -> None:
        """Stop the current turn (the user interrupted)."""
        self._cancel.set()

    def clear_conversation(self) -> None:
        with self._lock:
            self.history.clear()
            self.summary = ""
            self._pending = None
            self.memory.clear_conversation()

    def respond(self, text: str, on_event: Callable[[Event], None] | None = None) -> TurnResult:
        emit = on_event or (lambda _e: None)
        text = (text or "").strip()
        with self._lock:
            self._cancel.clear()
            started = time.perf_counter()
            if not text:
                return self._finish(TurnResult("I didn't catch anything.", False, "command"), emit, started, record=False)
            logger.info("User: %r", text)

            # 1. Personality dials: instant, deterministic.
            reply = handle_setting_command(text, self.settings)
            if reply is not None:
                self._remember_turn(text, reply)
                return self._finish(TurnResult(reply, True, "personality"), emit, started)

            # 2. A pending yes/no.
            pending = self._pending or (PendingAction(self.assistant._pending_confirmation_msg, assistant=True)
                                        if getattr(self.assistant, "_pending_intent", None) is not None else None)
            if pending is not None:
                decision = self.assistant._confirmation_decision(text)
                if decision is not None:
                    return self._resolve_pending(pending, decision, text, emit, started)
                # Something else entirely: the pending action is dropped.
                self._pending = None
                if pending.assistant:
                    self.assistant._clear_pending()

            # 3. A plain imperative command the command system recognises runs directly:
            #    instant, and no model can claim it happened when it didn't. Ambiguous
            #    parses (see _direct_command) go to the model instead.
            direct = self._direct_command(text)
            if direct is not None:
                emit(Delta(direct.response))
                self._remember_turn(text, direct.response)
                return self._finish(TurnResult(direct.response, direct.success or direct.requires_confirmation,
                                               "command", needs_confirmation=bool(direct.requires_confirmation)),
                                    emit, started)

            # 4. The model. If every model is briefly rate-limited (free tiers count tokens per
            #    minute), a few seconds' wait beats an "offline" answer.
            if not self.providers.available():
                wait = self.providers.soonest_ready()
                if wait is not None and wait <= MAX_RATE_WAIT:
                    emit(ToolActivity("rate_limit", "start", f"waiting {wait:.0f} s for the model's limit to reset"))
                    if self._cancel.wait(wait + 0.2):
                        return self._finish(TurnResult("", True, "cancelled"), emit, started, record=False)
                    emit(ToolActivity("rate_limit", "done", "resumed"))
            if not self.providers.available():
                return self._offline(text, emit, started)
            return self._model_turn(text, emit, started)

    def _direct_command(self, text: str):
        parser = getattr(self.assistant, "_parser", None)
        classifier = getattr(self.assistant, "_classifier", None)
        if parser is None or classifier is None or not classifier.looks_like_command(text):
            return None
        intents = parser.parse_multiple(text)
        if not intents or any(i.name not in _DIRECT_INTENTS for i in intents):
            return None
        # "open the door to new ideas" parses as an app launch; real app names are short.
        if any(i.name in ("OPEN_APPLICATION", "CLOSE_APPLICATION") and len(str(i.application or "").split()) > 2
               for i in intents):
            return None
        result = self.assistant.handle(text, use_llm=False)
        logger.info("Direct command: %s → %s", ",".join(i.name for i in intents), result.response[:80])
        # Success, a confirmation question, or an honest failure ("I couldn't find VS Code"):
        # all are true answers. Handing a failure to a model invites it to pretend it worked.
        return result

    def respond_text(self, text: str) -> TurnResult:
        """Blocking, non-streaming convenience (CLI, API, tests)."""
        return self.respond(text)

    def status(self) -> list[dict]:
        return self.providers.status()

    # ------------------------------------------------------------------ #
    # Model turn                                                           #
    # ------------------------------------------------------------------ #

    def _model_turn(self, user_text: str, emit, started: float, *, injected: list[dict] | None = None) -> TurnResult:
        self._set_state(AssistantState.THINKING)
        profile = PersonalityProfile.from_settings(self.settings)
        system = self._system_prompt(profile, user_text)
        turn: list[dict] = [{"role": "user", "content": user_text}] + (injected or [])
        tools = self.tools.schemas()
        tool_names: list[str] = []
        first = (self.providers.available() or [None])[0]
        prefetched: list[dict] = []
        if injected is None and first is not None:
            # Clear-cut lookups run first, for every model, and the model explains real results.
            # Measured: qwen2.5:7b skipped find_files/system_status and made answers up; Groq's
            # models invented a whole system report and described "today's" AI news from
            # training data. Prompt rules alone did not prevent either.
            prefetched = self._prefetch(user_text, emit)
        if prefetched:
            turn.extend(prefetched)
            tool_names.extend(m["tool"] for m in prefetched)
            for m in prefetched:
                del m["tool"]
            # An action already done this turn is not offered again (measured: the model re-ran
            # write_file after the file was written, got "already exists", and asked to overwrite).
            done = set(tool_names) & _ACTION_TOOLS
            tools = [t for t in tools if t["function"]["name"] not in done]
        text_parts: list[str] = []
        first_token: float | None = None
        used = None
        errors: list[ProviderError] = []
        confirmation = False
        rate_waited = False

        for _step in range(MAX_STEPS):
            messages = [{"role": "system", "content": system}, *self._window(used), *turn]
            produced = False
            step_text: list[str] = []
            end: StreamEnd | None = None
            style = StyleFilter()

            def show(piece: str, step_text=step_text) -> None:
                nonlocal first_token
                if piece:
                    if first_token is None:
                        first_token = time.perf_counter() - started
                    step_text.append(piece)
                    emit(Delta(piece))

            for provider in self.providers.available():
                try:
                    # Small local models drift (even into other languages) when sampled hot.
                    temperature = min(profile.temperature(), 0.45) if provider.local else profile.temperature()
                    for event in provider.stream(messages, tools, temperature=temperature, cancel=self._cancel):
                        if isinstance(event, TextDelta):
                            produced = True
                            show(style.feed(event.text))
                        elif isinstance(event, StreamEnd):
                            end = event
                            show(style.flush())
                    if self._cancel.is_set():
                        break
                    self.providers.succeed(provider)
                    used = provider
                    break
                except ProviderError as err:
                    self.providers.fail(err)
                    errors.append(err)
                    if produced:          # half an answer already spoken: don't restart on another model
                        show(style.flush())
                        show(" … (connection lost)")
                        end = StreamEnd([])
                        used = provider
                        break
                    logger.info("Falling back after %s", err)
                    continue
            if self._cancel.is_set():
                partial = "".join(text_parts + step_text).strip()
                result = TurnResult(partial, True, "cancelled", tools=tool_names)
                if partial:
                    self._remember_turn(user_text, partial + " [interrupted]")
                return self._finish(result, emit, started, first_token=first_token, record=False)
            if end is None:
                # Every provider failed before saying anything. If they are only rate-limited
                # and one resets soon, wait for it (once per turn) instead of giving up.
                wait = self.providers.soonest_ready()
                if not rate_waited and wait is not None and wait <= MAX_RATE_WAIT \
                        and errors and all(e.kind in ("rate_limit", "quota") for e in errors[-3:]):
                    rate_waited = True
                    emit(ToolActivity("rate_limit", "start", f"waiting {wait:.0f} s for the model's limit to reset"))
                    if not self._cancel.wait(wait + 0.2):
                        emit(ToolActivity("rate_limit", "done", "resumed"))
                        continue
                reasons = " ".join(dict.fromkeys(e.explain() for e in errors)) or self.providers.explain_unavailable()
                return self._offline(user_text, emit, started, reasons=reasons)

            text_parts.extend(step_text)
            if not end.tool_calls:
                break
            # Run the tools, hand results back, go round again.
            turn.append({"role": "assistant", "content": "".join(step_text) or None,
                         "tool_calls": [{"id": c.id, "type": "function",
                                         "function": {"name": c.name, "arguments": c.raw_arguments or "{}"}}
                                        for c in end.tool_calls]})
            for call in end.tool_calls:
                tool_names.append(call.name)
                emit(ToolActivity(call.name, "start", _brief_args(call.arguments)))
                self._set_state(AssistantState.EXECUTING)
                result = self.tools.run(call.name, call.arguments)
                logger.info("Tool %s(%s) → ok=%s %s", call.name, _brief_args(call.arguments), result.ok, result.summary)
                emit(ToolActivity(call.name, "done", result.summary, result.ok))
                if result.needs_confirmation:
                    confirmation = True
                    self._pending = PendingAction(result.needs_confirmation, result.pending,
                                                  assistant=result.assistant_pending, tool_call_id=call.id)
                turn.append({"role": "tool", "tool_call_id": call.id, "content": result.content})
            self._set_state(AssistantState.THINKING)
            if text_parts and not text_parts[-1].endswith((" ", "\n")):
                text_parts.append(" ")
                emit(Delta(" "))
        else:
            text_parts.append("\n(Stopped after several tool steps.)")
            emit(Delta("\n(Stopped after several tool steps.)"))

        reply = "".join(text_parts).strip()
        if not reply:
            reply = "Done." if tool_names else "I came up empty on that one. Try asking another way."
            emit(Delta(reply))
        # Smaller models sometimes say "noted, I'll remember that" without calling the tool.
        # Make the claim true (the secrets filter still applies) rather than leave it false.
        if "remember" not in tool_names and _CLAIMS_MEMORY.search(reply) and self.memory.enabled:
            outcome = self.memory.remember(user_text)
            logger.info("Model claimed to remember without the tool; saved the statement: %s", outcome)
        # A claimed action with no action tool behind it, or a claimed lookup with no tool at all,
        # is false: say so instead of letting it stand.
        if (_CLAIMS_ACTION.search(reply) and not set(tool_names) & _ACTION_TOOLS) or \
                (_CLAIMS_LOOKUP.search(reply) and not tool_names):
            correction = ("\n\nCorrection: nothing actually ran there, so that wasn't real. Ask again as a "
                          "direct command and I'll do it properly.")
            logger.warning("Model claimed an action or lookup without a tool call: %r", reply[:160])
            emit(Delta(correction))
            reply += correction
        self._remember_turn(user_text, reply, turn[1:] if tool_names else None)
        return self._finish(TurnResult(reply, True, "llm", used.name if used else "", used.model if used else "",
                                       first_token, needs_confirmation=confirmation, tools=tool_names),
                            emit, started, first_token=first_token)

    def _prefetch(self, user_text: str, emit) -> list[dict]:
        if _SYSTEM_QUESTION.search(user_text):
            return [self._prefetch_tool("system_status", {}, emit, "Current readings from this PC")]
        if m := _WRITE_LITERAL.search(user_text):
            message = self._prefetch_tool("write_file", {"path": m.group(1).strip(" '\""),
                                                         "content": m.group(2).strip().strip("'\"") + "\n"},
                                          emit, "File write")
            return [message]
        if m := _FIND_FILES.search(user_text):
            args = {"pattern": m.group(1).strip(" .'\"")}
            if m.group(2):
                args["folder"] = m.group(2).strip(" .'\"")
            return [self._prefetch_tool("find_files", args, emit, "File search results")]
        if _WANTS_FRESH.search(user_text) and not _ABOUT_THIS_PC.search(user_text):
            return [self._prefetch_research(user_text, emit)]
        return []

    def _prefetch_tool(self, name: str, args: dict, emit, label: str) -> dict:
        emit(ToolActivity(name, "start", _brief_args(args)))
        result = self.tools.run(name, args)
        emit(ToolActivity(name, "done", result.summary, result.ok))
        if result.needs_confirmation:
            self._pending = PendingAction(result.needs_confirmation, result.pending, assistant=result.assistant_pending)
        return {"role": "system", "tool": name,
                "content": f"{label} (the {name} tool just ran for this question; answer from these real results "
                           f"only):\n\n{result.content}"}

    def _prefetch_research(self, user_text: str, emit) -> dict:
        kind = "news" if re.search(r"\b(news|today|headlines|happening|this week)\b", user_text, re.I) else "web"
        emit(ToolActivity("web_search", "start", user_text[:80]))
        result = self.tools.run("web_search", {"query": user_text, "kind": kind,
                                               "recency": "week" if kind == "news" else "any"})
        emit(ToolActivity("web_search", "done", result.summary, result.ok))
        if not result.ok:
            return {"role": "system", "tool": "web_search", "content": f"A web search for this failed ({result.content}). Tell the user "
                                                 "you couldn't reach current sources; don't invent current events."}
        return {"role": "system", "tool": "web_search", "content": "Fresh web results fetched for this question (answer from these, "
                                             "and list the sources you used as markdown links):\n\n" + result.content}

    # ------------------------------------------------------------------ #
    # Confirmations, offline                                               #
    # ------------------------------------------------------------------ #

    def _resolve_pending(self, pending: PendingAction, yes: bool, text: str, emit, started: float) -> TurnResult:
        self._pending = None
        if pending.assistant:
            result = self.assistant.handle(text, use_llm=False)
            self._remember_turn(text, result.response)
            return self._finish(TurnResult(result.response, result.success, "confirmation",
                                           needs_confirmation=bool(result.requires_confirmation)), emit, started)
        if not yes:
            reply = "Cancelled."
            self._remember_turn(text, reply)
            return self._finish(TurnResult(reply, True, "confirmation"), emit, started)
        self._set_state(AssistantState.EXECUTING)
        emit(ToolActivity("confirmed", "start", pending.question))
        outcome = pending.run() if pending.run else None
        emit(ToolActivity("confirmed", "done", outcome.summary if outcome else "", bool(outcome and outcome.ok)))
        if outcome is None:
            return self._finish(TurnResult("Done.", True, "confirmation"), emit, started)
        if not self.providers.available():
            reply = outcome.content[:600]
            emit(Delta(reply))
            self._remember_turn(text, reply)
            return self._finish(TurnResult(reply, outcome.ok, "confirmation"), emit, started)
        note = {"role": "system", "content": f"The user confirmed: {pending.question} It has now run. Result:\n"
                                             f"{outcome.content}\nTell the user what happened, briefly."}
        return self._model_turn(text, emit, started, injected=[note])

    def _offline(self, text: str, emit, started: float, reasons: str | None = None) -> TurnResult:
        """No model can answer: run real commands, and be honest about the rest."""
        reasons = reasons or self.providers.explain_unavailable()
        result = self.assistant.handle(text, use_llm=False)
        if result.success or result.requires_confirmation or "recognis" not in result.response.lower():
            emit(Delta(result.response))
            self._remember_turn(text, result.response)
            return self._finish(TurnResult(result.response, result.success, "command",
                                           needs_confirmation=bool(result.requires_confirmation)), emit, started)
        reply = (f"My language model is offline, so I can't answer that properly. {reasons} "
                 "Direct commands like 'open Chrome' still work.")
        emit(Delta(reply))
        self._set_state(AssistantState.ERROR)
        return self._finish(TurnResult(reply, False, "offline"), emit, started, record=False)

    # ------------------------------------------------------------------ #
    # Context                                                              #
    # ------------------------------------------------------------------ #

    def _system_prompt(self, profile: PersonalityProfile, user_text: str) -> str:
        now = datetime.now().astimezone()
        env = (f"## Environment\nNow: {now.strftime('%A %d %B %Y, %H:%M')} ({now.tzname()}). "
               f"PC: {platform.system()} {platform.release()}. File tools understand desktop, documents and "
               "downloads as folder names. Use the user's name only if they've told you it. Reply in English "
               "unless the user writes in another language.")
        project = getattr(getattr(self.assistant, "context", None), "last_project", None)
        if project:
            env += f" Current project: {project}."
        memories = self.memory.relevant(user_text + " " + self._last_user_text())
        mem = ("## What you remember about the user\n" + "\n".join(f"- {k}: {v}" for k, v in memories.items())
               if memories else "## What you remember about the user\n(nothing relevant saved)")
        if not self.memory.enabled:
            mem = "## Memory\nThe user has switched long-term memory off. Don't call remember."
        summary = f"## Earlier in this conversation (summary)\n{self.summary}" if self.summary else ""
        directive = profile.turn_directive(self._rng)
        habits = style_corrections([m["content"] for m in self.history if m["role"] == "assistant"])
        if habits:
            directive += " " + " ".join(habits)
        return "\n\n".join(p for p in (profile.persona_prompt(), _GUIDE, env, mem, summary, directive) if p)

    def _window(self, provider) -> list[dict]:
        """Recent history that fits the budget; older turns are summarised in the background."""
        del provider  # one budget for every provider (see below)
        # Budgets are in characters (~4 per token). Every request re-sends this history, and free
        # tiers count tokens per minute (Groq: 8,000/min per model), so it stays small; older
        # context lives in the rolling summary. Measured: a 28k budget exhausted Groq in ~10 turns.
        budget = 9000
        out: list[dict] = []
        used = 0
        latest = len(self.history) - 2           # the last exchange is kept whole
        for index in range(len(self.history) - 1, -1, -1):
            msg = self.history[index]
            content = str(msg.get("content") or "")
            if index < latest and msg["role"] != "user" and len(content) > 800:
                msg = {**msg, "content": content[:800] + " …[trimmed]"}
                content = msg["content"]
            size = len(content) + 40
            if used + size > budget and len(out) >= 2:
                break
            out.append(msg)
            used += size
        out.reverse()
        while out and out[0]["role"] != "user":       # never start mid-exchange
            out.pop(0)
        return out

    def _remember_turn(self, user_text: str, reply: str, tool_exchange: list[dict] | None = None) -> None:
        self.last_reply = reply
        self.history.append({"role": "user", "content": user_text})
        if tool_exchange:
            # Keep a compact trace of what the tools found, for follow-ups ("open the second one").
            found = [m["content"][:700] for m in tool_exchange if m.get("role") == "tool" and m.get("content")]
            if found:
                self.history.append({"role": "system", "content": "Tool results behind your next reply (for follow-ups):\n"
                                                                  + "\n---\n".join(found)[:2000]})
        self.history.append({"role": "assistant", "content": reply})
        if self.history and len(self.history) > 30:
            self._summarize_async()
        self.memory.save_conversation(self.summary, self.history)

    def _summarize_async(self) -> None:
        if self._summarizing:
            return
        cut = len(self.history) - 16
        while cut > 0 and self.history[cut]["role"] != "user":
            cut -= 1
        if cut <= 0:
            return
        old, self.history = self.history[:cut], self.history[cut:]
        self._summarizing = True

        def work() -> None:
            try:
                transcript = "\n".join(f"{m['role']}: {str(m.get('content'))[:600]}" for m in old)
                prompt = [{"role": "system", "content": "Summarise this conversation for your own future reference: "
                                                        "facts about the user, decisions, open tasks, topics. "
                                                        "Under 150 words, plain sentences."},
                          {"role": "user", "content": f"Previous summary:\n{self.summary or '(none)'}\n\nNew part:\n{transcript}"}]
                for provider in self.providers.available():
                    try:
                        self.summary = provider.complete(prompt, max_tokens=300) or self.summary
                        break
                    except ProviderError as err:
                        self.providers.fail(err)
                else:
                    self.summary = (self.summary + " " + " / ".join(
                        str(m.get("content"))[:80] for m in old if m["role"] == "user"))[-1500:]
                self.memory.save_conversation(self.summary, self.history)
            finally:
                self._summarizing = False

        threading.Thread(target=work, name="summarise", daemon=True).start()

    def _last_user_text(self) -> str:
        for msg in reversed(self.history):
            if msg["role"] == "user":
                return str(msg["content"])
        return ""

    # ------------------------------------------------------------------ #
    # Helpers                                                              #
    # ------------------------------------------------------------------ #

    def _set_state(self, state: AssistantState) -> None:
        try:
            self.assistant.state.set(state)
        except Exception:
            pass

    def _finish(self, result: TurnResult, emit, started: float, *, first_token: float | None = None,
                record: bool = True) -> TurnResult:
        del record  # history is recorded by the caller; the flag documents intent at call sites
        result.total_s = round(time.perf_counter() - started, 3)
        if first_token is not None:
            result.first_token_s = round(first_token, 3)
        if result.ok and result.source != "offline":
            self._set_state(AssistantState.SUCCESS)
        logger.info("AURA [%s %s %s] first=%.2fs total=%.2fs: %r", result.source, result.provider, result.model,
                    result.first_token_s or -1, result.total_s, result.text[:200])
        try:
            self.assistant._audit.record("[brain] " + self._last_user_text()[:200], result.source, result.ok, result.text[:300])
        except Exception:
            pass
        emit(result)
        return result


def _brief_args(args: dict) -> str:
    parts = []
    for k, v in args.items():
        v = str(v).replace("\n", " ")
        parts.append(f"{k}={v[:60]}{'…' if len(v) > 60 else ''}")
    return ", ".join(parts)[:160]


_DIRECT_INTENTS = frozenset({
    "OPEN_APPLICATION", "CLOSE_APPLICATION", "OPEN_BROWSER", "OPEN_FOLDER", "OPEN_PROJECT", "OPEN_SETTINGS",
    "OPEN_WEBSITE", "OPEN_YOUTUBE", "SEARCH_YOUTUBE", "OPEN_MEMORY_PATH", "MEDIA_PLAY", "MEDIA_PAUSE", "MEDIA_NEXT",
    "MEDIA_PREV", "MUTE", "UNMUTE", "SET_VOLUME", "VOLUME_UP", "VOLUME_DOWN", "SET_TIMER", "SET_REMINDER",
    "START_FOCUS", "LOCK_PC", "TAKE_SCREENSHOT", "SWITCH_WINDOW", "SHUTDOWN", "RESTART", "SIGN_OUT",
    "GIT_STATUS", "GIT_BRANCH", "GIT_CHECKOUT", "GIT_COMMIT", "GIT_PULL", "GIT_PUSH", "GIT_COMMAND", "GITHUB_MINE",
    "GITHUB_REPO", "RUN_TESTS", "START_DEV_SERVER", "ADD_TASK", "LIST_TASKS", "CLEAR_TASKS", "SAFE_MODE_ON",
    "SAFE_MODE_OFF", "CREATE_FOLDER", "DELETE_FILE", "MOVE_FILE", "RENAME_FILE", "CHECK_BATTERY", "CHECK_STORAGE",
    "CHECK_IP", "CHECK_NETWORK", "TOP_PROCESSES", "CHECK_WEATHER", "CALENDAR_DAY", "CALENDAR_NEXT",
    "DAILY_BRIEFING", "LIST_WORKFLOWS", "SHOW_HISTORY", "READ_CLIPBOARD",
})
"""Unambiguous actions and live readings skip the model. Memory, finding/creating files, web
search and the clock go through it, where the parser's guesses misfire most."""

class _FreshInfo:
    """Does a message ask about the world as it is now? ("today" alone isn't enough:
    "how's it going today?" is small talk — measured, it once triggered a sports-news recital.)"""

    _STRONG = re.compile(r"\b(?:news|headlines|latest|newest|just (?:released|announced)|price of|stock price|"
                         r"share price|exchange rate|score|who won|election|release date|launched|announced)\b", re.I)
    _WHEN = re.compile(r"\b(?:today|tonight|this (?:week|month|year)|recent(?:ly)?|current(?:ly)?|right now|"
                       r"these days|20[2-9]\d)\b", re.I)
    _WORLD = re.compile(r"\b(?:happening|going on (?:in|with|at)|in the world|industry|market|economy|weather|"
                        r"game|match|tournament|war|government|minister|president|company|companies|stocks?|"
                        r"crypto|bitcoin|release|update|version|trend(?:s|ing)?|event|ai\b)", re.I)
    _SMALL_TALK = re.compile(r"\b(?:how(?:'s| is| are)? (?:it going|you|things|your day)|how have you been|"
                             r"what(?:'re| are) you (?:doing|up to)|my day)\b", re.I)

    def search(self, text: str) -> bool:
        if self._SMALL_TALK.search(text):
            return False
        return bool(self._STRONG.search(text) or (self._WHEN.search(text) and self._WORLD.search(text)))


_WANTS_FRESH = _FreshInfo()


_SYSTEM_QUESTION = re.compile(r"\b(?:cpu|ram|memory|gpu|battery|disk space|storage|uptime|processes)\b.*"
                              r"\b(?:using|usage|used|left|status|load|level|running|hogging)\b|"
                              r"\b(?:system status|how(?:'s| is) my (?:pc|computer|laptop|system))\b", re.I)
_WRITE_LITERAL = re.compile(r"\b(?:save|write|create|make)\s+(?:a\s+)?(?:new\s+)?(?:text\s+)?file\s+(?:at|to|in|called|named)\s+"
                            r"(\S+)\s+(?:containing|that says|with)(?:\s+the)?(?:\s+(?:text|words?|content|line))?"
                            r"\s*:?\s*(.+)$",
                            re.I | re.S)
_FIND_FILES = re.compile(r"\bfind (?:me )?(?:the |my |all )?(?:files?|documents?|pdfs?)\s+(?:named|called|matching|like)\s+"
                         r"(\S+)(?:\s+(?:in|under|inside)\s+(.+))?", re.I)
_ABOUT_THIS_PC = re.compile(r"\b(?:my|this|the) (?:pc|computer|laptop|system|machine|battery|cpu|ram|memory|disk|"
                            r"storage|gpu|files?|folders?|downloads|desktop|documents|project|code|repo|screen)\b|"
                            r"\bsystem status\b|\b(?:cpu|ram|memory|gpu|battery|disk)\b.*\b(?:using|usage|used|left)\b|"
                            r"\bam i using\b", re.I)


class StyleFilter:
    """Sentence-level shaping of the model's stream before it is shown and spoken.

    Holds text until a sentence ends, then drops the stock assistant filler
    the persona forbids ("How can I assist you today?", "Let me know if...",
    "Feel free to..."), which smaller models produce regardless of
    instructions. Code blocks pass through untouched.
    """

    _FILLER = re.compile(
        r"^\s*(?:(?:is there )?(?:anything else )?(?:how )?(?:can|may) i (?:help|assist)(?: you)?"
        r"(?: with anything else| today| further)?|(?:just |please )?let me know\b.*|feel free to .*|"
        r"i hope (?:this|that) helps.*|(?:that'?s a )?great question.*|as an ai(?: language model)?,?.*|"
        r"happy to help.*|if you (?:have|need|want) (?:any|anything)\b.*|.*\bjust let me know\b.*|"
        r".*\bfeel free to (?:ask|reach out|let me know|share|tell)\b.*|"
        r"don'?t hesitate to .*|how does that sound\??|glad to be of (?:service|help|assistance).*|"
        r"if anything else comes up.*|i'?m (?:always )?here (?:if|whenever) you need.*|"
        r"(?:always )?happy to assist.*|at your service.*)"
        r"[.!?]?\s*$", re.I)

    def __init__(self) -> None:
        self._buf = ""
        self._in_code = False

    def feed(self, text: str) -> str:
        self._buf += text
        if not self._in_code:
            # Models sometimes glue sentences ("I'm here.Glad to…"); restore the space.
            self._buf = re.sub(r"([a-z]{2}[.!?])([A-Z][a-z])", r"\1 \2", self._buf)
        out = []
        while True:
            if self._in_code:
                end = self._buf.find("```")
                if end == -1:
                    out.append(self._buf)
                    self._buf = ""
                    break
                out.append(self._buf[:end + 3])
                self._buf = self._buf[end + 3:]
                self._in_code = False
                continue
            fence = self._buf.find("```")
            m = re.search(r"[.!?](?=\s)|\n", self._buf)
            if fence != -1 and (m is None or fence < m.start()):
                out.append(self._clean(self._buf[:fence]) + "```")
                self._buf = self._buf[fence + 3:]
                self._in_code = True
                continue
            if m is None:
                break
            cut = m.end()
            out.append(self._clean(self._buf[:cut]))
            self._buf = self._buf[cut:]
        return "".join(out)

    def flush(self) -> str:
        rest, self._buf = self._buf, ""
        return rest if self._in_code else self._clean(rest)

    def _clean(self, sentence: str) -> str:
        if len(sentence.strip()) < 160 and self._FILLER.match(sentence.strip()):
            return "\n" if sentence.endswith("\n") else ""
        return _plain_math(sentence) if "\\" in sentence else sentence


_LATEX = ((re.compile(r"\\\[|\\\]|\\\(|\\\)|\$\$"), ""),
          (re.compile(r"\\(?:text|mathrm|mathbf|textbf|operatorname)\{([^{}]*)\}"), r"\1"),
          (re.compile(r"\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}"), r"\1 / \2"),
          (re.compile(r"\\sqrt\{([^{}]*)\}"), r"sqrt(\1)"),
          (re.compile(r"\\(?:times|cdot)"), "×"), (re.compile(r"\\approx"), "≈"), (re.compile(r"\\leq?"), "≤"),
          (re.compile(r"\\geq?"), "≥"), (re.compile(r"\\neq"), "≠"), (re.compile(r"\\pi\b"), "π"),
          (re.compile(r"\\(?:quad|,|;|!)"), " "))


def _plain_math(text: str) -> str:
    """LaTeX the screen can't render and the voice can't read → plain maths."""
    for pattern, repl in _LATEX:
        text = pattern.sub(repl, text)
    return re.sub(r"[ \t]{2,}", " ", text)
