from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path

from aura.actions.applications import ApplicationAction, DiscoveredApplication
from aura.actions.browser import BrowserAction
from aura.actions.calendar import CalendarAction
from aura.actions.developer import DeveloperAction
from aura.actions.desktop import DesktopAction
from aura.actions.files import FileAction
from aura.actions.folders import FolderAction
from aura.actions.github import GitHubAction
from aura.actions.media import MediaAction
from aura.actions.productivity import ProductivityAction
from aura.actions.projects import ProjectAction
from aura.actions.screen import ScreenAction
from aura.actions.weather import WeatherAction
from aura.actions.results import ExecutionResult
from aura.actions.system import SystemAction
from aura.actions.window_manager import WindowManager
from aura.conversation.ai_responder import AIConversation
from aura.conversation.local_responder import LocalAIConversation
from aura.conversation.ollama import OllamaClient
from aura.conversation.responder import ConversationResponder
from aura.personality import handle_setting_command
from aura.core.command_planner import CommandPlanner
from aura.core.audit import CommandAudit
from aura.core.context import ConversationContext
from aura.core.describe import describe_intent
from aura.core.models import ActionResult, AssistantState, Intent
from aura.core.state_manager import StateManager
from aura.knowledge import KnowledgeAction
from aura.memory.long_term import LongTermMemory
from aura.memory.short_term import ShortTermMemory
from aura.nlp.intent_parser import IntentParser
from aura.nlp.llm_intent import LLMIntentClassifier
from aura.nlp.llm_planner import LLMPlanner
from aura.plugins import PluginContext, PluginRegistry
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
        self._projects = ProjectAction(dry_run=dry_run)
        self._weather = WeatherAction()
        self._calendar = CalendarAction()
        self._github = GitHubAction(self._browser)
        self._plugins = PluginRegistry()
        self._dry_run = dry_run

        # Memory
        self.short_term = ShortTermMemory(maxlen=10)
        self.long_term = LongTermMemory()
        self.context = ConversationContext()
        remembered_project = self.long_term.recall("current project")
        if remembered_project and Path(remembered_project).is_dir():
            self.context.last_project = Path(remembered_project)

        # Local model: shared by the intent fallback and conversation
        self._ollama = OllamaClient()
        self._classifier = LLMIntentClassifier(self._ollama)
        self._task_planner = LLMPlanner(self._ollama)
        self._screen = ScreenAction(self._ollama)  # vision questions go to the local model only
        self._knowledge = KnowledgeAction(self._notes_roots, self._ollama)

        # Conversation backends
        self._conversation = ConversationResponder()
        self._local_conversation = LocalAIConversation(self._ollama)
        self._ai_conversation = AIConversation()

        # Pending confirmation state. A "guess" is an LLM-derived intent that
        # must be read back to the user before it goes through the normal
        # policy path; a non-guess has already passed the policy.
        self._pending_intent: Intent | None = None
        self._pending_confirmation_msg: str = ""
        self._pending_is_guess: bool = False
        self._pending_plan: list[Intent] | None = None  # a multi-step plan awaiting the user's go-ahead
        self._plan_rest: list[Intent] = []              # steps to resume after a mid-plan confirmation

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

        # --- Personality dials ("set humor to 60 percent") are handled before anything else.
        if self._pending_intent is None and (reply := handle_setting_command(text, self._settings)) is not None:
            self.state.set(AssistantState.SUCCESS)
            result = ActionResult(True, reply, AssistantState.SUCCESS)
            self._finish_turn(text, "PERSONALITY", result)
            return result

        # --- Workflows take priority over ordinary parsing.  Their steps still
        # pass through the same planner and safety policy as spoken commands.
        workflow = self._workflows.match(text)
        plugin = None if workflow else self._plugins.match(text)
        if workflow:
            intents, source = list(workflow.steps), "WORKFLOW"
        elif plugin:
            name = "PLUGIN_CONFIRM" if plugin.plugin.risk == "confirm" else "PLUGIN"
            intents, source = [Intent(name, application=plugin.plugin.name, query=text)], "PLUGIN"
        else:
            intents, source = self._parser.parse_multiple(text), "PARSER"

        # --- Regex found nothing: give the local model one chance, but only for
        # text that reads like a request. Plain chat goes straight to conversation.
        if (
            not workflow
            and intents[0].name == "UNKNOWN"
            and self._pending_intent is None
            and self._settings.get("llm_intent_enabled", True)
            and self._classifier.looks_like_command(text)
        ):
            llm_intent = None
            if self._looks_multi_step(text):
                # Sequencing words: let the planner decompose before a single
                # intent gets guessed for the whole sentence.
                steps = self._task_planner.plan(text)
                if len(steps) >= 2:
                    return self._propose_plan(text, steps)
                if len(steps) == 1:
                    llm_intent = steps[0]
            if llm_intent is None:
                llm_intent = self._classifier.classify(text)
            if llm_intent is not None:
                intents, source = [llm_intent], "LLM"
                if self.safe_mode and not self._allowed_in_safe_mode(llm_intent.name):
                    result = ActionResult(False, self._SAFE_MODE_REFUSAL, AssistantState.ERROR)
                    self._finish_turn(text, f"LLM:{llm_intent.name}", result)
                    return result
                if llm_intent.name not in self._READ_ONLY:
                    # The exact parser didn't understand this; the model guessed.
                    # Anything that changes state is read back before it runs.
                    self._pending_intent = llm_intent
                    self._pending_is_guess = True
                    self._pending_confirmation_msg = (
                        f"I think you want me to {describe_intent(llm_intent, self._applications._DISPLAY_NAMES)}. Should I?"
                    )
                    self.state.set(AssistantState.IDLE)
                    result = ActionResult(True, self._pending_confirmation_msg, AssistantState.IDLE,
                                          requires_confirmation=True, confirmation_intent=llm_intent)
                    self._finish_turn(text, f"LLM:{llm_intent.name}", result)
                    return result

        # --- Confirmation response path ---
        prefix = ""
        if self._pending_intent is not None:
            decision = self._confirmation_decision(text)
            new_command = decision is None and (workflow or intents[0].name != "UNKNOWN" or len(text.split()) > 3)
            if not new_command:
                result = self._handle_confirmation(decision)
                self._finish_turn(text, "CONFIRMATION", result)
                return result
            # A different command arrived: the pending action is abandoned, not kept forever.
            self._clear_pending()
            prefix = "Cancelled that. "

        logger.info("Intents via %s: %s", source, intents)
        result = self._run_plan(intents)
        if prefix:
            result = ActionResult(result.success, prefix + result.response, result.state,
                                  result.requires_confirmation, result.confirmation_intent)
        audit_intent = f"WORKFLOW:{workflow.name}" if workflow else ",".join(intent.name for intent in intents)
        if source == "LLM":
            audit_intent = f"LLM:{audit_intent}"
        self._finish_turn(text, audit_intent, result)
        return result

    def _finish_turn(self, text: str, intent: str, result: ActionResult) -> None:
        self.short_term.add("assistant", result.response)
        self._audit.record(text, intent, result.success, result.response)
        logger.info("AURA: %r  (success=%s)", result.response, result.success)

    # ------------------------------------------------------------------ #
    # Confirmation flow                                                    #
    # ------------------------------------------------------------------ #

    # Intents that only report; an LLM guess of one of these runs without a read-back.
    _READ_ONLY = frozenset({
        "CHECK_BATTERY", "CHECK_STORAGE", "CHECK_TIME", "READ_CLIPBOARD", "CHECK_NETWORK", "CHECK_IP",
        "TOP_PROCESSES", "SHOW_HISTORY", "LIST_WORKFLOWS", "LIST_TASKS", "RECALL", "RECALL_ALL",
        "FIND_FILE", "FIND_RECENT", "CHECK_WEATHER", "DAILY_BRIEFING", "DESCRIBE_SCREEN",
        "CALENDAR_DAY", "CALENDAR_NEXT", "NOTES_SEARCH", "NOTES_ASK", "NOTES_REINDEX",
    })

    _YES_WORDS = frozenset({"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "proceed", "affirmative", "correct"})
    _NO_WORDS = frozenset({"no", "nope", "cancel", "stop", "abort", "negative", "dont", "don't"})

    @classmethod
    def _confirmation_decision(cls, text: str) -> bool | None:
        """True for yes, False for no, None when the reply is neither."""
        n = re.sub(r"\b(?:please|aura|thanks|thank you)\b", " ", text.lower())
        n = re.sub(r"[^a-z' ]", " ", n)
        words = n.split()
        if not words:
            return None
        if words[0] in cls._YES_WORDS or n.strip().startswith(("go ahead", "do it")):
            return True
        if words[0] in cls._NO_WORDS or n.strip().startswith(("never mind", "nevermind")):
            return False
        return None

    _SAFE_MODE_REFUSAL = "Safe mode is on, so I only answer questions right now. Say 'exit safe mode' to unlock actions."

    @property
    def safe_mode(self) -> bool:
        return bool(self._settings.get("safe_mode", False))

    def _allowed_in_safe_mode(self, name: str) -> bool:
        """Safe mode = answers only: read-only intents, memory recall, and leaving safe mode."""
        return name in self._READ_ONLY or name in {
            "SAFE_MODE_ON", "SAFE_MODE_OFF", "UNKNOWN", "UNSUPPORTED_DANGEROUS", "PLUGIN",
        }

    def _clear_pending(self) -> None:
        self._pending_intent = None
        self._pending_confirmation_msg = ""
        self._pending_is_guess = False
        self._pending_plan = None
        self._plan_rest = []

    @staticmethod
    def _looks_multi_step(text: str) -> bool:
        return bool(re.search(r"\b(?:and then|then|after that|first|next|finally|and)\b|,", text, re.I)) or bool(
            re.match(r"^(?:set up|set me up|get me (?:set up|ready)|prepare|help me (?:start|get started)|start my)\b", text.strip(), re.I)
        )

    def _propose_plan(self, text: str, steps: list[Intent]) -> ActionResult:
        """Read a multi-step plan back and wait for a go-ahead before running any of it."""
        if self.safe_mode and any(not self._allowed_in_safe_mode(s.name) for s in steps):
            result = ActionResult(False, self._SAFE_MODE_REFUSAL, AssistantState.ERROR)
            self._finish_turn(text, "PLAN", result)
            return result
        names = [describe_intent(step, self._applications._DISPLAY_NAMES) for step in steps]
        listed = ", ".join(names[:-1]) + f" and {names[-1]}" if len(names) > 1 else names[0]
        self._pending_plan = steps
        self._pending_intent = steps[0]  # marks a confirmation as pending
        self._pending_is_guess = True
        self._pending_confirmation_msg = f"I'll do {len(steps)} things: {listed}. Go ahead?"
        self.state.set(AssistantState.IDLE)
        result = ActionResult(True, self._pending_confirmation_msg, AssistantState.IDLE,
                              requires_confirmation=True, confirmation_intent=steps[0])
        self._finish_turn(text, "PLAN:" + ",".join(s.name for s in steps), result)
        return result

    def _run_plan(self, steps: list[Intent]) -> ActionResult:
        result = self._planner.plan_and_execute(steps)
        if result.requires_confirmation:
            self._plan_rest = list(self._planner.remaining)
        return result

    def _handle_confirmation(self, decision: bool | None) -> ActionResult:
        yes = decision is True
        no = decision is False

        intent = self._pending_intent
        is_guess = self._pending_is_guess
        plan = self._pending_plan
        rest = self._plan_rest
        self._pending_intent = None
        self._pending_is_guess = False
        self._pending_plan = None
        self._plan_rest = []

        if yes:
            self._pending_confirmation_msg = ""
            if plan:
                return self._run_plan(plan)
            if is_guess:
                # Confirmed interpretation: now it takes the normal route, so
                # discovery, preflight and the security policy still apply.
                result = self._execute_intent(intent)  # type: ignore[arg-type]
            else:
                self.state.set(AssistantState.EXECUTING)
                outcome = self._remember_result(self._run_action(intent))  # type: ignore[arg-type]
                final_state = AssistantState.SUCCESS if outcome.success else AssistantState.ERROR
                self.state.set(final_state)
                result = ActionResult(outcome.success, outcome.response, final_state)
            if rest and not result.requires_confirmation:
                # The confirmed step was part of a plan: carry on with what's left.
                more = self._run_plan(rest)
                return ActionResult(result.success and more.success, f"{result.response} {more.response}",
                                    more.state, more.requires_confirmation, more.confirmation_intent)
            return result
        if no:
            self._pending_confirmation_msg = ""
            self.state.set(AssistantState.IDLE)
            what = "the plan" if plan or rest else "action"
            return ActionResult(True, f"Understood. {what.capitalize()} cancelled.", AssistantState.IDLE)
        # Unclear response — ask again
        self._pending_intent = intent
        self._pending_is_guess = is_guess
        self._pending_plan = plan
        self._plan_rest = rest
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

        # --- "this file" / "that" / "it" → whatever the last turn was about.
        resolved = self._resolve_references(intent)
        if isinstance(resolved, ActionResult):
            return resolved
        intent = resolved

        # --- Git intents carry the repository name so confirmations can say where.
        if intent.name in self._GIT_INTENTS and intent.value is None:
            repo = self._repository()
            if repo is not None:
                intent = Intent(intent.name, application=intent.application, query=intent.query,
                                key=intent.key, value=repo.name, destination=intent.destination)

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
            self._pending_is_guess = False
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
        result = self._remember_result(self._run_action(intent))
        final_state = AssistantState.SUCCESS if result.success else AssistantState.ERROR
        self.state.set(final_state)
        return ActionResult(result.success, result.response, final_state)

    def _resolve_references(self, intent: Intent) -> Intent | ActionResult:
        """Replace pronoun placeholders with concrete targets from context."""
        if intent.name in {"DELETE_FILE", "RENAME_FILE", "MOVE_FILE"} and self.context.is_placeholder(intent.query):
            path = self.context.resolve_path(intent.query)
            if path is None:
                self.state.set(AssistantState.ERROR)
                return ActionResult(False, "Which file do you mean? Find it first, or say its full path.", AssistantState.ERROR)
            return Intent(intent.name, application=intent.application, query=path, key=intent.key,
                          value=intent.value, destination=intent.destination)
        if intent.name == "FORGET" and self.context.is_placeholder(intent.key):
            if not self.context.last_memory_key:
                self.state.set(AssistantState.ERROR)
                return ActionResult(False, "Forget what? Tell me the thing to forget, or ask what I remember.", AssistantState.ERROR)
            return Intent("FORGET", key=self.context.last_memory_key)
        return intent

    def _remember_result(self, result: ExecutionResult) -> ExecutionResult:
        if result.success and result.path:
            self.context.last_path = Path(result.path)
        return result

    _GIT_INTENTS = frozenset({"GIT_STATUS", "GIT_COMMAND", "GIT_BRANCH", "GIT_CHECKOUT", "GIT_COMMIT", "GIT_PUSH", "GIT_PULL", "RUN_TESTS"})

    def _repository(self) -> Path | None:
        """The repository git commands apply to: the current project, else the working directory."""
        for candidate in (self.context.last_project, Path.cwd()):
            if candidate and DeveloperAction.is_repository(candidate):
                return Path(candidate)
        return None

    def _preflight(self, intent: Intent) -> str | None:
        if self.safe_mode and not self._allowed_in_safe_mode(intent.name):
            return self._SAFE_MODE_REFUSAL
        if intent.name in self._GIT_INTENTS and intent.name != "RUN_TESTS" and self._repository() is None:
            return "I don't know which project you mean. Say 'open my [name] project' first."
        if intent.name == "GIT_BRANCH" and not DeveloperAction.valid_branch(intent.query):
            return f"'{intent.query}' isn't a valid branch name. Use letters, numbers, dots, dashes or slashes."
        if intent.name == "GIT_CHECKOUT" and not DeveloperAction.valid_branch(intent.query):
            return f"'{intent.query}' isn't a valid branch name."
        if intent.name == "GIT_COMMIT" and not (intent.query or "").strip():
            return "What should the commit message be? Say: commit with message [your message]."
        if intent.name in {"CREATE_FOLDER", "CREATE_FILE"} and intent.destination:
            if self._files.resolve_location(intent.destination, self.long_term.recall(intent.destination)) is None:
                return f"I couldn't find a folder called '{intent.destination}' to put that in."
        if intent.name == "RENAME_FILE" and not intent.destination:
            return "What should I rename it to? Say: rename [file] to [new name]."
        if intent.name == "MOVE_FILE" and not intent.destination:
            return "Where should I move it? Say: move [file] to [folder]."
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
            browser = app or self.long_term.recall("browser")
            if browser and ApplicationAction.is_known(browser):
                return self._applications.open(browser)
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
            plugins = self._plugins.names()
            parts = []
            if names:
                parts.append("workflows: " + ", ".join(names))
            if plugins:
                parts.append("plugins: " + ", ".join(plugins))
            return ExecutionResult(True, ("Available " + "; ".join(parts) + ".") if parts else "You have no custom workflows or plugins yet.")
        if n in {"PLUGIN", "PLUGIN_CONFIRM"}:
            ctx = PluginContext(recall=self.long_term.recall, remember=self.long_term.remember,
                                setting=self._settings.get, dry_run=self._dry_run)
            return self._plugins.run(app, query, ctx)
        if n == "SAFE_MODE_ON":
            self._settings.set("safe_mode", True)
            return ExecutionResult(True, "Safe mode on. I'll only answer questions until you say 'exit safe mode'.")
        if n == "SAFE_MODE_OFF":
            self._settings.set("safe_mode", False)
            return ExecutionResult(True, "Safe mode off. Actions are back.")
        if n == "CHECK_WEATHER":
            return self._weather.today(self._city())
        if n == "CALENDAR_DAY":
            return self._calendar.day(self._calendar_source(), 1 if query == "tomorrow" else 0)
        if n == "CALENDAR_NEXT":
            return self._calendar.next_event(self._calendar_source())
        if n == "GITHUB_MINE":
            return self._github.open_my(query or "pulls")
        if n == "GITHUB_REPO":
            return self._github.open_repo(self._repository(), query)
        if n == "NOTES_SEARCH":
            return self._knowledge.search(query)
        if n == "NOTES_ASK":
            return self._knowledge.ask(query)
        if n == "NOTES_REINDEX":
            index = self._knowledge._get_index()
            if index is None:
                return self._knowledge._needs_roots()
            count = index.refresh(force=True)
            return ExecutionResult(True, f"Indexed {count} passages from your notes.")
        if n == "DESCRIBE_SCREEN":
            if not self._settings.get("screen_awareness_enabled", True):
                return ExecutionResult(False, "Screen awareness is turned off in Settings.")
            return self._screen.describe(query, intent.value or "window")
        if n == "DAILY_BRIEFING":
            return ExecutionResult(True, self.briefing())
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
        if n in {"CREATE_FOLDER", "CREATE_FILE"}:
            parent = None
            if intent.destination:
                parent = self._files.resolve_location(intent.destination, self.long_term.recall(intent.destination))
                if parent is None:
                    return ExecutionResult(False, f"I couldn't find a folder called '{intent.destination}' to put that in.")
            if n == "CREATE_FOLDER":
                return self._files.create_folder(query or "New Folder", parent)
            return self._files.create_file(query or "new_file.txt", parent)
        if n == "FIND_FILE":
            return self._files.find_file(query)
        if n == "FIND_RECENT":
            return self._files.recent_files(query or "today")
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
                self.context.last_memory_key = intent.key
                if intent.key == "browser":
                    return ExecutionResult(True, f"Got it. I'll use {self._applications.display_name(intent.value)} as your browser.")
                return ExecutionResult(True, f"Got it. I'll remember that your {intent.key} is {intent.value}.")
            # Fallback: store full sentence
            self.long_term.remember(query, query)
            self.context.last_memory_key = query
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
            stored = self._recall_path(query)
            if stored:
                target = Path(stored).expanduser()
                if target.is_file():
                    return self._files.find_file(target.stem, search_root=str(target.parent))
                return self._files.open_folder(stored)
            # Not remembered: maybe it's a file ("open my resume").
            found = self._files.find_file(query)
            if found.success:
                return found
            return ExecutionResult(False, f"I don't remember a path for '{query}' and couldn't find a matching file. You can say: remember that my {query} is [path].")

        # ---- Projects ----
        if n == "OPEN_PROJECT":
            return self._open_project(query, terminal=intent.value == "terminal")

        # ---- Developer ----
        repo = self._repository()
        if n == "GIT_STATUS":
            return self._developer.git_status(str(repo) if repo else None)
        if n == "GIT_COMMAND":
            return self._developer.git_command(query, str(repo) if repo else None)
        if n == "GIT_BRANCH":
            return self._developer.create_branch(query, repo)  # type: ignore[arg-type]
        if n == "GIT_CHECKOUT":
            return self._developer.checkout(query, repo)  # type: ignore[arg-type]
        if n == "GIT_COMMIT":
            return self._developer.commit_all(query, repo)  # type: ignore[arg-type]
        if n == "GIT_PUSH":
            return self._developer.push(repo)  # type: ignore[arg-type]
        if n == "GIT_PULL":
            return self._developer.pull(repo)  # type: ignore[arg-type]
        if n == "RUN_TESTS":
            return self._developer.run_tests(str(self.context.last_project) if self.context.last_project else None)
        if n == "START_DEV_SERVER":
            return self._developer.open_terminal(str(self.context.last_project) if self.context.last_project else None)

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

        # Fallback — should not happen in normal use
        logger.warning("Unhandled intent: %s", n)
        return ExecutionResult(False, "That capability isn't available yet. Try rephrasing the request.")

    def _notes_roots(self) -> list[str]:
        roots = [str(r) for r in (self._settings.get("notes_roots") or [])]
        for key in ("notes folder", "notes", "knowledge base", "docs folder"):
            value = self.long_term.recall(key)
            if value:
                roots.append(value)
        return roots

    def _calendar_source(self) -> str | None:
        for key in ("calendar link", "calendar", "calendar url"):
            value = self.long_term.recall(key)
            if value:
                return value
        return self._settings.get("calendar_ics") or None

    def _city(self) -> str | None:
        return self.long_term.recall("city") or self.long_term.recall("location") or (self._settings.get("weather_city") or None)

    def briefing(self) -> str:
        """A spoken summary of the day: date, weather (if a city is known), battery, tasks."""
        from datetime import datetime

        now = datetime.now()
        parts = [f"It's {now.strftime('%A, %B %d')}, {now.strftime('%I:%M %p').lstrip('0')}."]
        city = self._city()
        if city:
            weather = self._weather.today(city)
            if weather.success:
                parts.append(weather.response)
        source = self._calendar_source()
        if source:
            agenda = self._calendar.day(source, 0)
            if agenda.success:
                parts.append(agenda.response)
        battery = self._system.battery()
        if battery.success:
            parts.append(battery.response)
        tasks = self._productivity.list_tasks()
        parts.append(tasks.response if tasks.success else "")
        return " ".join(p for p in parts if p)

    def _open_project(self, name: str, *, terminal: bool = False) -> ExecutionResult:
        """Resolve a project by name (memory first, then the project roots) and open it."""
        path_text = self._recall_path(f"{name} project") or self._recall_path(name)
        path = Path(path_text).expanduser() if path_text else None
        if path is None or not path.is_dir():
            roots = [Path(r).expanduser() for r in self._settings.get("project_roots", []) or []]
            remembered_root = self.long_term.recall("projects folder")
            if remembered_root:
                roots.append(Path(remembered_root).expanduser())
            roots += self._projects.default_roots()
            path = self._projects.find(name, [r for r in roots if r.is_dir()])
            if path is None:
                return ExecutionResult(
                    False,
                    f"I couldn't find a project called '{name}'. Say: remember that my {name} project is [path].",
                )
            self.long_term.remember(f"{name} project", str(path))
        self.context.last_project = path
        self.long_term.remember("current project", str(path))
        if terminal:
            return self._developer.open_terminal(str(path))
        return self._projects.open(path, name)

    def _recall_path(self, query: str) -> str | None:
        """Look a phrase up in long-term memory, tolerating "folder"/"project" suffixes."""
        base = query.strip().lower()
        candidates = [base, f"{base} folder", f"{base} project", f"{base} path"]
        for suffix in (" folder", " directory", " path", " project"):
            if base.endswith(suffix):
                candidates.append(base[: -len(suffix)])
        for key in candidates:
            value = self.long_term.recall(key)
            if value:
                return value
        hits = self.long_term.search(base)
        return next(iter(hits.values()), None) if len(hits) == 1 else None

    # ------------------------------------------------------------------ #
    # Conversation fallback                                                #
    # ------------------------------------------------------------------ #

    def _respond_conversation(self, text: str) -> ActionResult:
        """Route to conversation backends in priority order.

        The backends receive the shared short-term history, which includes
        what the command system did ("Opening Chrome."), so they never have
        to invent it. The current utterance is the last entry; it is passed
        separately.
        """
        history = self.short_term.get_context()[:-1]
        response = (
            self._local_conversation.respond(text, history)
            or self._ai_conversation.respond(text, history)
            or self._conversation.respond(text)
        )
        self.state.set(AssistantState.SUCCESS)
        return ActionResult(True, response, AssistantState.SUCCESS)
