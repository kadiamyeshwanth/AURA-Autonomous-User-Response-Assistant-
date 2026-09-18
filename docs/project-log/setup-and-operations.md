# Setup And Operations

## Python repair completed

The original environment had a stale launcher entry for `C:\Python313\python.exe`, Windows Store aliases for Python 3.11/3.12, and a terminal resolving `python` to `WindowsApps`. A stable python.org CPython 3.12.10 installer was downloaded and installed per-user with PATH enabled.

Verified executable:

`C:\Users\kadia\AppData\Local\Programs\Python\Python312\python.exe`

The user PATH contains these entries:

- `C:\Users\kadia\AppData\Local\Programs\Python\Python312\`
- `C:\Users\kadia\AppData\Local\Programs\Python\Python312\Scripts\`

The workspace interpreter was explicitly configured to the verified 3.12 executable. New terminals should resolve `python` to it after the shell environment refreshes. `py -3.12` resolves directly even in an older shell.

## Install dependencies

From `E:\project\AURA` in a refreshed PowerShell terminal:

```powershell
python -m pip install -r requirements.txt
```

This installs voice capture/transcription and optional OpenAI support. The core dry-run path is otherwise dependency-free.

## Run tests

```powershell
python -m unittest discover -s tests -v
```

For an unambiguous interpreter selection:

```powershell
py -3.12 -m unittest discover -s tests -v
```

## Run the command-line prototype

```powershell
python main.py --text "open calculator" --dry-run
```

Remove `--dry-run` only when intentionally allowing the supported Windows action to execute.

## Run the desktop shell

```powershell
python main.py --desktop --dry-run
```

The window is borderless, always on top, draggable, and includes typed input. Enter `open calculator` to exercise the state path without launching Calculator. The expected visible progression is thinking, working, done, then ready after speech completion.

Install voice dependencies and restart AURA to use the device selector and Speak button. Recognition occurs only after pressing Speak, records five seconds, and sends the clip to Google's speech service. Windows speech output is local through SAPI.

## Optional conversation providers

Ollama is attempted first for non-command conversation at `localhost:11434`, using `gemma3` by default. Override with `AURA_OLLAMA_MODEL`.

OpenAI is attempted next only when `OPENAI_API_KEY` is set. Set `AURA_MODEL` to override the default model. Keep keys in Windows user environment variables, never in source or project logs.

## Known baseline status

The latest full run under Python 3.12.10 ran 18 tests: 16 passed and 2 failed. See `session-log.md` for the exact failures and the recommended next engineering step. No Python diagnostics were reported by the editor check.