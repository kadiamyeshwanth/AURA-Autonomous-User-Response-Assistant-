# AURA — Autonomous User Response Assistant

An incremental Windows desktop assistant, built around replaceable voice, understanding, action, and UI components.

## Current milestone

The first working slice implements `text → intent → security → action → response` for opening a small, safe allow-list of Windows applications. It is intentionally dependency-free so the core can be tested before microphone, speech, or UI work begins.

```powershell
python -m unittest discover -s tests -v
python main.py --text "open calculator"
python main.py --dry-run
```

The command only executes after you run it. Supported initial apps: Calculator, Notepad, File Explorer, Command Prompt, and PowerShell.

## Desktop shell

Run `python main.py --dry-run` to open AURA's current PySide desktop companion without performing actions. It has an avatar, a system tray, wake-word listening, and a typed-command control revealed with a right-click.

## Voice prototype

The desktop shell now speaks its results locally through Windows text-to-speech. For microphone recognition, install the two Python packages once:

```powershell
python -m pip install -r requirements.txt
```

Restart AURA, select your actual **Microphone** or **Microphone Array** in the new device selector, choose **Speak**, then say “open calculator.” This prevents accidental selection of Stereo Mix or speaker-output devices. The spoken clip is sent to Google's speech-recognition service only when you press **Speak**; typed commands remain available at all times.

If AURA reports that voice setup is incomplete, rerun the same install command and restart it. The dependency list includes every package needed for microphone capture and transcription.

## Real AI conversation (optional)

Set an OpenAI API key in your own Windows user environment (never paste it into source code or chat), restart the terminal, then reinstall dependencies and launch AURA:

```powershell
setx OPENAI_API_KEY "your_key_here"
python -m pip install -r requirements.txt
python main.py
```

When the key is present, AURA uses an OpenAI model for non-command conversation and keeps the last six user/assistant turns in memory for that running session. Computer commands remain local and use AURA's existing permission layer.

## Free local AI conversation (Ollama)

Install Ollama for Windows from https://ollama.com, then in a new terminal download and run a local model once:

```powershell
ollama run gemma3
```

After the model is ready, start AURA normally. It automatically prefers the local Ollama model at `http://localhost:11434`, so no API key, billing account, or message data leaves your computer. This uses the model's disk space and your laptop's CPU/GPU.

## Planned sequence

1. Core command loop (current)
2. Desktop shell and visible state indicator (current)
3. Text-to-speech and push-to-talk speech recognition
4. Wake word and background/tray behaviour
5. Conversation (starter responses for greetings, identity, capabilities, and time are current)
6. File/browser/system actions with confirmations
7. Avatar, animation, memory, developer tools, and screen awareness
