# Changelog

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
