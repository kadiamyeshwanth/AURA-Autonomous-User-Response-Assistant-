# AURA Architecture Reference

## Purpose

AURA is an incremental Windows desktop assistant. The current path is:

`text or voice -> intent -> security policy -> action or conversation -> response -> UI state and speech`

The core is intentionally split into replaceable adapters so voice, natural-language understanding, actions, conversation providers, and the UI can evolve independently.

## Entry point and orchestration

### `main.py`

Defines the command-line entry point. It accepts `--text`, `--dry-run`, and `--desktop`.

- `--desktop` creates `DesktopWindow` and starts Tkinter's event loop.
- Without `--desktop`, `--text` is required and is passed to `Assistant.handle`.
- `--dry-run` is forwarded to action adapters so planned actions report what they would do.
- Logging is configured at INFO level.
- CLI exit status is zero for a successful assistant result and one for an unsuccessful result.

### `aura/core/assistant.py`

`Assistant` owns the main application workflow. It creates a `StateManager`, `IntentParser`, `SecurityPolicy`, application/folder/browser/system adapters, and three conversation responders.

`handle(text)` sets `THINKING`, parses and logs the intent, then routes non-action intents to local Ollama conversation, optional OpenAI conversation, or deterministic local responses. Supported action intents are checked by the security policy, move to `EXECUTING`, call the matching adapter, and finish in `SUCCESS` or `ERROR`. The returned `ActionResult` includes the final state.

Supported action intent names are `OPEN_APPLICATION`, `OPEN_FOLDER`, `OPEN_BROWSER`, `SEARCH_WEB`, `OPEN_YOUTUBE`, `SEARCH_YOUTUBE`, `OPEN_WEBSITE`, `CHECK_BATTERY`, `CHECK_STORAGE`, and `TAKE_SCREENSHOT`.

### `aura/core/models.py`

Defines shared immutable models:

- `AssistantState`: `IDLE`, `LISTENING`, `THINKING`, `EXECUTING`, `SPEAKING`, `SUCCESS`, and `ERROR`.
- `RiskLevel`: `SAFE` or `CONFIRMATION_REQUIRED`.
- `Intent`: parser result with a name and optional application/query.
- `ActionResult`: success flag, user-facing response, and final assistant state.

### `aura/core/state_manager.py`

Stores the current `AssistantState` and notifies subscribed listeners whenever `set` changes it. The desktop UI uses this as its single state source. Listener exceptions are not caught here.

## Understanding and safety

### `aura/nlp/intent_parser.py`

`IntentParser` is deterministic regex-based understanding. It normalizes whitespace, lowercases input, removes common politeness/AURA prefixes, then checks system queries, YouTube, websites, web search, browser, folders, known applications, and generic application commands in that order.

Known application aliases map Calculator, Notepad, File Explorer, Command Prompt, and PowerShell to internal identifiers. Unknown input becomes `UNKNOWN`. Query extraction is intentionally small and replaceable by a future NLU provider.

### `aura/security/policy.py`

`SecurityPolicy.evaluate` is the central gate before action execution. The currently listed action intents are allowed as `SAFE`; every other intent is denied with `CONFIRMATION_REQUIRED`. There is no interactive confirmation flow yet, so unsupported action-like requests are routed to conversation by `Assistant` rather than executed.

## Action adapters

All action adapters return the immutable `ExecutionResult` from `aura/actions/results.py`.

### `aura/actions/applications.py`

`ApplicationAction` launches a fixed Windows allow-list with `subprocess.Popen(..., shell=False)`. Dry-run returns an `I would open ...` response. For unknown applications, it tries PATH executables and then searches user and shared Start Menu `.lnk` files. It uses `os.startfile` for matching shortcuts.

### `aura/actions/folders.py`

`FolderAction` maps Downloads, Documents, and Desktop to folders below the user's home directory. Dry-run reports the intended folder. Normal mode checks existence and opens it with Windows `os.startfile`.

### `aura/actions/browser.py`

`BrowserAction` uses Python `webbrowser` for browser and website actions. Search URLs are built with `quote_plus`. Dry-run avoids opening a browser and reports the intended operation.

### `aura/actions/system.py`

`SystemAction` provides:

- `battery`: PowerShell CIM query for the first reported battery.
- `storage`: `shutil.disk_usage` for the user's home drive.
- `screenshot`: PowerShell/.NET capture of the primary screen to `Pictures\AURA\screenshot-YYYYMMDD-HHMMSS.png`.

These methods catch expected process, timeout, and capture failures and return user-facing error results.

## Conversation providers

### `aura/conversation/responder.py`

`ConversationResponder` is the dependency-free deterministic responder. It recognizes identity, creator, capabilities, mood, time, thanks, jokes, farewells, greetings, boredom, and scary/real questions. It selects among several responses with `secrets.choice`; tests should assert stable properties rather than exact random text.

### `aura/conversation/local_responder.py`

`LocalAIConversation` calls an Ollama server at `http://localhost:11434/api/chat`, defaulting to model `gemma3` or `AURA_OLLAMA_MODEL`. It keeps up to 12 message objects in session memory. Connection, timeout, JSON, and missing-response errors return `None`, allowing the next responder to run.

### `aura/conversation/ai_responder.py`

`AIConversation` is an optional OpenAI Responses API adapter. It is enabled only when `OPENAI_API_KEY` exists and uses `AURA_MODEL` or `gpt-5`. It keeps up to 12 messages in memory, sends safety/personality instructions, and returns a service-unavailable message if the SDK or request fails. The API key is read from the environment and is not stored in source.

## Desktop and voice

### `aura/ui/desktop_window.py`

`DesktopWindow` builds a borderless, always-on-top Tkinter companion titled `AURA`, placed near the bottom-right. It contains a colored state orb, status text, response text, command entry, Speak button, microphone combobox, drag behavior, and close control.

Typed commands run synchronously through `Assistant`. Voice capture runs on a daemon thread; results return through a queue so Tkinter widgets are updated on the UI thread. State changes recolor the orb and update labels. Responses are spoken asynchronously and return the state to `IDLE` when speech completes.

### `aura/voice/speech_to_text.py`

Defines immutable `Transcription` and `InputDevice` models plus `PushToTalkRecognizer`. It lists only devices with input channels, records five seconds from the selected device using `sounddevice`, and sends the clip to Google's recognition service through `speech_recognition` using `en-IN`. Missing dependencies and recognition/device/network errors become readable `Transcription.error` values.

### `aura/voice/text_to_speech.py`

`WindowsTextToSpeech` launches PowerShell/.NET SAPI speech on a daemon thread. User text is Base64-encoded as UTF-16LE before insertion into the PowerShell script, avoiding direct source interpolation. A completion callback always runs after the process finishes.

## Tests and configuration

### `requirements.txt`

Pins compatible ranges for `SpeechRecognition`, `sounddevice`, `numpy`, and `openai`. Core typed and dry-run tests do not require these optional voice/API services.

### `tests/`

- `test_assistant.py`: parser aliases, conversation routing, dry-run application/search behavior, and natural search phrasing.
- `test_conversation.py`: deterministic responder properties for identity, time, and creator answers.
- `test_ai_conversation.py`: missing OpenAI key disables the provider.
- `test_local_conversation.py`: unavailable Ollama returns `None` cleanly.
- `test_system.py`: screenshot and battery intent parsing.
- `test_voice.py`: transcription and input-device data models.

Package `__init__.py` files identify the `aura`, `actions`, `conversation`, `core`, `nlp`, `security`, `ui`, and `voice` packages; they contain no runtime logic beyond package documentation where present.