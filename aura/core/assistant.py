from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from aura.actions.applications import ApplicationAction, DiscoveredApplication
from aura.actions.browser import BrowserAction
from aura.actions.developer import DeveloperAction
from aura.actions.desktop import DesktopAction
from aura.actions.files import FileAction
from aura.actions.folders import FolderAction
from aura.actions.media import MediaAction
from aura.actions.productivity import ProductivityAction
from aura.actions.results import ExecutionResult
from aura.actions.system import SystemAction
from aura.actions.window_manager import WindowManager
from aura.conversation.ai_responder import AIConversation
from aura.conversation.local_responder import LocalAIConversation
from aura.conversation.responder import ConversationResponder
from aura.core.command_planner import CommandPlanner
from aura.core.audit import CommandAudit
from aura.core.models import ActionResult, AssistantState, Intent, RiskLevel
from aura.core.state_manager import StateManager
from aura.memory.long_term import LongTermMemory
from aura.memory.short_term import ShortTermMemory
from aura.nlp.intent_parser import IntentParser
from aura.security.policy import SecurityPolicy
from aura.skills.registry import WorkflowRegistry
from aura.config.settings import get_settings

logger = logging.getLogger(__name__)


class Assistant:
    """Coordinates understanding, permission, memory, actions, and responses.

    Architecture:
        text → IntentParser → [CommandPlanner] → SecurityPolicy
             → _execute_intent → Action Module → ExecutionResult → response
    """

    def __init__(self, *, dry_run: bool = False) -> None:
        self.state = StateManager()
        self._parser = IntentParser()
        self._policy = SecurityPolicy()
        self._settings = get_settings()
        self._planner = CommandPlanner(self)
        self._audit = CommandAudit()
        self._workflows = WorkflowRegistry()

        # Action modules
        self._applications = ApplicationAction(dry_run=dry_run)
        self._folders = FolderAction(dry_run=dry_run)
        self._browser = BrowserAction(dry_run=dry_run)
        self._system = SystemAction(dry_run=dry_run)
        self._media = MediaAction(dry_run=dry_run)
        self._window = WindowManager(dry_run=dry_run)
        self._files = FileAction(dry_run=dry_run)
        self._developer = DeveloperAction(dry_run=dry_run)
        self._desktop = DesktopAction(dry_run=dry_run)
        self._productivity = ProductivityAction()

        # Memory
        self.short_term = ShortTermMemory(maxlen=10)
        self.long_term = LongTermMemory()

        # Conversation backends
        self._conversation = ConversationResponder()
        self._local_conversation = LocalAIConversation()
        self._ai_conversation = AIConversation()

        # Pending confirmation state
        self._pending_intent: Intent | None = None
        self._pending_confirmation_msg: str = ""

        # Optional external callbacks (set by UI)
        self.on_timer_fired: Callable[[str], None] | None = None

    # ------------------------------------------------------------------ #
    # Public entry point                                                   #
    # ------------------------------------------------------------------ #

    def handle(self, text: str) -> ActionResult:
        """Process a user utterance and return an ActionResult."""
        text = text.strip()
        if not text:
            return ActionResult(True, "I didn't catch anything.", AssistantState.IDLE)

        logger.info("User: %r", text)
        self.short_term.add("user", text)
        self.state.set(AssistantState.THINKING)

        # --- Confirmation response path ---
        if self._pending_intent is not None:
            result = self._handle_confirmation(text)
            self._finish_turn(text, "CONFIRMATION", result)
            return result

        # --- Workflows take priority over ordinary parsing.  Their steps still
        # pass through the same planner and safety policy as spoken commands.
        workflow = self._workflows.match(text)
        intents = list(workflow.steps) if workflow else self._parser.parse_multiple(text)
        logger.info("Parsed intents: %s", intents)

        result = self._planner.plan_and_execute(intents)
        audit_intent = f"WORKFLOW:{workflow.name}" if workflow else ",".join(intent.name for intent in intents)
        self._finish_turn(text, audit_intent, result)
        return result

    def _finish_turn(self, text: str, intent: str, result: ActionResult) -> None:
        self.short_term.add("assistant", result.response)
        self._audit.record(text, intent, result.success, result.response)
        logger.info("AURA: %r  (success=%s)", result.response, result.success)

    # ------------------------------------------------------------------ #
    # Confirmation flow                                                    #
    # ------------------------------------------------------------------ #

    def _handle_confirmation(self, text: str) -> ActionResult:
        normalised = text.lower().strip()
        yes = normalised in {"yes", "yeah", "yep", "sure", "confirm", "do it", "proceed", "ok", "okay"}
        no = normalised in {"no", "nope", "cancel", "stop", "never mind", "nevermind", "abort"}

        intent = self._pending_intent
        self._pending_intent = None

        if yes:
            self._pending_confirmation_msg = ""
            self.state.set(AssistantState.EXECUTING)
            result = self._run_action(intent)  # type: ignore[arg-type]
            final_state = AssistantState.SUCCESS if result.success else AssistantState.ERROR
            self.state.set(final_state)
            return ActionResult(result.success, result.response, final_state)
        if no:
            self._pending_confirmation_msg = ""
            self.state.set(AssistantState.IDLE)
            return ActionResult(True, "Understood. Action cancelled.", AssistantState.IDLE)
        # Unclear response — ask again
        self._pending_intent = intent
        return ActionResult(
            True,
            f"{self._pending_confirmation_msg} Please say yes or no.",
            AssistantState.THINKING,
            requires_confirmation=True,
        )

    # ------------------------------------------------------------------ #
    # Single-intent execution (called by CommandPlanner)                  #
    # ------------------------------------------------------------------ #

    def _execute_intent(self, intent: Intent) -> ActionResult:
        logger.debug("Executing intent: %s", intent)

        # --- UNKNOWN → conversation ---
        if intent.name == "UNKNOWN":
            return self._respond_conversation(
                self.short_term.get_recent_user_text() or ""
            )
        if intent.name == "UNSUPPORTED_DANGEROUS":
            self.state.set(AssistantState.ERROR)
            return ActionResult(
                False,
                "I won't perform disk formatting or erasure through AURA. Use Windows recovery tools only after you have a verified backup.",
                AssistantState.ERROR,
            )

        # --- Unknown application names are resolved first, never launched.
        # Discovery turns "open foo" into a confirmed launch of one specific
        # file, so the confirmation prompt can name exactly what will run.
        if intent.name == "OPEN_APPLICATION" and not ApplicationAction.is_known(intent.application or ""):
            intent = self._resolve_unknown_application(intent)
            if intent is None:
                self.state.set(AssistantState.ERROR)
                return ActionResult(False, "I couldn't find that application on your computer.", AssistantState.ERROR)

        # --- Preflight: refuse outright before asking for confirmation, so the
        # user never approves something that would be rejected anyway.
        refusal = self._preflight(intent)
        if refusal:
            self.state.set(AssistantState.ERROR)
            return ActionResult(False, refusal, AssistantState.ERROR)

        # --- Security check ---
        decision = self._policy.evaluate(
            intent,
            confirmations_enabled=self._settings.get("confirm_dangerous_actions", True),
        )
        if not decision.allowed:
            self._pending_intent = intent
            self._pending_confirmation_msg = decision.reason
            self.state.set(AssistantState.IDLE)
            return ActionResult(
                True,
                decision.reason,
                AssistantState.IDLE,
                requires_confirmation=True,
                confirmation_intent=intent,
            )

        self.state.set(AssistantState.EXECUTING)
        result = self._run_action(intent)
        final_state = AssistantState.SUCCESS if result.success else AssistantState.ERROR
        self.state.set(final_state)
        return ActionResult(result.success, result.response, final_state)

    def _preflight(self, intent: Intent) -> str | None:
        if intent.name == "CLOSE_APPLICATION":
            return self._window.refusal(intent.application or "")
        if intent.name == "GIT_COMMAND":
            parts = (intent.query or "").split()
            return DeveloperAction.validate_git(parts) if parts else "No git command provided."
        return None

    def _resolve_unknown_application(self, intent: Intent) -> Intent | None:
        """Map an unknown app name to an OPEN_DISCOVERED_APPLICATION intent.

        Slot usage: ``application`` keeps the user's words, ``query`` holds the
        resolved path and ``value`` the display name shown in the confirmation.
        """
        name = intent.application or ""
        found = self._applications.discover(name)
        if found is None:
            logger.info("Discovery found nothing for %r", name)
            return None
        logger.info("Discovery resolved %r -> %s", name, found.path)
        return Intent("OPEN_DISCOVERED_APPLICATION", application=name, query=str(found.path), value=found.display)

    def _run_action(self, intent: Intent) -> ExecutionResult:  # noqa: C901
        """Dispatch a confirmed / safe intent to the correct action module."""
        n = intent.name
        app = intent.application or ""
        query = intent.query or ""

        # ---- Applications ----
        if n == "OPEN_APPLICATION":
            return self._applications.open(app)
        if n == "OPEN_DISCOVERED_APPLICATION":
            path = Path(query)
            kind = "shortcut" if path.suffix.lower() == ".lnk" else "executable"
            return self._applications.launch(DiscoveredApplication(intent.value or path.stem, path, kind))
        if n == "CLOSE_APPLICATION":
            return self._window.close(app)

        # ---- Folders ----
        if n == "OPEN_FOLDER":
            known = {"downloads": "Downloads", "documents": "Documents", "desktop": "Desktop",
                     "pictures": "Pictures", "music": "Music", "videos": "Videos"}
            if app in known:
                return self._folders.open(app)
            return self._files.open_folder(app)

        # ---- Browser / Web ----
        if n == "OPEN_BROWSER":
            return self._browser.open("https://www.google.com", "Opening your browser.", planned="open your browser")
        if n == "SEARCH_WEB":
            return self._browser.search(query)
        if n == "OPEN_YOUTUBE":
            return self._browser.youtube()
        if n == "SEARCH_YOUTUBE":
            return self._browser.youtube(query)
        if n == "OPEN_WEBSITE":
            return self._browser.open(f"https://{query}", f"Opening {query}.", planned=f"open {query}")

        # ---- System (safe) ----
        if n == "CHECK_BATTERY":
            return self._system.battery()
        if n == "CHECK_STORAGE":
            return self._system.storage()
        if n == "CHECK_TIME":
            return self._system.check_time()
        if n == "SHOW_HISTORY":
            entries = self._audit.recent()
            if not entries:
                return ExecutionResult(True, "Your command history is empty.")
            summary = "; ".join(
                f"{entry['intent']}: {entry['command']} ({'done' if entry['success'] else 'failed'})"
                for entry in entries[:5]
            )
            return ExecutionResult(True, f"Recent commands: {summary}.")
        if n == "LIST_WORKFLOWS":
            names = self._workflows.names()
            return ExecutionResult(True, "Available workflows: " + ", ".join(names) + "." if names else "You have no custom workflows yet.")
        if n == "READ_CLIPBOARD":
            return self._desktop.clipboard()
        if n == "CHECK_NETWORK":
            return self._desktop.network_status()
        if n == "CHECK_IP":
            return self._desktop.ip_address()
        if n == "TOP_PROCESSES":
            return self._desktop.top_processes()
        if n == "SWITCH_WINDOW":
            return self._desktop.switch_window(app)
        if n == "TAKE_SCREENSHOT":
            return self._system.screenshot()
        if n == "LOCK_PC":
            return self._system.lock_pc()
        if n == "OPEN_SETTINGS":
            return self._system.open_settings()

        # ---- System (high-risk, only reached after confirmation) ----
        if n == "SHUTDOWN":
            return self._system.shutdown()
        if n == "RESTART":
            return self._system.restart()
        if n == "SIGN_OUT":
            return self._system.sign_out()

        # ---- Media ----
        if n == "VOLUME_UP":
            return self._media.volume_up()
        if n == "VOLUME_DOWN":
            return self._media.volume_down()
        if n == "MUTE":
            return self._media.mute()
        if n == "UNMUTE":
            return self._media.unmute()
        if n == "SET_VOLUME":
            try:
                lvl = int(query)
            except ValueError:
                return ExecutionResult(False, f"I couldn't parse that volume level: '{query}'.")
            return self._media.set_volume(lvl)
        if n == "MEDIA_PLAY":
            return self._media.play_pause()
        if n == "MEDIA_PAUSE":
            return self._media.play_pause()
        if n == "MEDIA_NEXT":
            return self._media.next_track()
        if n == "MEDIA_PREV":
            return self._media.prev_track()

        # ---- File operations ----
        if n == "CREATE_FOLDER":
            return self._files.create_folder(query or "New Folder")
        if n == "CREATE_FILE":
            return self._files.create_file(query or "new_file.txt")
        if n == "FIND_FILE":
            return self._files.find_file(query)
        if n == "DELETE_FILE":
            return self._files.delete_file(query)
        if n == "RENAME_FILE":
            if not query or not intent.destination:
                return ExecutionResult(False, "Say: rename [full path] to [new filename].")
            return self._files.rename_file(query, intent.destination)
        if n == "MOVE_FILE":
            if not query or not intent.destination:
                return ExecutionResult(False, "Say: move [full path] to [destination folder].")
            return self._files.move_file(query, intent.destination)

        # ---- Memory ----
        if n == "REMEMBER":
            key = intent.key or query
            value = intent.value or query
            if intent.key and intent.value:
                self.long_term.remember(intent.key, intent.value)
                return ExecutionResult(True, f"Got it. I'll remember that your {intent.key} is {intent.value}.")
            # Fallback: store full sentence
            self.long_term.remember(query, query)
            return ExecutionResult(True, f"Got it. I've stored: '{query}'.")
        if n == "RECALL":
            val = self.long_term.recall(intent.key or query)
            if val:
                return ExecutionResult(True, f"I remember: {intent.key or query} is '{val}'.")
            return ExecutionResult(False, f"I don't have anything stored for '{intent.key or query}'.")
        if n == "RECALL_ALL":
            memories = self.long_term.list_all()
            if not memories:
                return ExecutionResult(True, "I don't have any stored memories yet.")
            items = ". ".join(f"{k}: {v}" for k, v in memories.items())
            return ExecutionResult(True, f"Here's what I remember: {items}.")
        if n == "FORGET":
            existed = self.long_term.forget(intent.key or query)
            msg = f"Done. I've forgotten '{intent.key or query}'." if existed else f"I didn't have anything stored for '{intent.key or query}'."
            return ExecutionResult(True, msg)
        if n == "FORGET_ALL":
            count = self.long_term.forget_all()
            return ExecutionResult(True, f"Done. Cleared {count} memory{'s' if count != 1 else ''}.")

        # ---- Memory path open ----
        if n == "OPEN_MEMORY_PATH":
            stored = self.long_term.recall(query)
            if stored:
                return self._files.open_folder(stored)
            return ExecutionResult(False, f"I don't remember a path for '{query}'. You can say: remember that my {query} is [path].")

        # ---- Developer ----
        if n == "GIT_STATUS":
            return self._developer.git_status()
        if n == "GIT_COMMAND":
            return self._developer.git_command(query)
        if n == "RUN_TESTS":
            return self._developer.run_tests()
        if n == "START_DEV_SERVER":
            return self._developer.open_terminal()

        # ---- Productivity ----
        if n == "SET_TIMER":
            return self._productivity.set_timer(query, callback=self.on_timer_fired)
        if n == "SET_REMINDER":
            return self._productivity.set_reminder(
                intent.query or "that", intent.value or "5 minutes", callback=self.on_timer_fired
            )
        if n == "START_FOCUS":
            return self._productivity.start_focus_session(query, callback=self.on_timer_fired)
        if n == "ADD_TASK":
            return self._productivity.add_task(query)
        if n == "LIST_TASKS":
            return self._productivity.list_tasks()
        if n == "CLEAR_TASKS":
            return self._productivity.clear_tasks()

        # Fallback
        return ExecutionResult(False, f"I don't know how to handle '{n}' yet.")

    # ------------------------------------------------------------------ #
    # Conversation fallback                                                #
    # ------------------------------------------------------------------ #

    def _respond_conversation(self, text: str) -> ActionResult:
        """Route to conversation backends in priority order."""
        # Try Ollama first (local, free), then OpenAI, then built-in replies
        response = (
            self._local_conversation.respond(text)
            or self._ai_conversation.respond(text)
            or self._conversation.respond(text)
        )
        self.state.set(AssistantState.SUCCESS)
        return ActionResult(True, response, AssistantState.SUCCESS)
