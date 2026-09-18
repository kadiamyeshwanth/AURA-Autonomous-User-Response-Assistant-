# Session Log

Newest first. Each entry records what changed, how it was verified, and what
is next. The full roadmap is at the bottom.

---

## 2026-09-18 — Week 2: natural-language understanding

### Parser rewrite (`aura/nlp/intent_parser.py`)

Rebuilt around four rules: keep the user's casing, specific before generic,
questions are conversation, split compound commands only when every part is
actionable. All 28 phrases that were failing in the regression scoreboard
now pass, including every example from the project spec; the PASSING table
grew from 40 to 90 phrases.

### Context and slots

`ConversationContext` resolves "this file / it / that" to the last path an
action touched and "forget that" to the last remembered key. Create
folder/file honour a location ("inside my Projects folder"). "Open my
project" finds a remembered path under several spellings and "open my
resume" falls back to a file search. Reminders accept clock times. A
remembered browser preference is used for "open my browser".

### Confirmation flow

"yes please" / "no thanks" / "go ahead" are understood; an unrelated command
cancels a pending confirmation instead of re-asking forever (previously the
assistant was stuck until the user said yes or no). Rename/move without a
destination and unknown target folders are refused before the prompt.

### LLM fallback (`aura/nlp/llm_intent.py`)

When the parser returns UNKNOWN for request-like text, the local Ollama
model classifies it with constrained JSON output. Guesses that change state
are read back before running; read-only ones run directly. Both chat
backends now see the shared short-term history including action results.

Live check against gemma3: 13/16 unseen paraphrases classified correctly,
all questions kept as conversation, ~3.5 s per call.

### Verification

`python -m unittest discover -s tests` — 70 tests pass in ~1 s. Live
end-to-end run through `Assistant` with the real model in an isolated home.

### Next (Week 3 — voice, planned as "Weeks 4–5" in the original schedule)

Single audio manager owning the microphone (fixes the stream errors in the
logs and duplicate command capture), local wake word (openWakeWord), offline
speech-to-text (faster-whisper), VAD end-pointing, "Yes?" acknowledgement,
reset to IDLE when the command times out, then in-process TTS with a speech
queue and amplitude-driven lip sync.

---

## 2026-09-18 — Week 1: safety, repository, test isolation

- `git init`, `.gitignore`, `.gitattributes` (LF), GitHub Actions CI.
- Security holes closed: unknown app names are discovered without launching
  and confirmed by exact target; executables under `C:\Windows` refused;
  `dry_run` in every module; graceful close with protected shell processes;
  git commands validated token by token; find-file never launches
  executables; `CLEAR_TASKS` requires confirmation.
- Tests isolated via `AURA_HOME` and `tests/support.py`; suite went from
  ~10 s (probing Ollama/OpenAI, writing to the real audit log) to 0.5 s.
- `tests/test_parser_regression.py` created as the scoreboard: 40 passing,
  28 known failures.

---

## 2026-09-17 — Environment and first desktop run

Installed python.org CPython 3.12.10, configured the workspace interpreter,
ran the (then Tkinter) desktop shell in dry-run. Baseline: 18 tests, 16
passing. Documented the code in `architecture.md` (since rewritten).

---

## Roadmap to a public v1.0

| Week | Theme | Status |
|---|---|---|
| 1 | Safety, git, test isolation, CI | done |
| 2 | Hybrid NLU: parser rewrite, context, LLM fallback | done |
| 3–4 | Voice: audio manager, local wake word, offline STT, ack, timeouts | next |
| 5 | In-process TTS, speech queue, lip sync, robustness (single instance, crash guard, "already open") | |
| 6 | Packaging: pyproject, PyInstaller, Inno Setup, first-run wizard, README/privacy | |
| then | Roadmap phases 2–4: project launcher, git workflow, daily briefing, screen awareness, calendar | |

Known gaps to keep in view: `wake_word`, `tts_voice`, `theme` settings are
not read yet; the avatar's `set_mouth_open` is never driven; the wake-word
loop streams microphone audio to Google; `test_mic.py` is a scratch file;
`.venv` is empty.
