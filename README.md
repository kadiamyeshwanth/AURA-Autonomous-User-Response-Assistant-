# AURA

**AURA (Autonomous User Response Assistant)** is a Windows desktop assistant built around a real-time 3D robot inspired by TARS from *Interstellar*: four articulated brushed-aluminium slabs that listen, think, gesture while they speak, walk, and fold into a wheel. It listens for a wake word, understands natural-language requests, performs guarded desktop actions, and answers in a deep, calm, slightly mechanical voice with adjustable humor, sarcasm, honesty, and professionalism.

> **Status: beta 1.0.0b1.** AURA is a Windows-focused personal assistant. Review the safety notes before enabling automation, plugins, or network access.

![AURA icon](assets/aura.png)

## Overview

AURA combines a deterministic parser with optional local AI:

~~~text
Microphone or typed text
  → wake word and speech recognition
  → workflow / plugin / rule-based intent parser
  → optional local Ollama intent and plan fallback
  → permission policy and confirmation
  → Windows action module
  → response, speech, audit log, and TARS's animation state
~~~

Supported commands work without a cloud AI service. A locally running Ollama model improves paraphrase handling, multi-step planning, screen questions, note Q&A, and conversation. An OpenAI conversation fallback is optional and used only when configured.

## TARS

The robot is the interface. It is drawn live with OpenGL 3.3 (brushed-metal shading, studio reflections, shadows, a reflective deck) and animated by a mechanical rig: four slabs on one hip axle, each able to swing, slide along its length, and telescope.

| AURA is… | TARS does |
| --- | --- |
| Idle | Small servo adjustments, an occasional fidget, and it turns to face you when you orbit the camera. Screens show status, time, and the personality dials. |
| Listening | Straightens and leans in; the screens become a live microphone meter. |
| Thinking | A stepped, ticking ripple across the slabs; screens scan. |
| Executing | The inner slabs clunk back and forth; progress bars. |
| Speaking | The slabs gesture with the loudness of the voice; a waveform and the reply scroll across the four screens. |
| Done / fault | A quick fan-out flourish / a jolt and a red readout. |
| Notification | Snaps to attention and flashes its screens. |

Say "come here", "step back", "turn around", or "wheel mode" (or use the Controls panel) to make it walk with a compass gait or transform into the eight-spoke wheel and roll. Drag to orbit, scroll to zoom, double-click to reset the camera. Click TARS (or press <kbd>Ctrl</kbd>+<kbd>Space</kbd>) to talk; <kbd>Esc</kbd> interrupts it.

Machines without OpenGL 3.3 get the same robot and animation from a software renderer automatically (or set <code>stage_renderer</code> to <code>software</code>).

### Personality

| Dial | Default | Effect |
| --- | --- | --- |
| Humor | 75% | How often a reply carries a dry joke. |
| Sarcasm | 40% | Understated, never cruel. |
| Honesty | 90% | How blunt answers are. It never permits invented facts. |
| Professionalism | 60% | Reins in the jokes and sarcasm. |
| Responses | brief | brief, balanced, or detailed. |

Change them on the Controls panel or by voice: "set humor to 60 percent", "turn your sarcasm down", "what's your honesty setting?", "be more detailed". The same profile drives the local-model system prompt and the offline replies.

### Voice

AURA speaks through Windows SAPI. By default it picks the deepest installed desktop voice and lowers the pitch; an original processing chain then adds a boxy, metallic body and an even level. No recording of the film's voice is used. Pitch, pace, and how mechanical it sounds are live sliders.

## Implemented capabilities

| Area | Available now |
| --- | --- |
| Voice and interface | Vosk wake word, Whisper/Vosk/Google speech-to-text options, Windows SAPI speech with TARS-style processing, interruption, follow-up listening, tray app, first-run setup, and the 3D TARS stage. |
| Desktop automation | Launch known apps, discover Start Menu apps safely, open folders/sites/searches/YouTube, manage windows, control media, and inspect battery, storage, time, clipboard, network, IP, and processes. |
| Files and productivity | Create, find, open, rename, move, and recycle-bin-delete files; timers, reminders, focus sessions, tasks, daily briefings, memory, and conversational context. |
| Development | Find/open projects, terminal access, Git status, and validated branch, checkout, commit, push, and pull actions. |
| Personal data | Open-Meteo weather, private iCal/ICS calendars, GitHub pages inferred from a project origin remote, and local BM25 note search. |
| Local AI | Ollama conversation, constrained intent classification, task planning, local screenshot questions, and grounded note answers. |
| Extensions | YAML workflows, Python plugins, and an authenticated local HTTP API. |

## Safety and privacy

- A three-tier policy separates safe, confirm-required, and always-confirm actions.
- Unknown app launches require approval. File deletion uses the Windows Recycle Bin.
- <code>--dry-run</code> plans potentially destructive work without executing it; Safe Mode allows read-only behavior only.
- The audit log masks secrets such as API keys and passwords.
- Wake-word detection and the preferred Whisper path operate locally after model download. Screen analysis is sent only to the configured local Ollama server, never to OpenAI.
- Plugins are trusted local Python code and run with the current Windows user's permissions.
- The optional API binds to localhost by default. Exposing it to a network is a deliberate configuration decision.

## Requirements

- Windows 10 or Windows 11
- Python **3.12 or newer**
- A microphone for voice control
- Windows SAPI voices for spoken responses

For local AI-assisted features, install [Ollama](https://ollama.com/) and run a model such as <code>gemma3</code>.

The first graphical run downloads the Vosk wake-word model and a Whisper model; an internet connection is required for those. The 3D robot needs no downloads.

## Quick start

From PowerShell in the project directory:

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
~~~

If activation is unavailable, call the virtual-environment interpreter directly:

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
~~~

Complete the first-run dialog, then use the wake word or the Start button/text input.

### Optional local model

~~~powershell
ollama run gemma3
~~~

AURA uses <code>http://localhost:11434</code> and <code>gemma3</code> by default. Adjust the model in Settings or use <code>AURA_OLLAMA_HOST</code> and <code>AURA_OLLAMA_MODEL</code>. Rule-based commands remain available without Ollama.

## Running AURA

~~~powershell
python main.py
python main.py --text "open calculator"
python main.py --dry-run --text "move report.docx to Documents"
python main.py --selftest
python main.py --startup
python main.py --version
~~~

Example requests:

~~~text
Open Chrome
Search YouTube for lo-fi music
Create a file called ideas.txt in Documents
Find my resume
Remember that my city is Hyderabad
What's the weather today?
Open my BTP project
What is this error?
Search my notes for retry logic
Enter safe mode
Set humor to 60 percent
Wheel mode
~~~

Potentially disruptive actions—including deletes, moves, shutdown, Git writes, and unknown app launches—are confirmed according to the active policy.

## Data and configuration

AURA stores runtime state in <code>%USERPROFILE%\.aura</code> by default. Set <code>AURA_HOME</code> to use another location.

~~~text
%USERPROFILE%\.aura\
├── config.json             settings, including API configuration
├── memory.json             remembered facts and paths
├── tasks.json              task-list data
├── skills\                 user YAML workflows
├── plugins\                user Python plugins
├── models\                 downloaded speech models
└── logs\
    ├── aura.log
    └── commands.jsonl      masked audit trail
~~~

The Controls drawer in the main window holds personality, voice character, and stage options. Tray → Settings controls microphone, wake word, base voice, safety prompts, local-model options, screen awareness, briefing, API, weather, calendar, and project roots.

## Extend AURA

### Workflows

Put YAML workflows in <code>%USERPROFILE%\.aura\skills\</code>. A workflow maps an exact trigger phrase to normal AURA intents, which still pass through the usual safety policy. See [skills/start_coding.yaml](skills/start_coding.yaml).

### Plugins

Put Python plugins in <code>%USERPROFILE%\.aura\plugins\</code>. A plugin exports <code>PLUGIN</code> (or <code>PLUGINS</code>) with regular-expression patterns and a handler. Start with [examples/plugins/greeter.py](examples/plugins/greeter.py). Use <code>risk="confirm"</code> for a plugin action that needs approval.

## Local HTTP API

Enable the API in Settings. It listens on <code>127.0.0.1:8765</code> by default and generates a bearer token in <code>config.json</code> on first start. Commands use the same confirmation flow and policy as UI and voice requests.

~~~powershell
$token = (Get-Content "$env:USERPROFILE\.aura\config.json" | ConvertFrom-Json).api_token
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/command" -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" -Body '{"text":"open calculator","speak":true}'
~~~

| Method | Endpoint | Authentication | Purpose |
| --- | --- | --- | --- |
| GET | <code>/health</code> | No | Service availability. |
| GET | <code>/status</code> | Bearer token | Version, state, safe-mode, and pending-confirmation status. |
| POST | <code>/command</code> | Bearer token | Accepts a text command and optional speech flag. |

Setting <code>api_bind</code> to <code>0.0.0.0</code> exposes the service to the network. Use only a trusted network and protect the token.

## Testing

Tests create an isolated <code>AURA_HOME</code> and stub model backends, avoiding personal data and network use.

~~~powershell
python -m unittest discover -s tests -v
~~~

The suite covers orchestration, parsing, context, security, workflows, plugins, voice, TTS, conversation, personality, the TARS rig and animator, voice processing, calendar, GitHub, notes, API, screen handling, projects, Git, safe mode, and planning. CI runs the same command on Windows; see [.github/workflows/ci.yml](.github/workflows/ci.yml).

## Packaging

~~~powershell
python -m pip install pyinstaller
python -m PyInstaller aura.spec --noconfirm
.\dist\AURA\AURA.exe --selftest
~~~

Compile [installer/aura.iss](installer/aura.iss) with Inno Setup 6 to make the per-user installer. Uninstall does not remove AURA data.

## Project layout

~~~text
main.py                 entry point and command-line interface
aura\actions\           Windows, browser, file, productivity, and service actions
aura\core\              assistant orchestration, planning, context, audit, state
aura\nlp\               rule parser and local-model fallbacks
aura\voice\             audio, wake word, endpointing, STT, TTS, voice processing
aura\tars\              3D TARS: rig, animator, shaders, OpenGL stage, software fallback, screens
aura\ui\                main window and HUD, settings, tray, onboarding, shared style
aura\personality\       humor/sarcasm/honesty/professionalism dials and the system prompt
aura\conversation\      Ollama, optional OpenAI, and offline TARS-voice replies
aura\knowledge\         local note indexing and retrieval
aura\security\          risk classification and policy
aura\skills\            workflow registry
aura\plugins\           plugin loading
docs\project-log\       architecture and operations notes
tests\                   automated tests
~~~

For an implementation-level guide, read [docs/project-log/architecture.md](docs/project-log/architecture.md). See [CHANGELOG.md](CHANGELOG.md) for release history.

## License

No license file is currently included. Do not assume rights to redistribute, modify, or use this project beyond the author's permission.
