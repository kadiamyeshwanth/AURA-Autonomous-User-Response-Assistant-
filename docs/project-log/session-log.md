# Session Log

Newest first. Each entry records what changed, how it was verified, and what
is next. The full roadmap is at the bottom.

---

## 2026-09-18 — Week 3: offline voice pipeline

### One microphone owner

`aura/voice/audio.py` — `AudioManager` opens a single sounddevice stream at
the device's native rate and hands out 30 ms frames resampled to 16 kHz.
The wake-word loop and the Start button both consume from it, so the two
capture stacks that used to fight over the device (PyAudio + sounddevice;
the `'NoneType' … close` and `-9988 Stream closed` errors in the logs) are
gone, and a command can no longer be captured twice.

### Wake word, endpointing, transcription

- `wake_word.py` — Vosk keyword spotting with the grammar
  `["aura", "hey aura", "[unk]"]`. Fires only on a final hypothesis that is
  exactly the wake phrase: "or a" is phonetically "aura", so "or a coffee"
  (→ `aura [unk]`) and partial-result flicker on "our car" are rejected. The
  interaction is therefore: say "AURA", pause, hear "Yes?", speak.
- `endpointer.py` — energy VAD with adaptive noise floor, 300 ms pre-roll,
  800 ms silence end, 10 s cap, 5 s start timeout.
- `speech_to_text.py` — Whisper `base.en` via faster-whisper (loads in the
  background; fully offline once cached), Vosk full-vocabulary, and Google
  as last resort. `stt_engine` setting: auto | whisper | vosk | google.
- `listener.py` — `VoiceListener`: wake → "Yes?" (mic muted while speaking)
  → capture → transcribe; `capture_once()` for push-to-talk; a wall-clock
  deadline so a dead microphone can never hang a capture; back to IDLE on
  timeout; `restart_audio()` when the device changes in Settings.
- `text_to_speech.py` — before/after hooks mute the listener, so the
  greeting "I'm AURA" no longer triggers the wake word from the speakers.
- `main.py` — wires the stack; models live in `AURA_HOME/models` and are
  downloaded on first launch (Vosk 41 MB, Whisper ~145 MB). Greeting now
  matches the time of day.

### Verification

- Synthesized speech (Windows SAPI) through the real models: "Aura" and
  "Hey Aura" detected; "Open the calculator please", "Or a coffee" rejected;
  Whisper transcribed "Open the calculator." / "Remind me in 10 minutes to
  call mom." exactly, < 1 s warm.
- Full chain with the real Vosk + Whisper on a scripted mic:
  wake → "Yes?" → capture → "Open the calculator."
- Real microphone: 32 frames/s of 480 samples, as designed.
- `python main.py --dry-run` boots: microphone open, wake word ready,
  Whisper ready, no network call for the cached model.
- 84 tests (voice tests skip when the Vosk model isn't installed, e.g. CI).

### Removed

PyAudio is no longer a dependency (`test_mic.py`, a scratch file, still
imports it). Google is no longer used for wake-word detection at all.

### Next (Week 5 in the schedule)

In-process TTS with a speech queue and amplitude output for lip sync;
robustness (single instance, crash guard, "already open" detection);
then packaging.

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
| 3 | Voice: audio manager, local wake word, offline STT, ack, timeouts | done |
| 5 | In-process TTS, speech queue, lip sync, robustness (single instance, crash guard, "already open") | |
| 6 | Packaging: pyproject, PyInstaller, Inno Setup, first-run wizard, README/privacy | |
| then | Roadmap phases 2–4: project launcher, git workflow, daily briefing, screen awareness, calendar | |

Known gaps to keep in view: `tts_voice` and `theme` settings are not read
yet; the avatar's `set_mouth_open` is never driven; "AURA open chrome" said
in one breath is not captured (the wake word must be followed by a pause);
`test_mic.py` is a scratch file that still needs PyAudio; `.venv` is empty.
