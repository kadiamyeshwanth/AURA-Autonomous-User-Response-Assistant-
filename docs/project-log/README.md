# AURA Project Log

This folder is the durable handoff record for the AURA project. Read the files in this order:

1. `architecture.md` explains the current code, data flow, and responsibilities of every source and test area.
2. `setup-and-operations.md` explains Python setup, dependencies, commands, and verified behavior.
3. `session-log.md` records what was done in this work session and what remains.

## Current snapshot

- Platform: Windows.
- Python: python.org CPython 3.12.10 is installed per-user at `C:\Users\kadia\AppData\Local\Programs\Python\Python312\python.exe`.
- Workspace interpreter: configured to the same Python 3.12 executable.
- User PATH: contains the Python 3.12 and `Scripts` directories.
- Desktop smoke test: `python main.py --desktop --dry-run` opened a responsive `AURA` window and recognized `open calculator` without launching Calculator.
- Full test baseline: 18 tests run, 16 pass, 2 fail. The failures are documented in `session-log.md`.

Update these documents whenever architecture, setup, tests, or milestone status changes.