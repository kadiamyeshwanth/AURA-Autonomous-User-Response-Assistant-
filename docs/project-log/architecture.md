# TARS Architecture Reference

Updated 2026-09-19 after roadmap Phase 4 (planner, notes, safe mode, API).

## The path of one utterance

```
text, voice (Whisper) or POST /command
  → Brain.respond (tars/brain/brain.py)           one turn at a time, cancellable
      1. personality dials ("set humor to 60%")   → instant reply
      2. pending yes/no                            → run or cancel the held action
      3. direct command (parser hit on an allowlisted, unambiguous intent)
             → Assistant.handle(use_llm=False)    → its answer, success or honest failure
      4. language model, streaming, with tools (ProviderManager: Groq → Ollama → …)
             system prompt = persona + guide + environment + relevant memories + summary
                             + this turn's humor/sarcasm directive
             local model only: clear lookups (system status, file search, fresh news) run first
             tool calls → ToolRegistry → results → model again (≤ 6 rounds)
             StyleFilter: drops chatbot filler, LaTeX → plain maths, per sentence
             honesty guards: unbacked action/lookup claims get a spoken correction
      (no model reachable → direct commands still run; otherwise an honest "offline" reply)
  → events: Delta (text) · ToolActivity · TurnResult (timings, provider)
  → MainWindow: transcript (markdown) + SentenceChunker → Speaker stream (Kokoro) → TARS state
```

Inside the command system (`Assistant.handle`):

```
  → WorkflowRegistry.match / PluginRegistry.match / IntentParser.parse_multiple
  → (use_llm) LLMPlanner / LLMIntentClassifier for UNKNOWN requests (legacy path; the brain passes use_llm=False)
  → CommandPlanner → _execute_intent → _resolve_references → _preflight → SecurityPolicy → action module
  → ActionResult (UNKNOWN → "I don't recognise that as a command"; conversation is the brain's job)
```

`AssistantState` moves IDLE → THINKING → EXECUTING → SUCCESS/ERROR → SPEAKING → IDLE.

## Brain (`tars/brain`)

- `providers.py` — `Provider` (OpenAI-compatible Chat Completions, streaming,
  tool calls accumulated from deltas; presets groq/openai/gemini/custom;
  one HTTP client per provider, no SDK retries) and `OllamaProvider` (native
  `/api/chat`: `num_ctx` 8192 instead of the 4096 default that silently
  truncated TARS's prompt, `keep_alive` 10 min, `warm_up()`). Errors are
  classified (`auth`, `quota`, `rate_limit`, `network`, `timeout`, `model`,
  …) with per-kind cooldowns; `ProviderManager` skips unconfigured/cooling
  providers and explains why none is available. Keys come only from
  environment variables (`GROQ_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`,
  `TARS_LLM_API_KEY`) and are never logged.
- `brain.py` — the conversation manager described above; history window by
  character budget (9k local, 28k cloud), older turns summarised in the
  background into `summary`; conversation saved to `conversation.json`.
- `tools.py` — `computer` (plain-English command → command system, so its
  policy and confirmations apply), `system_status`, `web_search`,
  `read_webpage`, `find_files`, `list_folder`, `read_file` (text, code, PDF
  via pypdf, DOCX), `write_file` (new files in the user's folders run;
  overwrite/append/outside ask), `run_command` (PowerShell: read-only
  allowlist runs, chaining/everything else asks, destructive patterns are
  refused), `remember` / `forget` / `list_memories`.
- `research.py` — DuckDuckGo via `ddgs` (backends auto → yahoo → google;
  measured that single backends return nothing at times), page fetch with
  readable-text extraction; private/loopback addresses refused (no SSRF into
  the LAN or TARS's own API).
- `memory.py` — one store with the command system (`memory.json`), BM25
  retrieval of relevant items (whole store when ≤ 8), secrets refused,
  `memory_enabled` switch.

## Core (`tars/core`)

- `assistant.py` — `Assistant`, the orchestrator described above. Also owns the
  confirmation state machine (`_confirmation_decision`, `_handle_confirmation`):
  polite yes/no forms are understood, and any unrelated command cancels a
  pending confirmation instead of re-asking forever. LLM-derived intents that
  change state are read back ("I think you want me to …") before they enter
  the normal path.
- `command_planner.py` — runs a list of intents in order, stops at the first
  confirmation request (keeping `remaining` so the assistant resumes after
  the answer), merges responses.
- `context.py` — `ConversationContext`: the last path an action touched,
  the last remembered memory key, and the current project (persisted as the
  "current project" memory).
- `describe.py` — `describe_intent`: one human phrase per intent, used for
  read-backs.
- `models.py` — `AssistantState`, `RiskLevel`, frozen `Intent`
  (`name, application, query, key, value, destination`) and `ActionResult`.
- `state_manager.py` — observable current state; listener errors are swallowed.
- `audit.py` — append-only `logs/commands.jsonl` with API-key/password masking.
- `logger.py` — console + rotating file log under `TARS_HOME/logs`.

## Understanding (`tars/nlp`)

- `intent_parser.py` — `IntentParser`. Rules are ordered by specificity:
  dangerous → meta → memory management → system queries → system control →
  volume → productivity → web → media → browser → folders → files → developer
  → close → recall → window switch → "open my …" → known applications →
  generic open. Matching is case-insensitive; slot values come from the
  original text. Known apps only fire after an open verb or as a bare name.
  Compound commands split on and/then/also/commas only when every part is
  actionable. Wake-word mishearings (Yara, Hara, Ara, Aaram) are stripped.
- `llm_intent.py` — `LLMIntentClassifier`. Asks Ollama for constrained JSON
  (`{intent, application, query, key, value, destination, confidence}`,
  all keys required so small models emit slots). Validates the intent against
  a fixed allow-list, drops slots the intent doesn't use, requires the slot
  the intent needs, normalises app names through the parser's alias map and
  bare numbers into minutes. `looks_like_command` is a cheap gate so chat
  never waits on the model.

## Safety (`tars/security/policy.py`)

Three tiers: `_SAFE` runs, `_CONFIRM` asks (the "convenience" subset can be
relaxed with the `confirm_dangerous_actions` setting), `_ALWAYS_CONFIRM` and
`_HIGH_RISK` always ask. Confirmation messages name the target. Unknown app
launches are `OPEN_DISCOVERED_APPLICATION`, always confirmed.

## Actions (`tars/actions`)

All return `ExecutionResult(success, response, path)`; `path` lets the
assistant remember what was touched. Every module honours `dry_run`.

- `applications.py` — known allow-list launch (single-window apps that are
  already running are brought to the front instead of started again; a
  launch that exits non-zero within 0.8 s is reported); `discover()`
  resolves unknown names without launching (refuses executables under `C:\Windows`, ranks
  Start Menu shortcuts exact > prefix > substring, skips uninstallers);
  `launch()` runs a `DiscoveredApplication`.
- `browser.py` — default browser, web search, YouTube.
- `folders.py` — the six standard user folders.
- `files.py` — create (with a resolved parent location), find (by name or
  extension word; single document/media hits open, executables never do),
  recent files, rename, move, delete via `send2trash`.
- `system.py` — screenshot, battery, storage, time, lock, settings, shutdown,
  restart, sign out.
- `media.py` — volume/media keys via PowerShell SendKeys, absolute volume via pycaw.
- `window_manager.py` — graceful close (no `/F`), protected shell processes,
  word-level name matching.
- `desktop.py` — clipboard, network, IP, top processes (primed CPU sampling),
  switch window.
- `developer.py` — git status, token-validated read-only git commands,
  branch/checkout/commit/push/pull (validated, confirmed), terminal.
- `projects.py` — find a project by name under the project roots; open in
  VS Code or Explorer.
- `weather.py` — Open-Meteo geocoding + today's forecast.
- `calendar.py` — iCal feed (URL or file) → today/tomorrow/next event, with
  recurrence expansion and a 10-minute cache.
- `github.py` — GitHub pages from the current project's `origin` remote.
- `screen.py` — screenshot of the active window/screen → local vision model
  (Ollama) → answer. Never OpenAI.
- `productivity.py` — timers, reminders (duration or clock time), focus
  sessions, task list.

## Knowledge (`tars/knowledge`) and API (`tars/api`)

`KnowledgeIndex` chunks text/code files (30 lines, 6 overlap) and ranks
with BM25; `KnowledgeAction.search/ask` speak results, `ask` grounding the
local model on the top passages. `ApiServer` is a `ThreadingHTTPServer`
with a bearer token, serialising commands through the assistant.

## Plugins (`tars/plugins`)

`Plugin(name, patterns, handle, description, risk)` declared in
`~/.tars/plugins/*.py`; `PluginRegistry` loads them, `Assistant.handle`
matches them after workflows and runs them through the policy as `PLUGIN`
(safe) or `PLUGIN_CONFIRM`. Handlers get a `PluginContext` (recall,
remember, setting, dry_run).

## Conversation (`tars/conversation`)

- `ollama.py` — `OllamaClient` for the features that still call Ollama
  directly: screen questions (vision model), note answers, and the
  command system's legacy intent guesser. Conversation itself is the
  brain's (`tars/brain`).

## Memory (`tars/memory`)

- `short_term.py` — deque of user/assistant turns; also the history fed to
  the chat models (so action results are visible to them).
- `long_term.py` — `TARS_HOME/memory.json`, keys lower-cased, values as typed.
  `Assistant._recall_path` tolerates "folder/project/path" suffixes.
- `storage.py` — atomic JSON read/write.

## Voice (`tars/voice`)

```
AudioManager (one sounddevice stream, 30 ms frames @ 16 kHz)
  → VoiceListener thread
      idle:    WakeWordDetector.feed(frame)      Vosk, grammar ["tars", "hey tars", "[unk]"]
      wake:    speak("Yes?") with the mic muted → Endpointer trims one utterance
      capture: Transcriber.transcribe(audio)     Whisper base.en (+ technical vocabulary prompt) → Vosk → Google
      speaking: only the wake word is checked    → barge-in: stop speech, capture
      → on_command(Transcription)                → MainWindow → Brain
```

- `audio.py` — `AudioManager`: the only microphone owner. Opens the device at
  its native rate, resamples to 16 kHz, queues frames; `drain()` after TARS
  speaks. Device listing/resolution lives here.
- `endpointer.py` — energy VAD with adaptive noise floor, pre-roll, silence
  end, max length and start timeout.
- `wake_word.py` — Vosk keyword spotting. Fires only when a *final*
  hypothesis is exactly the wake phrase ("or a" sounds like "tars", so
  "or a coffee" → `tars [unk]` is rejected). Downloads the model on first
  use.
- `speech_to_text.py` — `Transcriber` protocol with Whisper (offline, loads
  in the background, fully offline once cached), Vosk and Google
  implementations; `build_transcriber` picks by the `stt_engine` setting.
- `listener.py` — `VoiceListener`: wake → ack → capture → transcribe, plus
  `capture_once()` for the Start button, `mute()/unmute()` around TTS,
  `restart_audio()` when the device changes, timeouts back to idle.
- `text_to_speech.py` — `Speaker`: a synthesis thread renders the next
  sentence while the playback thread plays the current one through one open
  output stream; a reply is a *group* (`stream()` → `feed()` … `close()`), so
  the mic is muted for the whole reply, not per sentence; `stop()` cuts
  immediately, `pause()/resume()`. Synthesizers: `KokoroSynthesizer`
  (Kokoro-82M ONNX on CPU, 4 threads — measured fastest on the hybrid CPU;
  fixed voice blend; duration-preserving pitch shift) and `SapiSynthesizer`;
  PowerShell SAPI as the last resort.
- `speech_text.py` — `to_speech()` (markdown, code, links off the audio;
  abbreviations, units, technical terms expanded) and `SentenceChunker`
  (first sentence out as soon as it ends; pieces kept ≤ ~110 chars because
  Kokoro is ~0.3× real time on short inputs but ~0.65× on long ones).
- `voice_fx.py` — the mechanical character chain applied to every voice.

## TARS stage (`tars/stage/`)

- `rig.py` — dimensions (height 1.0; four 0.094-wide, 0.235-deep slabs; hip
  axle at 0.78), the `Pose` (per-slab hip swing, slide, lower-section
  telescope; root position/yaw; screen drive) and `build_parts(pose)` →
  box/cylinder parts with world matrices and materials. `lowest_point()`
  keeps TARS on the floor. Pure numpy; shared by both renderers and tests.
- `animator.py` — `TarsAnimator.tick(dt) -> Pose`. Two layers: kinematic
  locomotion moves from a queue (`Walk` compass gait with alternating
  inner/outer stance pairs and retracting swing legs, `Turn`, `Wheel`
  transform: slide to centre the axle then fan to 0/90/45/135°, `Roll`,
  `Wait`) and per-state gestures driven through under-damped springs
  (servo overshoot). Leans pivot about the feet; the lowest corner is
  planted every frame. Turns to face the camera azimuth when idle.
- `gl_view.py` — `TarsView(QOpenGLWidget)`, GL 3.3 core via PyOpenGL:
  shadow map → background → mirrored robot (planar reflection) → blended
  floor → robot. Orbit camera; emits `failed` if GL can't initialise.
- `shaders.py` — GGX lighting, analytic studio environment (softboxes),
  rounded-box normals for bevels, procedural brush grain/grooves/bolts/
  vents/grime, PCF shadows, ACES tone map.
- `screens.py` — `ScreenPainter`: the four slab displays drawn with
  QPainter into a 480×192 atlas per state (telemetry, mic meter, scan,
  waveform + reply ticker).
- `fallback_view.py` — same rig/animator projected with numpy and filled
  with QPainter; used automatically when OpenGL fails.

## Personality (`tars/personality/`)

`PersonalityProfile` (humor, sarcasm, honesty, professionalism 0–100;
`response_length`, `formality`) → `persona_prompt()` (style guide written as
tone descriptions, not quotable lines: a 7B model copied quoted examples
verbatim) and `turn_directive()`, sampled per reply so the dials are rates
(humor 75%, professionalism 0 → ~75% of replies are told to include a joke;
tested over 2,000 samples). `handle_setting_command(text)` applies "set
humor to 60 percent", nudges, formality and detail changes; the brain
checks it first.

## UI (`tars/ui/`)

- `main_window.py` — `MainWindow`: the stage fills the window; overlays are
  the top bar (state, CPU/MEM/PWR/time, toggles), `Transcript`, the
  `ControlDrawer` (live personality, voice and stage controls) and the
  command bar (`VoiceMeter`, text input, TALK). Qt signals bridge worker
  threads (`response_ready`, `mouth_level`, `mic_level`, `notified`).
  Commands run one at a time on a worker thread. Stage phrases ("come
  here", "wheel mode") are handled locally. Esc / clicking TARS interrupts
  speech. Closing hides to the tray.
- `widgets.py`, `style.py` (one palette + stylesheet for every window, dark
  title bar), `settings_panel.py`, `first_run.py`, `system_tray.py`.

## Configuration and data

`tars/config/paths.py::tars_home()` → `~/.tars` or `$TARS_HOME`. If only the
pre-rename `~/.aura` exists it is renamed to `~/.tars` on the first call (kept
in use if the move fails). Nothing may call `tars_home()` at import time: a
module-level call once ran that migration from a test import.
Settings rewrite a saved wake word "aura" to "tars"; `utils/startup.py` and
`utils/single_instance.py` also recognise the old `AURA_Assistant` startup
entry and `AURA-Assistant-Desktop` mutex.
`tars/config/settings.py` — JSON settings with defaults; `reset_settings()`
for tests. Every key in `_DEFAULTS` is read somewhere; unknown keys in an
old config.json (e.g. the removed `avatar_*` ones) are ignored on load.
Personality: `humor`, `sarcasm`, `honesty`, `professionalism`,
`response_length`. Voice: `tts_voice`, `tts_rate`, `voice_pitch`,
`voice_character`. Window/stage: `window_visible`, `window_geometry`,
`conversation_panel`, `stage_auto_orbit`, `stage_reflections`,
`stage_floor_grid`, `stage_renderer`.

## Tests (`tests/`)

`support.IsolatedTarsTestCase` gives each test a private `TARS_HOME`, reports
Ollama unavailable and OpenAI unconfigured. `test_parser_regression.py` is
the PASSING / KNOWN_FAILURES scoreboard for the offline parser.
`test_llm_intent.py` covers the classifier with a fake Ollama.
`test_context.py` covers follow-ups, memory paths and location slots.
`test_security.py` covers every safety guarantee above.
