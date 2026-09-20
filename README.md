# AURA — Autonomous User Response Assistant

A voice-controlled Windows desktop companion: an animated avatar that listens
for "AURA", understands natural-language requests, performs actions on your
computer behind a permission layer, talks back, and remembers what you ask it
to. Built from the ground up in Python; external libraries are used only for
speech, audio and model inference.

```
mic → wake word → speech-to-text → IntentParser (regex, offline)
                                 → LLMIntentClassifier (local Ollama, only when regex can't place it)
                                 → CommandPlanner → SecurityPolicy → action module → response → TTS
                                                                                            ↘ avatar state
```

## Status

Working today: application/browser/website/YouTube control, folders and files
(create, find, rename, move, delete-to-Recycle-Bin), system status and controls
(battery, storage, time, clipboard, network, IP, screenshot, lock, shutdown,
restart, settings), volume and media keys, timers, reminders ("in 10 minutes"
or "at 8 pm"), focus sessions, a task list, explicit long-term memory
("remember that my project folder is D:/Projects" → "open my project"),
follow-ups ("find my resume" → "delete this file"), compound commands
("open Chrome and search for reinforcement learning"), projects by name
("open my BTP project" finds it under your project folders and remembers
it), git by voice (branch, checkout, commit, push, pull — each confirmed),
YAML workflows and Python plugins, weather, your calendar ("what meetings
do I have today", "when is my next meeting"), a daily briefing, GitHub
pages for the current project, screen awareness ("what is this error?" —
answered from a screenshot by the local model), multi-step requests the
local model plans and reads back before running, questions answered from
your own notes, a safe mode, a local HTTP API, local (Ollama) or OpenAI
conversation, and an animated anime character (Live2D) as the avatar — with an
orb fallback.

Voice is offline by default: a Vosk keyword spotter for the wake word and
Whisper (`base.en`) for commands, both running locally; speech output is
Windows SAPI in-process, and the avatar's mouth follows it. See
`docs/project-log/session-log.md` for the roadmap and `CHANGELOG.md`.

## Run it

From source:

```powershell
python -m pip install -r requirements.txt
python main.py                    # desktop avatar + tray + wake-word listener
python main.py --dry-run          # same, but no action is ever performed
python main.py --text "open calculator" --dry-run
python main.py --selftest         # check every dependency, device and model
```

Or build the app: `python -m PyInstaller aura.spec` gives `dist\AURA\AURA.exe`;
`installerura.iss` (Inno Setup) wraps it in a per-user installer. On first
launch a short wizard picks your microphone and wake-word preference.

Say **"AURA"**, pause, and after AURA answers *"Yes?"* give your command. Or
click **🎤 Start** to speak one command without the wake word, or right-click
the avatar to type one. The tray icon has Settings (wake word, confirmations,
microphone) and Quit. On first launch AURA downloads two speech models into
`~/.aura/models` (about 190 MB); after that no audio leaves your computer.

## Conversation and understanding

- **Offline first.** A deterministic parser handles ~90 tested phrasings with
  no model at all (`tests/test_parser_regression.py` is the scoreboard).
- **Local model second.** If [Ollama](https://ollama.com) is running
  (`ollama run gemma3` once), phrasings the parser can't place — "put the sound
  down a bit", "I need to see my downloads" — are classified by the local model.
  Because that is a guess, anything that changes state is read back first:
  *"I think you want me to open your Downloads folder. Should I?"*
  Ollama also answers general questions, and it is shown what the command
  system actually did so it never invents actions. Set `ollama_model` in
  `~/.aura/config.json` or `AURA_OLLAMA_MODEL` to change the model;
  `llm_intent_enabled: false` turns the fallback off.
- **OpenAI optional.** With `OPENAI_API_KEY` set in your user environment
  (never in source), it is used for conversation when Ollama is unavailable.

## Safety model

Every action passes `aura/security/policy.py`:

- **Safe** actions run immediately (open a known app, check battery, search).
- **Confirm** actions ask first (close an app, create/rename/move/delete files,
  git commands, launching a program that isn't on the known list).
- **High-risk** actions always ask and cannot be relaxed (shutdown, restart,
  sign out, delete, move, rename, launching discovered executables).
- Refusals happen before the prompt when the answer would be no anyway
  (closing `explorer.exe`, `git branch -D`, an unknown target folder).
- `--dry-run` reaches every module; nothing is launched, killed, locked or
  written.
- Disk formatting/wiping is refused outright.

## What leaves your computer

- **Nothing, by default.** The wake word (Vosk) and speech-to-text (Whisper)
  run locally; the models are fetched once on first launch. Only if neither
  engine can be loaded does AURA fall back to Google's speech service for the
  command clip, and only after you press Start or say the wake word — set
  `stt_engine` to `google` to choose that explicitly.
- With `OPENAI_API_KEY` set, conversation text (and recent history) goes to
  OpenAI. Without it, Ollama answers locally. Screenshots for screen
  awareness go to Ollama only.
- Weather sends your city name to Open-Meteo; the calendar feature fetches
  the iCal address you gave it; GitHub features only open pages in your
  browser.
- Text-to-speech is Windows SAPI, local (`tts_voice` picks any installed voice).

## The character

The avatar is a rigged Live2D character. On first launch AURA downloads one
of Live2D's official sample characters (Haru by default; Hiyori, Mao and
Natori are selectable in Settings) into `~/.aura/models/live2d`. She
blinks, breathes, plays idle motions, follows the cursor, moves her mouth
with AURA's speech, and changes expression with AURA's state. The sample
characters are under the Live2D Free Material License — fine for personal
use, not for redistribution, which is why the installer doesn't include
them. To use your own character, drop its `Name.model3.json` folder into
`~/.aura/models/live2d/Name` and set `avatar_model` to `Name`; add an
expression mapping for it in `aura/avatar/live2d_widget.py` if you want
state-specific faces. `avatar_style: "orb"` brings the old orb back.

## Extend it

- **Workflows** — a YAML file in `~/.aura/skills/` maps trigger phrases to a
  list of built-in intents (see `skills/start_coding.yaml`).
- **Plugins** — a Python file in `~/.aura/plugins/` defines `PLUGIN` with
  regex patterns and a handler; it gets long-term memory, settings and the
  dry-run flag, and `risk="confirm"` makes AURA ask first. Start from
  `examples/plugins/greeter.py`. Plugins are your own code and run with
  your rights.
- **Projects** — "remember that my BTP project is D:/x", or just keep
  projects under `~/Projects`, `~/source`, `D:/Projects` (or add folders to
  `project_roots` in `config.json`). The last opened project is where git
  commands apply.
- **Weather / briefing** — "remember that my city is Hyderabad" (or set
  `weather_city`); enable "daily briefing" in Settings to hear the date,
  calendar, weather, battery and tasks after the greeting. Weather comes
  from Open-Meteo (no key; the city name is the only thing sent).
- **Calendar** — every calendar app exposes a private iCal address (Google
  Calendar: Settings → your calendar → "Secret address in iCal format";
  Outlook: "Publish calendar" ICS link; iCloud: "Public calendar" link).
  Say "remember that my calendar link is <that address>" or set
  `calendar_ics`. No sign-in, no OAuth; recurring events are expanded.
- **GitHub** — "open this repo on github", "open the current project's
  pull requests", "open my pull requests", "open my issues" use your
  project's `origin` remote and GitHub's own pages; no token needed.
- **Notes** — "remember that my notes folder is D:/notes" (or `notes_roots`),
  then "search my notes for retry logic" or "ask my notes: when is the
  thesis deadline". Text and code files are indexed locally (BM25, no
  extra model) and the local model answers from the retrieved passages,
  naming the file.
- **Plans** — "get me set up for work: Spotify, my downloads and a 20 minute
  focus session". When the exact parser can't split a request, the local
  model breaks it into AURA's own actions; the plan is read back and only
  runs on "yes", step by step through the normal policy.
- **Safe mode** — "enter safe mode" locks AURA to answering questions until
  "exit safe mode". Handy when other people are around.
- **HTTP API** — turn it on in Settings; then from any script or a phone on
  the same network: `POST http://127.0.0.1:8765/command` with
  `{"text": "open chrome", "speak": true}` and `Authorization: Bearer
  <api_token from config.json>`. It listens on localhost unless you set
  `api_bind` to `0.0.0.0` yourself.
- **Screen** — "what is this error?", "why is this code red?", "summarise
  this page", "what's on my screen". A screenshot of the active window (or
  the whole screen) goes to the **local** Ollama model only — never to
  OpenAI, never stored. Needs a multimodal model such as `gemma3`; turn it
  off in Settings if you prefer.

## Data

Everything AURA stores lives in `~/.aura` (override with `AURA_HOME`):
`config.json`, `memory.json`, `tasks.json`, `skills/*.yaml` (custom
workflows), `logs/aura.log` and `logs/commands.jsonl` (an audit trail with
secrets masked).

## Development

```powershell
python -m unittest discover -s tests -v
```

Tests run in an isolated `AURA_HOME` with the model backends stubbed, so they
never touch your data or the network. CI runs the same suite on
`windows-latest`. Architecture notes and the change log are in
`docs/project-log/`.
