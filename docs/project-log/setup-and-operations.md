# Setup And Operations

## Python

python.org CPython 3.12 installed per-user at
`C:\Users\kadia\AppData\Local\Programs\Python\Python312\python.exe`, on PATH.
`py -3.12` also resolves to it. The `.venv` directory in the project is an
empty shell; packages are installed into the global 3.12 interpreter.

## Install

From `E:\project\TARS`:

```powershell
python -m pip install -r requirements.txt
```

This installs PySide6 (UI), sounddevice + vosk + faster-whisper (offline
voice; SpeechRecognition remains for the Google fallback), psutil/pywin32/
pycaw/comtypes (system control), Send2Trash, PyYAML and the optional
`openai` client. On first launch TARS downloads the Vosk (41 MB) and Whisper
`base.en` (~145 MB) models into `~/.tars/models`.

## Optional local model

Install Ollama for Windows, then once:

```powershell
ollama run gemma3
```

TARS looks for it at `http://localhost:11434` (`TARS_OLLAMA_HOST` overrides)
and uses `gemma3` (`ollama_model` setting or `TARS_OLLAMA_MODEL`). Without
it, the regex parser still works fully; only paraphrases and free
conversation lose their model.

## Run

```powershell
python main.py                              # TARS window + tray + wake-word listener
python main.py --dry-run                    # plans everything, executes nothing
python main.py --text "open calculator"     # one command, no UI, exit code 0/1
python main.py --startup                    # add TARS to HKCU\...\Run
```

## Tests

```powershell
python -m unittest discover -s tests -v
```

84 tests, about a second (15 s when the Vosk model is installed, because the wake-word tests synthesize speech). They run in a temporary `TARS_HOME` with the
model backends stubbed, so they never touch `~/.tars` or the network.
`.github/workflows/ci.yml` runs the same command on `windows-latest`.

## Where things live at runtime

`~/.tars` (or `$TARS_HOME`): `config.json`, `memory.json`, `tasks.json`,
`skills/*.yaml`, `models/` (speech models), `logs/tars.log` (rotating),
`logs/commands.jsonl` (audit).

## Useful checks

- `python main.py --dry-run --text "<phrase>"` shows how a phrase is
  interpreted without doing anything.
- `~/.tars/logs/tars.log` records `Intents via PARSER|LLM|WORKFLOW: …` for
  every turn, and `LLM intent for …: NAME (confidence)` for fallback calls.
- `~/.tars/logs/commands.jsonl` is the audit trail; entries from the LLM
  path are prefixed `LLM:`.

## Build a release

```powershell
python -m pip install pyinstaller
python -m PyInstaller tars.spec --noconfirm     # → dist\TARS\TARS.exe (one-dir, ~460 MB)
dist\TARS\TARS.exe --selftest                  # every dependency loads inside the bundle
```

Then, with Inno Setup 6 installed, `iscc installerura.iss` produces
`installer\Output\TARS-Setup-<version>.exe`. The installer is per-user
(no UAC prompt) and leaves `~/.tars` alone on uninstall. Without code
signing, Windows SmartScreen will warn on first launch of a downloaded
installer; that is expected for an unsigned beta.

Bump the version in `tars/__init__.py`, `pyproject.toml` and
`installer/tars.iss` together.
