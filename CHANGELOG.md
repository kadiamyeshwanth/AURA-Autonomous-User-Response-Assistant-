# Changelog

## Unreleased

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
