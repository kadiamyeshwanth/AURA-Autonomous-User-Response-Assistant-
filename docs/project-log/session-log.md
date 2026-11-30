# Session Log

Newest first. Each entry records what changed, how it was verified, and what
is next. The full roadmap is at the bottom.

---

## 2026-11-30 — Renamed AURA to TARS

- Everything renamed (user's choice, "everything" scope): UI, voice, persona,
  wake word, installer/exe, `aura/` → `tars/` package (3D robot package →
  `tars/stage/` to avoid `tars/tars/`), `TARS_*` env vars, docs. Earlier
  entries in this log keep the AURA name and paths they had at the time.
- Checked first: "tars" and "hey tars" are in the Vosk small model's
  vocabulary (Vosk warns about missing grammar words; it warned only for a
  misspelling).
- Migration: `~/.aura` → `~/.tars`, wake word "aura" → "tars", legacy startup
  entry and mutex recognised. The real data folder was moved during a test run
  by an import-time `tars_home()` call (data verified intact: settings,
  memories, 0.55 GB of models); fixed by resolving the Kokoro folder lazily and
  checking that importing every module calls `tars_home()` zero times.
- Not changed: the repository folder name (`E:\project\AURA`), the GitHub repo
  name, the installer's previous build at `%LOCALAPPDATA%\Programs\AURA` and its
  `AURA_Assistant` startup entry (still launches the old build at login).

## 2026-11-30 — Groq live, lessons from the TARS-AI community project

- Groq key verified (first token 0.09–0.39 s across gpt-oss-120b, qwen3.8-27b,
  gpt-oss-20b). Free tier: 8,000 tokens/min per model, ~2,000 prompt tokens per
  AURA request → model rotation, retry-after cooldowns, short waits instead of
  "offline", 9k-char history budget, current events always searched first.
- Studied https://github.com/TARS-AI-Community/TARS-AI (CC BY-NC 4.0, parts
  dual-licensed by AtomikSpace). **No code, keyframes or voice files were
  copied**: the licence is non-commercial, and its TARS voice is described as
  AI-generated from the film actor's portrayal. Ideas adopted, in our own
  words and code:
  - anti-patterns for sounding fake (status-report openers, reflex similes,
    movie-script drama, bouncing greetings back, milking a joke) and a
    repetition check over recent replies (`style_corrections`);
  - concrete scales: detail as sentence counts for small talk only, humor and
    sarcasm in five bands;
  - memory hygiene (stable user facts only) and follow-up/context rules;
  - body language through the torso "height" — the centre slabs sliding
    against the outer pair — not just leg swing: `TarsAnimator.gesture()`
    (laugh, bow, nod, tilt, excited, side-to-side, shrug) via the rig's slide
    joint, triggered by the exchange (`react_gesture`) or on request.
- Live testing found fabrications on every model: Groq invented a full system
  report and "today's" AI news; local and Groq models claimed saved files.
  Clear-cut lookups (system status, file search, literal file writes, current
  events) now run before any model answers, the action is not re-offered in
  the same turn, and the honesty guard learned the new phrasings. Persona no
  longer encourages "exact numbers" without a source (a model invented compile
  timings).
- Fixed the long-standing intermittent API test failure: the HTTP server
  replied to rejected POSTs without reading the body, and Windows reset the
  connection ([WinError 10053]). Reproduced before the fix, gone after.
- Real configuration, paced: 23/25; the two misses were fabrications, fixed and
  verified on the local model (Groq's quota was exhausted by the day's tests).

## 2026-11-28 — The brain: LLM, tools, memory, research, neural voice

- Diagnosis first: no LLM had ever answered. OpenAI returned
  `credit_balance_exhausted`; Ollama wasn't installed; every chat message
  fell to canned lines in `conversation/responder.py`; the OpenAI fallback
  silently cost up to ~25 s per message before that.
- Built `aura/brain/` (providers, brain, tools, research, memory) and
  rewired the window, voice, `--text` and the API to it. Installed Ollama
  0.40.18 (winget) + `qwen2.5:7b`; `pip install kokoro-onnx ddgs`; Kokoro
  model files from the kokoro-onnx v1.0 release into `~/.aura/models/kokoro`.
- Measured, and what changed because of it:
  - Ollama's default 4096-token context was nearly filled by the prompt and
    tool schemas → native `/api/chat` with `num_ctx` 8192.
  - Cold first answer 69 s → `warm_up()` at startup (2.4–11 s, background);
    only when the local model is the first choice, because with it loaded
    RAM sat at 85–96% on this 16 GB laptop and slowed everything.
  - qwen2.5:7b invented actions ("VS Code is now open" — VS Code isn't
    installed here), copied quoted persona examples verbatim, drifted into
    Chinese at temperature 0.62, and skipped tools → direct-command path,
    honesty guards, tone descriptions instead of quotable lines, local
    temperature cap 0.45, deterministic prefetch of clear lookups.
  - Kokoro: 4 intra-op threads fastest (10 threads 2.3× slower); int8 model
    *slower* on this CPU (deleted); short inputs ~0.3× real time vs ~0.65×
    for long → pieces ≤ ~110 chars; first audio 1.4–2.1 s, no gaps after the
    first piece.
  - Whisper base.en + vocabulary prompt: "Polsker SQL" → "PostgreSQL",
    "Aura" → "AURA", +0.3 s per utterance; beam size 3 was worse, kept 1.
  - ddgs single backends returned nothing for valid queries → fallback chain.
- `scripts/eval_brain.py` on the local model alone (Groq unconfigured), one
  clean run: 24/25 (the miss was a "feel free to ask" the filter then
  learned). First text 3–13 s, long technical answers 15–67 s total on a
  memory-starved 16 GB machine; direct commands 0.1–0.3 s.
- Not verified: Groq (no key yet — `python main.py --brain` and
  `scripts/eval_brain.py` will measure it); real microphone tests with an
  Indian-English speaker, background noise and barge-in on speakers (all
  STT measurements used synthetic speech).

## 2026-11-27 — TARS: 3D robot, personality dials, voice, cleanup

- New `aura/tars/` package (rig, animator, shaders, GL stage, screens,
  software fallback) replaces `aura/avatar/` (Live2D, orb, JARVIS HUD) and
  `ui/desktop_window.py` is replaced by `ui/main_window.py` + `widgets.py` +
  `style.py`. Design notes: TARS proportions from scale replicas (~2.5:1
  height to width), hip axle high on the slabs; walking and the
  eight-spoke "double rimless wheel" follow the published TARS-inspired
  locomotion work (arXiv 2510.05001).
- `aura/personality/` + rewritten offline responder; LLM prompts now come
  from one place.
- `voice/voice_fx.py` (length-preserving DSP) and SAPI XML pitch;
  `TextToSpeech.configure()` for live changes; listener reports `on_level`.
- Verified: 175 tests pass (new: `test_tars.py`, `test_personality.py`);
  `--selftest` all OK including "3D stage: OpenGL 3.3 core"; the desktop
  app starts cleanly (wake word, Whisper, mic, GL stage); window and stage
  screenshots checked for idle, speaking and wheel mode, plus the software
  renderer.
- Not done: real-voice tuning of the processing chain by ear; phoneme-level
  speech gestures; walking anywhere but along TARS's facing direction.

 — Live2D character avatar and follow-up listening

- `aura/avatar/live2d_widget.py`: `Live2DCharacter(QOpenGLWidget)` with the
  same contract as the orb (`set_state`, `set_mouth_open`). Uses `live2d-py`
  (Cubism native wrapper). Expressions per state are a per-model table;
  Haru: F06 listening, F08 thinking, F01 idle/executing, F05 success, F04
  error. Mouth from `ParamMouthOpenY`, auto blink/breath, random idle
  motions every 8 s, `Drag` to follow the cursor. Bust framing via
  `SetScale(2.5)` / `SetOffsetY(-1.5)` (settings `avatar_zoom`,
  `avatar_offset_y`). Transparent background needs an alpha-capable
  `QSurfaceFormat` set before `QApplication` (main.py). Only one GL widget
  should exist at a time.
- `aura/avatar/live2d_model.py`: downloads a sample character from the
  CubismWebSamples repo by following `model3.json` file references
  (~4 MB), into `~/.aura/models/live2d/<Name>`; never bundled (Live2D Free
  Material License).
- `DesktopWindow` picks the avatar from `avatar_style`; if the character
  fails to initialise within 2 s of showing (no GL), it swaps to the orb.
  Settings panel: style, character, zoom.
- Follow-up window (earlier today): `VoiceListener.follow_up()` after each
  spoken reply, `follow_up_seconds` setting.
- `--selftest` reports the avatar; PyInstaller spec collects `live2d` and
  `OpenGL`. 153 tests.

---

## 2026-09-19 — Installer compiled

Inno Setup 6.7.3 installed (winget, per-user). Rebuilt `dist/AURA` from the
current code (`--selftest` passes inside the bundle) and compiled
`installer/aura.iss` → `installer/Output/AURA-Setup-1.0.0b1.exe` (138 MB,
LZMA). The user installed it interactively to `E:\Appilcations\AURA`.
Build output stays git-ignored; bump the version in `aura/__init__.py`,
`pyproject.toml` and `installer/aura.iss` together for the next release.

---

## 2026-09-19 — Roadmap Phase 4: planner, notes, safe mode, API

Scope decisions: "agentic loops" became a bounded task planner over AURA's
own intents; "RAG over your files" a BM25 index (no embedding model) plus
grounded answers; the "phone companion" its prerequisite, a token-protected
HTTP API; "biometric auth" a safe mode (face/voice models are a large
dependency for weak security); Live2D was not attempted (needs a rigged
character and an OpenGL renderer).

- **Task planner** (`aura/nlp/llm_planner.py`): for UNKNOWN text with
  sequencing words, the model returns an ordered list of steps under a
  constrained schema; each step is validated like a single classification;
  the plan is read back and runs on "yes". `CommandPlanner.remaining` +
  `Assistant._plan_rest` make any chain (LLM plan or regex compound)
  resume after a mid-plan confirmation, reporting the steps already done.
  Planner runs before the single-intent classifier for such wording.
- **Safe mode** (`SAFE_MODE_ON/OFF`, persisted): only read-only intents,
  recall and conversation; guesses and plans are refused up front.
- **Knowledge** (`aura/knowledge`): line-chunked text/code files under
  `notes_roots` or the remembered "notes folder", BM25 ranking, rebuild on
  any mtime change; `NOTES_SEARCH` reports file and line, `NOTES_ASK`
  answers from the top passages via Ollama (falls back to search without
  the model). Live: a cited, correct answer from this repo's docs in 17 s.
- **HTTP API** (`aura/api`, `api_enabled`): `POST /command`, `GET /status`,
  `GET /health`; bearer token generated into `config.json`; 127.0.0.1
  unless `api_bind` changes; commands serialised through the one Assistant
  so confirmations and safe mode apply; optional `speak`.
- Settings panel: notes folders, API toggle. 147 tests.

---

## 2026-09-19 — Roadmap Phase 3: screen awareness, calendar, GitHub

- **Screen awareness** (`aura/actions/screen.py`, `DESCRIBE_SCREEN`):
  captures the active window (Pillow `ImageGrab` + `GetForegroundWindow`)
  or the whole screen, downscales to 1280 px, and asks the local
  multimodal Ollama model the user's question with the image attached.
  Local only, never OpenAI, image not stored; `screen_awareness_enabled`
  setting. The answer joins short-term history so follow-ups work. Live:
  gemma3 described the active VS Code window in 6 s (18 s for a full
  screen on first call).
- **Calendar** (`aura/actions/calendar.py`, `CALENDAR_DAY`/`CALENDAR_NEXT`):
  iCalendar feed from a private URL or `.ics` file (remembered "calendar
  link" or `calendar_ics`), parsed with `icalendar`, recurrences expanded
  with `dateutil`, UTC converted to local, all-day events first, 10-minute
  cache. Included in the daily briefing. Chosen over Google OAuth because
  it needs no app registration and works for Google, Outlook and iCloud.
- **GitHub** (`aura/actions/github.py`, `GITHUB_MINE`/`GITHUB_REPO`):
  repository slug from the current project's `origin` remote (https or
  ssh); opens repo / pulls / issues / actions, and the account's pulls,
  assigned issues and notifications. No token; `gh` is not installed.
- **Not done: phoneme lip sync.** The avatar is a procedural orb with one
  mouth-open parameter; amplitude-driven lip sync (week 5) already moves it
  in time with speech, and SAPI's viseme events would need a COM event
  sink for a difference that isn't visible on this avatar. Revisit with a
  rigged (Live2D) character.
- 128 tests; scoreboard at 120 passing phrases. New dependencies:
  `icalendar`, `python-dateutil` (added to requirements, pyproject, spec).

---

## 2026-09-19 — Roadmap Phase 2: projects, git, plugins, briefing

- **Projects** (`aura/actions/projects.py`, `OPEN_PROJECT`): name → remembered
  path → search under the remembered "projects folder", `project_roots`
  setting and the usual roots; found paths are remembered; the project
  becomes the persisted "current project" that git commands, "run the
  tests" and "start the dev server" apply to. Opens VS Code (Explorer
  fallback); "open a terminal in my X project".
- **Git workflow** (`DeveloperAction.create_branch/checkout/commit_all/
  push/pull`): all confirmed with the repository named; commit and push
  can never skip confirmation; branch names validated; missing project or
  message refused before the prompt. Tested on a real temporary repo.
- **Plugins** (`aura/plugins`): `~/.aura/plugins/*.py` defining `PLUGIN` /
  `PLUGINS` with regex patterns, a handler, and `risk` safe|confirm;
  matched after workflows, before the parser; routed through the policy
  (`PLUGIN` / `PLUGIN_CONFIRM`); broken files skipped and reported;
  handler exceptions become readable failures. Example in
  `examples/plugins/greeter.py`.
- **Weather** (`aura/actions/weather.py`, Open-Meteo, no key) using the
  remembered "city" or `weather_city`; **daily briefing** (date, weather,
  battery, tasks) on request or after the greeting when `startup_briefing`
  is on. Settings panel gained briefing and city.
- Parser: `CHECK_WEATHER`, `DAILY_BRIEFING`, project and git phrasings;
  scoreboard at 107 passing phrases. 114 tests.

Remaining roadmap items: Phase 3 (screen awareness/OCR, calendar, GitHub
integration, phoneme lip sync) and Phase 4 (agentic loops, RAG, Live2D,
phone companion, biometrics).

---

## 2026-09-19 — Week 6: packaging

- `pyproject.toml` (metadata, dependencies, `aura` entry point, ruff config);
  `aura.__version__ = "1.0.0b1"`; `CHANGELOG.md`.
- App icon drawn with Pillow (`assets/aura.ico` / `.png`), used by the window
  and tray; `asset_path()` / `builtin_skills_dir()` resolve bundled files
  from source or from a PyInstaller bundle.
- First-run wizard (`aura/ui/first_run.py`): microphone, wake word, start
  with Windows, and an honest note about the one-time model download.
- Settings panel rewritten to cover every setting: microphone, wake word,
  acknowledgement text, speech engine, voice and rate, confirmations,
  greeting, local-model fallback and model name, start with Windows, debug.
- `--selftest` imports every runtime dependency and probes devices, models
  and Ollama; `--version`.
- PyInstaller spec (`aura.spec`): one-dir build, 460 MB, collects Vosk,
  ctranslate2/faster-whisper, tokenizers, sounddevice's PortAudio, pywin32.
  SAPI uses comtypes dynamic dispatch so no generated wrappers are needed
  when frozen. Startup registration points at the exe when frozen.
- Inno Setup script (`installer/aura.iss`): per-user install to
  `%LOCALAPPDATA%\Programs\AURA`, optional desktop/startup shortcuts,
  keeps `~/.aura` on uninstall. Inno Setup is not installed on this
  machine, so the script is untested end to end.

Verification: `dist/AURA/AURA.exe --selftest` passes all seven checks
inside the frozen build; `--text` mode and the bundled "start coding"
workflow work from the exe; 94 tests.

---

## 2026-09-19 — Week 5: in-process speech, lip sync, robustness

### Speech (`aura/voice/text_to_speech.py`)

SAPI now runs in-process through comtypes: text is rendered to PCM (a 5 s
sentence in ~20 ms) and played by AURA itself through sounddevice. That
gives a queue (utterances no longer overlap), `stop()` to cut speech off,
and a loudness reading every 30 ms that drives the avatar's mouth via
`DesktopWindow.mouth_level` → `AvatarCharacter.set_mouth_open` — the lip
sync the plan's V7 asked for. `tts_voice` and `tts_rate` settings are read
(any installed Windows voice, e.g. "zira"). MME output uses low latency;
completion is signalled from the audio callback because
`finished_callback` does not fire on this host API. The PowerShell path
remains as a fallback with a simple open/close mouth.

### Endpointing in real rooms

The first microphone test ran every capture to the 10 s cap because ambient
noise (median ~310 RMS, peaks ~830) exceeded the fixed threshold. The
endpointer now seeds its floor from the level the listener tracks while
idle, follows the room's average, tolerates spikes in the trailing window,
discards starts shorter than 250 ms, and logs speech length, peak and
threshold for every capture.

### Robustness

- One desktop instance at a time (named mutex) — the same test had two
  AURAs answering because a stray background instance was still running.
- Voice loop crash guard: a transcriber, detector or callback failure logs
  and continues instead of ending voice control for the session.
- Uncaught exceptions are logged; no console handler under pythonw.
- "Chrome is already open. I brought it to the front." instead of a second
  copy, for single-window apps; a launch that exits non-zero within 0.8 s is
  reported as failed.
- Timer and reminder speech sets the SPEAKING state.

### Verification

94 tests. Live: the speaker queues, meters (max level 1.0, closes to 0.0)
and interrupts (1.3 s); three silent captures on the real microphone time
out with 0.0 s of speech; Chrome is detected as running.

### Next (Week 6)

Packaging: pyproject, PyInstaller one-dir build, Inno Setup installer,
first-run wizard (microphone, model download), README/privacy.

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
| 5 | In-process TTS, speech queue, lip sync, robustness (single instance, crash guard, "already open") | done |
| 6 | Packaging: pyproject, PyInstaller, Inno Setup, first-run wizard, README/privacy | done (installer script untested: Inno Setup not installed) |
| then | Roadmap phases 2–4: project launcher, git workflow, daily briefing, screen awareness, calendar | |

Known gaps to keep in view: the `theme` setting is not read yet; "AURA open chrome" said
in one breath is not captured (the wake word must be followed by a pause);
`test_mic.py` is a scratch file that still needs PyAudio; `.venv` is empty.
