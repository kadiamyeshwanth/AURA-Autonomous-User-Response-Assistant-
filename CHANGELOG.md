# Changelog

## Unreleased

- **Renamed AURA to TARS** everywhere: window, tray, voice and persona, wake
  word ("TARS" / "hey TARS"; both are in the offline model's vocabulary),
  installer and executable (`TARS.exe`, `tars.spec`, `installer/tars.iss`),
  the Python package (`aura/` → `tars/`; the 3D robot package moved to
  `tars/stage/`), `TARS_*` environment variables and docs. Migration: the data
  folder `~/.aura` is moved to `~/.tars` on first start (kept in place if it
  can't be moved), a saved wake word "aura" becomes "tars", the Windows
  startup entry and single-instance lock recognise the old AURA names so the
  two can't run side by side. Older entries below keep the name they had.

- **A real brain.** Diagnosis: no language model had ever answered — the
  OpenAI key had no credit (`credit_balance_exhausted`), Ollama wasn't
  installed, and every conversational message fell through to canned
  template lines. New `aura/brain/`: streaming LLM conversation with tool
  calling over a provider layer (Groq primary, local Ollama `qwen2.5:7b`
  fallback; OpenAI, Gemini or any OpenAI-compatible endpoint by config),
  classified errors with cooldowns and automatic fallback, and an honest
  "offline" reply instead of fake answers. Tools: PC actions through the
  command system (same safety policy), files (find/list/read incl. PDF and
  DOCX, write with confirmation for overwrites), PowerShell with an
  allowlist / confirm / refuse policy, system status, web search and page
  reading with sources, memory. Clear commands skip the model (0.05 s).
- Personality engine: TARS style guide, formality dial, and a per-reply
  directive sampled from the humor/sarcasm dials so the percentages are
  real rates; a response layer drops chatbot filler and converts LaTeX;
  honesty guards correct action or lookup claims that no tool backed.
- Memory: relevant-memory retrieval, secrets refused, rolling summary,
  conversation persisted across restarts, view/delete/disable in Controls.
- Voice: Kokoro neural TTS (local, fixed original voice blend), spoken
  sentence by sentence while the reply streams (first audio ~1.4–2 s after
  the reply starts, no gaps after the first sentence), markdown/code/URLs
  kept off the audio; pause, resume, repeat, mute, stop listening,
  continuous conversation, and barge-in by saying "AURA". Whisper gets a
  technical-vocabulary prompt (fixed "PostgreSQL", "AURA" in tests) and a
  noise-hallucination filter.
- One brain for the window, voice, `--text` and the HTTP API; new
  `python main.py --brain` (live, timed provider check) and
  `scripts/eval_brain.py` (25-case live evaluation).
- Removed the template conversation backends (`responder.py`,
  `local_responder.py`, `ai_responder.py`) and their tests.
- **TARS.** AURA's interface is now a real-time 3D robot modelled on TARS
  from *Interstellar*: four articulated brushed-aluminium slabs on a hip
  axle, rendered with OpenGL 3.3 (PBR metal, studio reflections, shadows,
  reflective deck) and animated by a mechanical rig: idle servo
  adjustments, listening lean, ticking "thinking" ripple, speech gestures,
  attention snaps, a compass-gait walk and the wheel transform with
  rolling. Its four screens show state, the mic level, the voice waveform
  and the reply. Software renderer fallback without GL.
- New main window built around the robot: HUD top bar, conversation log,
  live Controls drawer, voice meter and command bar; Esc or a click
  interrupts speech; closing hides to the tray.
- TARS-style personality with humor, sarcasm, honesty and professionalism
  dials plus response length, settable by voice ("set humor to 60
  percent"). One profile drives the LLM prompt and the offline replies; no
  more "sir"/"boss".
- Voice: deepest installed voice by default, lowered pitch and an original
  mechanical processing chain; pitch, pace and character are live.
- Removed: the Live2D character, orb and JARVIS avatars, the floating
  bubble window, `live2d-py` and the unused `keyboard` dependency, the
  scratch `test_mic.py`, unused imports and the unread `theme` setting.
- Fixed: `pip install .` packaged only the top-level `aura` package; the
  OpenAI fallback could stall a reply ~25 s on a rate-limited key (now one
  bounded attempt and a 15-minute back-off); a GitHub test depended on the
  checkout having no remote; concurrent typed commands could race.

- Live2D anime character as the avatar (Haru/Hiyori/Mao/Natori samples,
  downloaded on first use), with expressions per state, lip sync, idle
  motions and cursor tracking; orb fallback.
- Follow-up window: after a spoken reply AURA keeps listening a few seconds
  without the wake word.

- Projects by name: "open my BTP project" resolves from memory or the
  project roots, remembers the path, and sets the current project.
- Git by voice: create/switch branch, commit (stages everything), push,
  pull — confirmed, naming the repository; branch names validated.
- Python plugins in `~/.aura/plugins` (`examples/plugins/greeter.py`);
  "list my plugins".
- Weather (Open-Meteo) via a remembered city; daily briefing on request or
  after the startup greeting (`startup_briefing`).
- Screen awareness: "what is this error?", "what's on my screen" answered
  from a screenshot by the local vision model (Ollama only).
- Calendar from a private iCal link or .ics file: today, tomorrow, next
  event; included in the briefing. Recurring events expanded.
- GitHub pages for the current project (repo, pull requests, issues,
  actions) and account pages, from the `origin` remote; no token.
- Task planner: multi-step requests decomposed by the local model, read
  back, and run step by step; chains resume after a mid-plan confirmation.
- Safe mode ("enter/exit safe mode"): answers only, no actions.
- Notes: local BM25 index over your text/code files; "search my notes for
  X", "ask my notes: Y" answered from the passages by the local model.
- Local HTTP API (`api_enabled`): `POST /command`, `GET /status`, bearer
  token, loopback by default.

## 1.0.0b1 — 2026-09-19

First packaged beta.

- Offline voice: Vosk wake word ("AURA"), Whisper speech-to-text, in-process
  SAPI speech with lip sync; one microphone owner; adaptive endpointing.
- Understanding: rewritten deterministic parser (90 tested phrasings, casing
  preserved), follow-up resolution ("find my resume" → "delete this file"),
  location and clock-time slots, compound commands, local-model fallback for
  paraphrases with read-back confirmation.
- Safety: three-tier permission policy, confirmed discovery of unknown apps,
  graceful close with protected shell processes, token-validated git,
  dry-run reaching every module, single-instance guard.
- App: first-run wizard, full settings panel, tray, avatar, time-of-day
  greeting, `--text`, `--dry-run`, `--selftest`, `--version`.
- Packaging: PyInstaller one-dir build (`aura.spec`) and Inno Setup script
  (`installer/aura.iss`).
