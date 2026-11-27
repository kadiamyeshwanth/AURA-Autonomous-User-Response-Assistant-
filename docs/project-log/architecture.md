# AURA Architecture Reference

Updated 2026-09-19 after roadmap Phase 4 (planner, notes, safe mode, API).

## The path of one utterance

```
text or voice
  → Assistant.handle
      → WorkflowRegistry.match          exact-trigger YAML workflows win outright
      → PluginRegistry.match            user Python plugins (~/.aura/plugins) next
      → IntentParser.parse_multiple     deterministic regex, original casing kept
      → LLMPlanner.plan                 UNKNOWN + sequencing words → ordered steps, read back first
      → LLMIntentClassifier.classify    only if regex says UNKNOWN and the text reads like a request
      → (pending confirmation?)         yes/no/new-command handling
      → CommandPlanner                  one intent, or several in sequence
          → Assistant._execute_intent
              → _resolve_references     "this file", "it", "that" → ConversationContext
              → discovery               unknown app names → OPEN_DISCOVERED_APPLICATION
              → _preflight              refusals that need no confirmation
              → SecurityPolicy.evaluate safe / confirm / high-risk
              → _run_action             dispatch to an action module
  → ActionResult (response text, final state, optional confirmation)
  → UI shows it, TTS speaks it, StateManager drives TARS's animation
```

`AssistantState` moves IDLE → THINKING → EXECUTING → SUCCESS/ERROR → SPEAKING → IDLE.

## Core (`aura/core`)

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
- `logger.py` — console + rotating file log under `AURA_HOME/logs`.

## Understanding (`aura/nlp`)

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

## Safety (`aura/security/policy.py`)

Three tiers: `_SAFE` runs, `_CONFIRM` asks (the "convenience" subset can be
relaxed with the `confirm_dangerous_actions` setting), `_ALWAYS_CONFIRM` and
`_HIGH_RISK` always ask. Confirmation messages name the target. Unknown app
launches are `OPEN_DISCOVERED_APPLICATION`, always confirmed.

## Actions (`aura/actions`)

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

## Knowledge (`aura/knowledge`) and API (`aura/api`)

`KnowledgeIndex` chunks text/code files (30 lines, 6 overlap) and ranks
with BM25; `KnowledgeAction.search/ask` speak results, `ask` grounding the
local model on the top passages. `ApiServer` is a `ThreadingHTTPServer`
with a bearer token, serialising commands through the assistant.

## Plugins (`aura/plugins`)

`Plugin(name, patterns, handle, description, risk)` declared in
`~/.aura/plugins/*.py`; `PluginRegistry` loads them, `Assistant.handle`
matches them after workflows and runs them through the policy as `PLUGIN`
(safe) or `PLUGIN_CONFIRM`. Handlers get a `PluginContext` (recall,
remember, setting, dry_run).

## Conversation (`aura/conversation`)

- `ollama.py` — `OllamaClient`: model from settings/env, 30-second
  unavailable cache, optional JSON schema.
- `local_responder.py` — Ollama chat with the shared short-term history;
  system prompt forbids claiming actions.
- `ai_responder.py` — OpenAI Responses API, same contract, used when Ollama
  is down.
- `responder.py` — canned personality replies as the last resort.

Order in `Assistant._respond_conversation`: Ollama → OpenAI → canned.

## Memory (`aura/memory`)

- `short_term.py` — deque of user/assistant turns; also the history fed to
  the chat models (so action results are visible to them).
- `long_term.py` — `AURA_HOME/memory.json`, keys lower-cased, values as typed.
  `Assistant._recall_path` tolerates "folder/project/path" suffixes.
- `storage.py` — atomic JSON read/write.

## Voice (`aura/voice`)

```
AudioManager (one sounddevice stream, 30 ms frames @ 16 kHz)
  → VoiceListener thread
      idle:    WakeWordDetector.feed(frame)      Vosk, grammar ["aura", "hey aura", "[unk]"]
      wake:    speak("Yes?") with the mic muted → Endpointer trims one utterance
      capture: Transcriber.transcribe(audio)     Whisper base.en → Vosk → Google
      → on_command(Transcription)                → DesktopWindow → Assistant
```

- `audio.py` — `AudioManager`: the only microphone owner. Opens the device at
  its native rate, resamples to 16 kHz, queues frames; `drain()` after AURA
  speaks. Device listing/resolution lives here.
- `endpointer.py` — energy VAD with adaptive noise floor, pre-roll, silence
  end, max length and start timeout.
- `wake_word.py` — Vosk keyword spotting. Fires only when a *final*
  hypothesis is exactly the wake phrase ("or a" sounds like "aura", so
  "or a coffee" → `aura [unk]` is rejected). Downloads the model on first
  use.
- `speech_to_text.py` — `Transcriber` protocol with Whisper (offline, loads
  in the background, fully offline once cached), Vosk and Google
  implementations; `build_transcriber` picks by the `stt_engine` setting.
- `listener.py` — `VoiceListener`: wake → ack → capture → transcribe, plus
  `capture_once()` for the Start button, `mute()/unmute()` around TTS,
  `restart_audio()` when the device changes, timeouts back to idle.
- `text_to_speech.py` — `WindowsTextToSpeech`: in-process SAPI (comtypes)
  renders PCM, a worker thread plays it through sounddevice one utterance
  at a time, `on_level` reports loudness every 30 ms for lip sync,
  `stop()` interrupts; before/after hooks mute the listener. PowerShell
  SAPI is the fallback.

## TARS stage (`aura/tars/`)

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

## Personality (`aura/personality/`)

`PersonalityProfile` (humor, sarcasm, honesty, professionalism 0–100;
`response_length`) from settings → `system_prompt()` for Ollama/OpenAI and
`wants_joke()/wants_sarcasm()` for the offline `ConversationResponder`.
`handle_setting_command(text)` applies "set humor to 60 percent", nudges
("turn sarcasm down"), queries and length changes; `Assistant.handle`
checks it first.

## UI (`aura/ui/`)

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

`aura/config/paths.py::aura_home()` → `~/.aura` or `$AURA_HOME`.
`aura/config/settings.py` — JSON settings with defaults; `reset_settings()`
for tests. Every key in `_DEFAULTS` is read somewhere; unknown keys in an
old config.json (e.g. the removed `avatar_*` ones) are ignored on load.
Personality: `humor`, `sarcasm`, `honesty`, `professionalism`,
`response_length`. Voice: `tts_voice`, `tts_rate`, `voice_pitch`,
`voice_character`. Window/stage: `window_visible`, `window_geometry`,
`conversation_panel`, `stage_auto_orbit`, `stage_reflections`,
`stage_floor_grid`, `stage_renderer`.

## Tests (`tests/`)

`support.IsolatedAuraTestCase` gives each test a private `AURA_HOME`, reports
Ollama unavailable and OpenAI unconfigured. `test_parser_regression.py` is
the PASSING / KNOWN_FAILURES scoreboard for the offline parser.
`test_llm_intent.py` covers the classifier with a fake Ollama.
`test_context.py` covers follow-ups, memory paths and location slots.
`test_security.py` covers every safety guarantee above.
