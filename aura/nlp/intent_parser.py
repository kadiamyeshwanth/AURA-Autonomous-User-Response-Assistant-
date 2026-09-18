from __future__ import annotations

import re

from aura.core.models import Intent

_I = re.IGNORECASE


class IntentParser:
    """Deterministic natural-language → Intent mapper.

    Design rules, in priority order:

    1. **Never destroy information.** Matching is case-insensitive, but slots
       (search queries, file names, memory values) are taken from the user's
       original text so ``D:/Projects`` and ``finish BTP`` keep their casing.
    2. **Specific before generic.** Rules are grouped by how unambiguous they
       are; an explicit "search YouTube for …" is checked long before the
       bare word "play", and a known application only fires when the user
       used an action verb ("open VS Code"), never because a sentence
       happened to contain "code".
    3. **Questions are conversation.** Anything shaped like a question that
       isn't about AURA's own state (battery, time, memories, …) falls
       through to ``UNKNOWN`` so the conversation layer answers it.
    4. **Compound commands split only when every part is actionable.**
       "open chrome and vs code" becomes two intents; "search for cats and
       dogs" stays one search.

    This class is the fast, offline path. An optional LLM classifier handles
    what it cannot (see ``aura.nlp.llm_intent``).
    """

    # ------------------------------------------------------------------ #
    # Vocabulary                                                           #
    # ------------------------------------------------------------------ #

    _APPLICATIONS: dict[str, str] = {
        # System tools
        "calculator": "calculator",
        "calc": "calculator",
        "notepad++": "notepad++",
        "notepad": "notepad",
        "file explorer": "file_explorer",
        "explorer": "file_explorer",
        "command prompt": "command_prompt",
        "cmd": "command_prompt",
        "powershell": "powershell",
        "windows terminal": "windows_terminal",
        "terminal": "windows_terminal",
        "task manager": "task_manager",
        # Browsers (also handled by the browser rule; kept for "close chrome")
        "google chrome": "chrome",
        "chrome": "chrome",
        "microsoft edge": "edge",
        "edge": "edge",
        "firefox": "firefox",
        "brave": "brave",
        "opera": "opera",
        # Dev tools
        "visual studio code": "vscode",
        "vs code": "vscode",
        "vscode": "vscode",
        "code": "vscode",
        "code editor": "vscode",
        "editor": "vscode",
        "ide": "vscode",
        "text editor": "notepad",
        "visual studio": "visual_studio",
        "pycharm": "pycharm",
        "intellij": "intellij",
        "git bash": "git_bash",
        "postman": "postman",
        "docker": "docker",
        "android studio": "android_studio",
        # Communication
        "discord": "discord",
        "slack": "slack",
        "microsoft teams": "teams",
        "teams": "teams",
        "telegram": "telegram",
        "whatsapp": "whatsapp",
        "zoom": "zoom",
        # Media / Entertainment
        "spotify": "spotify",
        "vlc": "vlc",
        "media player": "windows_media_player",
        # Productivity
        "microsoft word": "word",
        "word": "word",
        "microsoft excel": "excel",
        "excel": "excel",
        "powerpoint": "powerpoint",
        "onenote": "onenote",
        "outlook": "outlook",
        "notion": "notion",
        "obsidian": "obsidian",
        # System
        "control panel": "control_panel",
        "paint": "paint",
        "snipping tool": "snipping_tool",
        "clock": "clock",
        "calendar": "calendar_app",
        "store": "windows_store",
    }

    _BROWSERS: dict[str, str] = {
        "google chrome": "chrome", "chrome": "chrome",
        "microsoft edge": "edge", "edge": "edge",
        "firefox": "firefox", "brave": "brave", "opera": "opera",
    }

    # Well-known sites so "open GitHub" is a website, not an app search.
    _SITES: dict[str, str] = {
        "github": "github.com",
        "gmail": "mail.google.com",
        "google drive": "drive.google.com",
        "drive": "drive.google.com",
        "google maps": "maps.google.com",
        "maps": "maps.google.com",
        "stack overflow": "stackoverflow.com",
        "stackoverflow": "stackoverflow.com",
        "reddit": "reddit.com",
        "twitter": "x.com",
        "linkedin": "linkedin.com",
        "chatgpt": "chatgpt.com",
        "netflix": "netflix.com",
        "amazon": "amazon.com",
        "wikipedia": "wikipedia.org",
        "whatsapp web": "web.whatsapp.com",
    }

    _FOLDERS = ("downloads", "documents", "desktop", "pictures", "music", "videos", "onedrive", "appdata")

    _OPEN_VERBS = r"(?:open|launch|start|run|bring up|fire up|boot up|open up|pull up)"
    _DURATION = r"(\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)"
    _CLOCK = r"(\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)?|noon|midnight)"
    _FILE_LIKE = re.compile(r"[\\/]|\.\w{1,5}$|^(?:this|that|it|the file|this file|that file|the folder|this folder|that folder)$", _I)
    _FILE_CUES = re.compile(
        r"\b(?:files?|folders?|directory|documents?|pdfs?|docx?|xlsx?|pptx?|txt|csv|png|jpe?g|mp[34]|zip|exe|"
        r"spreadsheet|presentation|photo|picture|image|video|screenshot)\b", _I)
    _WEB_CUES = re.compile(r"\b(?:google|the web|the internet|online|web)\b", _I)

    # Words that look like memory keys but belong to system queries.
    _NOT_A_MEMORY_KEY = re.compile(
        r"\b(?:time|date|battery|storage|version|clipboard|ip|ip address|internet|wifi|wi-fi|cpu|ram|memory|"
        r"resources|tasks?|todo|to-do|history|memories|workflows|skills|weather|briefing|calendar|schedule|"
        r"meeting|meetings|next meeting|notes)\b", _I)

    _SPLIT = re.compile(r"\s*,\s*|\s+and then\s+|\s+and\s+|\s+then\s+|\s+also\s+|\s+after that\s+", _I)

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def parse(self, text: str) -> Intent:
        """Parse a single utterance into the most specific Intent."""
        return self._classify(self._clean(text))

    def parse_multiple(self, text: str) -> list[Intent]:
        """Split compound commands into one Intent per actionable part.

        The utterance is split on and/then/also/commas. If *every* part maps
        to a real intent the parts are returned in order; otherwise the whole
        utterance is parsed as one command so "search for cats and dogs" is
        not chopped in half.
        """
        cleaned = self._clean(text)
        parts = [self._clean(p) for p in self._SPLIT.split(cleaned)]
        parts = [p for p in parts if p]
        if len(parts) > 1:
            intents = [self._classify(p) for p in parts]
            if all(i.name != "UNKNOWN" for i in intents):
                return intents
        return [self._classify(cleaned)]

    # ------------------------------------------------------------------ #
    # Normalisation                                                        #
    # ------------------------------------------------------------------ #

    _PREAMBLE = re.compile(
        r"^(?:(?:hey|hi|hello|ok|okay|yo)[,!. ]+)?"
        r"(?:(?:aura|ara|ora|yara|hara|aaram|aurora|oro)[,!. ]+)?"
        r"(?:(?:can|could|would|will) you (?:please )?|please |i want you to |i need you to |i'd like you to |go ahead and )*"
        r"(?:(?:and|then|also|now|next)\s+)?",
        _I,
    )

    @classmethod
    def _clean(cls, text: str) -> str:
        """Collapse whitespace, drop trailing punctuation and wake-word preambles.

        Casing is preserved: this is the text slots are extracted from.
        """
        t = re.sub(r"\s+", " ", text).strip().strip(" .?!,")
        t = cls._PREAMBLE.sub("", t, count=1).strip()
        return t.strip(" .?!,")

    # ------------------------------------------------------------------ #
    # Classification                                                       #
    # ------------------------------------------------------------------ #

    def _classify(self, t: str) -> Intent:
        if not t:
            return Intent("UNKNOWN")
        for rule in (
            self._match_dangerous,
            self._match_meta,
            self._match_memory_management,
            self._match_system_queries,
            self._match_system_control,
            self._match_volume,
            self._match_productivity,
            self._match_web,
            self._match_media,
            self._match_browser,
            self._match_folders,
            self._match_files,
            self._match_developer,
            self._match_close,
            self._match_recall,
            self._match_window,
            self._match_memory_path,
            self._match_applications,
            self._match_generic_open,
        ):
            intent = rule(t)
            if intent is not None:
                return intent
        return Intent("UNKNOWN")

    # ---- helpers ---------------------------------------------------------

    @staticmethod
    def _s(pattern: str, text: str) -> re.Match[str] | None:
        return re.search(pattern, text, _I)

    @staticmethod
    def _strip(value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().strip("\"'").strip(" .?!,")
        return value or None

    # ---- 1. dangerous ----------------------------------------------------

    def _match_dangerous(self, t: str) -> Intent | None:
        if self._s(r"\b(?:format|wipe|erase)\b.{0,30}\b(?:disk|drive|computer|pc|laptop|ssd|hard drive)\b", t):
            return Intent("UNSUPPORTED_DANGEROUS")
        return None

    # ---- 2. meta ---------------------------------------------------------

    def _match_meta(self, t: str) -> Intent | None:
        if self._s(r"\b(?:show|list|what are)\b.{0,10}\b(?:workflows|skills|automations|plugins)\b", t):
            return Intent("LIST_WORKFLOWS")
        if self._s(r"^(?:give me |read me |run |start |do )?(?:my |the )?(?:daily |morning )?briefing(?: please)?$|^brief me$|\bwhat(?:'s| is) my day (?:like|looking like)\b|\bhow(?:'s| is) my day looking\b|\bwhat do i have (?:on )?today\b", t):
            return Intent("DAILY_BRIEFING")
        if self._s(r"^(?:enter|enable|turn on|start|activate|go into|switch to) safe mode$|^safe mode on$", t):
            return Intent("SAFE_MODE_ON")
        if self._s(r"^(?:exit|leave|disable|turn off|stop|deactivate|end) safe mode$|^safe mode off$", t):
            return Intent("SAFE_MODE_OFF")
        screen = self._match_screen(t)
        if screen is not None:
            return screen
        # Personal knowledge: "search my notes for X", "ask my notes: what did I decide about Y"
        m = self._s(r"^(?:search|look through|grep|find in) (?:my |the )?(?:notes|docs|documents|knowledge base|files|code|project) (?:for |about )?(.+)$", t)
        if m:
            return Intent("NOTES_SEARCH", query=self._strip(m.group(1)))
        m = self._s(r"^(?:ask my (?:notes|docs|knowledge base)[:,]? |according to my (?:notes|docs)[:,]? |from my notes[:,]? |what do my (?:notes|docs) say about |what did i (?:write|note|say) about )(.+)$", t)
        if m:
            return Intent("NOTES_ASK", query=self._strip(m.group(1)))
        if self._s(r"^(?:re)?index (?:my )?(?:notes|docs|knowledge base)$|^rebuild (?:the )?(?:notes |knowledge )?index$", t):
            return Intent("NOTES_REINDEX")
        # Calendar
        if self._s(r"\b(?:when(?:'s| is) my next (?:meeting|event|appointment|call)|what(?:'s| is) next on my calendar|next (?:meeting|event) on my calendar)\b", t):
            return Intent("CALENDAR_NEXT")
        m = self._s(r"^(?:what(?:'s| is| do i have) on my (?:calendar|schedule|agenda)|what (?:meetings|events|appointments) do i have|do i have (?:any )?(?:meetings|events|appointments)|(?:show|read)(?: me)? my (?:calendar|schedule|agenda)|my (?:calendar|schedule|agenda) for)(?: (today|tomorrow))?$", t)
        if m:
            return Intent("CALENDAR_DAY", query=(m.group(1) or "today").lower())
        # GitHub (account pages need no repository; repo pages use the current project's remote)
        if self._s(r"^(?:open|show|go to)(?: up)?(?: my)? (?:pull requests|prs|pulls)(?: on github)?$", t):
            return Intent("GITHUB_MINE", query="pulls")
        if self._s(r"^(?:open|show|go to)(?: up)?(?: my)? (?:issues(?: assigned to me)?|assigned issues)(?: on github)?$", t):
            return Intent("GITHUB_MINE", query="issues")
        if self._s(r"^(?:open|show|go to)(?: up)?(?: my)? (?:github )?notifications$", t):
            return Intent("GITHUB_MINE", query="notifications")
        m = self._s(r"^(?:open|show|go to)(?: up)? (?:this|the|the current|my current) (?:repo|repository|project)(?:'s)? ?(pull requests|prs|pulls|issues|actions|workflows)?(?: on github| page)?$|^(?:open|show) (?:this|the) (?:repo|project) on github$", t)
        if m:
            page = (m.group(1) or "").lower()
            page = {"prs": "pulls", "pull requests": "pulls", "workflows": "actions"}.get(page, page)
            return Intent("GITHUB_REPO", query=page)
        if self._s(r"\b(?:weather|forecast)\b|\b(?:is it|will it|is it going to) (?:rain|snow|be (?:hot|cold|sunny|cloudy))\b|\btemperature outside\b|\bhow (?:hot|cold) is it\b", t):
            return Intent("CHECK_WEATHER")
        if self._s(r"\b(?:show|open|read|list)\b.{0,10}\b(?:command |action )?history\b", t):
            return Intent("SHOW_HISTORY")
        return None

    def _match_screen(self, t: str) -> Intent | None:
        """Questions about what is visible: answered from a screenshot by the local vision model."""
        whole = r"(?:my |the |this )?(?:whole |entire |full )?screen"
        if self._s(rf"^(?:what(?:'s| is) (?:on|in) {whole}|(?:describe|read|summari[sz]e|explain|look at|check) {whole}|what am i looking at|what(?:'s| is) (?:this|on my display))$", t):
            scope = "screen" if self._s(r"\bscreen\b|\bdisplay\b", t) else "window"
            return Intent("DESCRIBE_SCREEN", query=t, value=scope)
        if self._s(r"^(?:what(?:'s| is| does) (?:this|that|the) (?:error|exception|warning|message|dialog|popup|code|button|text|page|window|highlight)|"
                   r"why is (?:this|that|the|my) .*(?:red|highlighted|underlined|failing|broken|greyed out|grayed out)|"
                   r"(?:read|explain|summari[sz]e|translate|describe) (?:this|that|the current) (?:error|page|window|text|code|dialog|message|article|email|screen)|"
                   r"what does (?:this|that) (?:say|mean|do)|what(?:'s| is) wrong (?:here|with this)|help me with this (?:error|code|page)|"
                   r"(?:read|explain) (?:this|that|it)(?: to me| for me)?)\b", t):
            return Intent("DESCRIBE_SCREEN", query=t, value="window")
        return None

    # ---- 3. memory management --------------------------------------------

    def _match_memory_management(self, t: str) -> Intent | None:
        if self._s(r"what do you (?:know|remember) about me|what do you remember\b|(?:show|list)(?: me)?(?: my| all)?(?: stored)? memories|what have you (?:stored|remembered|saved)", t):
            return Intent("RECALL_ALL")
        if self._s(r"\bforget (?:everything|all|all memories|all my memories|everything about me)\b|\b(?:delete|clear|erase|wipe|remove) (?:all )?(?:of )?(?:my |your )?memories\b", t):
            return Intent("FORGET_ALL")
        m = self._s(r"^forget (?:about )?(?:my |the )?(.+)$", t)
        if m:
            return Intent("FORGET", key=self._strip(m.group(1)))
        m = self._s(r"^(?:remember|note|store|save|keep in mind)(?: that)?(?: my)? (.+)$", t)
        if m:
            body = m.group(1)
            pref = self._s(r"^i (?:prefer|like|use|always use) (.+)$", body)
            if pref:
                value = self._strip(pref.group(1)) or ""
                if value.lower() in self._BROWSERS:
                    return Intent("REMEMBER", query=body, key="browser", value=self._BROWSERS[value.lower()])
                return Intent("REMEMBER", query=body, key=f"preference: {value}", value=value)
            kv = self._s(r"^(.+?)\s+(?:is|are|=|:)\s+(.+)$", body)
            if kv:
                return Intent("REMEMBER", query=body, key=self._strip(kv.group(1)), value=self._strip(kv.group(2)))
            return Intent("REMEMBER", query=body)
        return None

    # ---- 4. system queries (read-only) ------------------------------------

    def _match_system_queries(self, t: str) -> Intent | None:
        if self._s(r"\b(?:what(?:'s| is) (?:in|on)|read|show|check)\b.{0,6}\bclipboard\b|^clipboard$", t):
            return Intent("READ_CLIPBOARD")
        if self._s(r"\b(?:am i|are we) (?:online|connected|on wifi|on the internet)|\b(?:internet|wifi|wi-fi|network) (?:status|connection|connected|working)\b|\bis the (?:internet|wifi|wi-fi|network) (?:working|up|on|down|connected)\b", t):
            return Intent("CHECK_NETWORK")
        if self._s(r"\b(?:what(?:'s| is)|show|check)\b.{0,6}\b(?:my )?ip(?: address)?\b|^ip address$|^my ip$", t):
            return Intent("CHECK_IP")
        if self._s(r"(?:what(?:'s| is) (?:using|eating|hogging|taking)|\btop|\bhighest|\bmost)\b.{0,15}\b(?:cpu|ram|memory|resources)\b", t):
            return Intent("TOP_PROCESSES")
        if self._s(r"\b(?:battery|charging|charge level)\b", t):
            return Intent("CHECK_BATTERY")
        if self._s(r"\b(?:storage|disk space|free space|space left|hard drive space)\b", t):
            return Intent("CHECK_STORAGE")
        if self._s(r"\bwhat(?:'s| is)(?: the)? (?:time|date|day)\b|\bwhat time is it\b|\bcurrent (?:time|date)\b|\bwhat day is it\b|\btell me the time\b", t):
            return Intent("CHECK_TIME")
        return None

    # ---- 5. system control -------------------------------------------------

    def _match_system_control(self, t: str) -> Intent | None:
        tail = r"(?: the| my| this)?(?: laptop| pc| computer| machine| system| screen| workstation)?(?: now| please)?$"
        if self._s(r"\b(?:take|capture|grab|snap)\b.{0,15}\b(?:screenshot|screen shot|screen)\b|^screenshot$", t):
            return Intent("TAKE_SCREENSHOT")
        if self._s(r"^lock" + tail, t):
            return Intent("LOCK_PC")
        if self._s(r"^(?:shut ?down|power off|turn off|switch off|power down)" + tail, t):
            return Intent("SHUTDOWN")
        if self._s(r"^(?:restart|reboot)" + tail, t):
            return Intent("RESTART")
        if self._s(r"\b(?:sign out|log out|logout|log off|sign off)\b", t):
            return Intent("SIGN_OUT")
        if self._s(rf"^{self._OPEN_VERBS}(?: the| my)?(?: windows| system| pc)? settings$|^settings$", t):
            return Intent("OPEN_SETTINGS")
        return None

    # ---- 6. volume -----------------------------------------------------------

    def _match_volume(self, t: str) -> Intent | None:
        m = self._s(r"\b(?:set|change|put|make|reduce|lower|raise|increase|turn|adjust)\b.{0,10}\bvolume\b.{0,6}?\b(?:to|at)?\s*(\d{1,3})\s*(?:%|percent)?$|^volume (?:to |at )?(\d{1,3})\s*(?:%|percent)?$", t)
        if m:
            return Intent("SET_VOLUME", query=m.group(1) or m.group(2))
        if self._s(r"\bunmute\b", t):
            return Intent("UNMUTE")
        if self._s(r"\bmute\b", t):
            return Intent("MUTE")
        if self._s(r"\bvolume up\b|\b(?:increase|raise|turn up|crank up|boost|bump up)(?: the| my)? volume\b|\bturn (?:it|the volume|the sound) up\b|\blouder\b|\bvolume higher\b", t):
            return Intent("VOLUME_UP")
        if self._s(r"\bvolume down\b|\b(?:decrease|lower|reduce|turn down)(?: the| my)? volume\b|\bturn (?:it|the volume|the sound) down\b|\bquieter\b|\bsofter\b|\bvolume lower\b", t):
            return Intent("VOLUME_DOWN")
        return None

    # ---- 7. productivity -----------------------------------------------------

    def _match_productivity(self, t: str) -> Intent | None:
        # Focus / pomodoro: "start a 25-minute focus session", "start focus session for 30"
        m = self._s(r"^(?:start|begin|launch|run)(?: a| an| the| my)?(?: (\d+)[- ]?(?:minutes?|mins?))? (?:pomodoro|focus|deep work|work|study)(?: session| timer| mode| block)?(?: (?:for|of) (\d+)(?: ?(?:minutes?|mins?))?)?$", t)
        if m:
            return Intent("START_FOCUS", query=m.group(1) or m.group(2) or "25")

        # Timer: "set a timer for 10 minutes", "10 minute timer", "timer 5 min"
        m = self._s(rf"\b(?:set|start)(?: a| the)? timer(?: for)? {self._DURATION}$|\b(?:set|start)(?: a| the)? {self._DURATION} timer$|^timer(?: for)? {self._DURATION}$", t)
        if m:
            n, unit = next((g for g in zip(m.groups()[::2], m.groups()[1::2]) if g[0]), (None, None))
            return Intent("SET_TIMER", query=f"{n} {unit}")

        # Reminders: relative ("in 10 minutes") or absolute ("at 8 pm"), message before or after.
        m = self._s(rf"^remind me (?:to |that |about )?(.+?) (?:in|after) {self._DURATION}$", t)
        if m:
            return Intent("SET_REMINDER", query=self._strip(m.group(1)), value=f"{m.group(2)} {m.group(3)}")
        m = self._s(rf"^remind me (?:in|after) {self._DURATION}(?: to | that | about |: )?(.*)$", t)
        if m:
            return Intent("SET_REMINDER", query=self._strip(m.group(3)) or "that", value=f"{m.group(1)} {m.group(2)}")
        m = self._s(rf"^remind me (?:to |that |about )?(.+?) at {self._CLOCK}$", t)
        if m:
            return Intent("SET_REMINDER", query=self._strip(m.group(1)), value=m.group(2).strip())
        m = self._s(rf"^remind me at {self._CLOCK}(?: to | that | about |: )?(.*)$", t)
        if m:
            return Intent("SET_REMINDER", query=self._strip(m.group(2)) or "that", value=m.group(1).strip())
        m = self._s(rf"^set (?:a |an )?(?:reminder|alarm) (?:for|at) {self._CLOCK}(?: to | that | about |: )?(.*)$", t)
        if m:
            return Intent("SET_REMINDER", query=self._strip(m.group(2)) or "that", value=m.group(1).strip())

        # Tasks
        tasks = r"(?:to-?do list|todo|to-?dos|tasks?|task list)"
        m = self._s(rf"^(?:add|put|note)\s+[\"']?(.+?)[\"']?\s+(?:to|on|in|onto)\s+(?:my |the )?{tasks}$|^(?:add|create|new) (?:a )?task[:\s]+(.+)$", t)
        if m:
            return Intent("ADD_TASK", query=self._strip(m.group(1) or m.group(2)))
        if self._s(rf"\b(?:show|list|read|what are|what's on|what is on|check)\b.{{0,8}}\b(?:my |the )?{tasks}\b", t):
            return Intent("LIST_TASKS")
        if self._s(rf"\b(?:clear|delete|remove|empty|wipe)\b.{{0,8}}\b(?:my |the |all )?{tasks}\b", t):
            return Intent("CLEAR_TASKS")
        return None

    # ---- 8. web ----------------------------------------------------------------

    def _match_web(self, t: str) -> Intent | None:
        # YouTube
        m = self._s(r"\b(?:search|find|look up|look for)(?: on| in)? youtube(?: for| about)? (.+)$", t)
        if m:
            return Intent("SEARCH_YOUTUBE", query=self._strip(m.group(1)))
        m = self._s(r"\b(?:search|find|look up|look for|play)(?: for| about)? (.+?) on youtube$", t)
        if m:
            return Intent("SEARCH_YOUTUBE", query=self._strip(m.group(1)))
        if self._s(rf"^{self._OPEN_VERBS}(?: up)?(?: the| my)? youtube$|^(?:go to|visit) youtube$|^youtube$", t):
            return Intent("OPEN_YOUTUBE")

        # Explicit domain
        m = self._s(r"\b(?:open|go to|visit|launch|navigate to|bring up|pull up)\s+(?:the |my )?((?:[a-z0-9-]+\.)+(?:com|org|net|io|in|ai|dev|co|edu|gov|me|app|xyz|uk|us)\b(?:/\S*)?)$", t)
        if m:
            return Intent("OPEN_WEBSITE", query=m.group(1).lower())

        # Well-known sites
        m = self._s(r"^(?:open|go to|visit|launch|bring up|pull up|show me)\s+(?:the |my )?([a-z ]+?)(?: website| site| page)?$", t)
        if m and m.group(1).lower() in self._SITES:
            return Intent("OPEN_WEBSITE", query=self._SITES[m.group(1).lower()])

        # Web search — but "find my resume" / "search for pdf files" are file searches.
        m = self._s(r"^(?:search|google|look up|look for|find|browse)(?: (?:on|in) (?:google|the web|the internet|bing))?(?: (?:google|the web|the internet|online|bing))?(?: for| about)? (.+)$", t)
        if m:
            query = self._strip(m.group(1)) or ""
            verb = t.split()[0].lower()
            explicit_web = bool(self._WEB_CUES.search(t[: len(t) - len(query)])) or verb in {"google", "browse"}
            file_search = bool(self._FILE_CUES.search(query)) or query.lower().startswith("my ")
            if explicit_web or (verb in {"search", "look"} and not file_search):
                return Intent("SEARCH_WEB", query=re.sub(r"^(?:for|about) ", "", query, flags=_I))
        return None

    # ---- 9. media ----------------------------------------------------------------

    def _match_media(self, t: str) -> Intent | None:
        if self._s(r"\bnext (?:song|track)\b|\bskip (?:this |the )?(?:song|track)\b|^skip$", t):
            return Intent("MEDIA_NEXT")
        if self._s(r"\b(?:previous|last) (?:song|track)\b|\bgo back a (?:song|track)\b", t):
            return Intent("MEDIA_PREV")
        if self._s(r"^(?:play|resume)(?: the| my| some)?(?: music| song| track| media| playback| spotify)?$|\bresume (?:the )?(?:music|song|playback)\b", t):
            return Intent("MEDIA_PLAY")
        if self._s(r"^(?:pause|stop)(?: the| my)?(?: music| song| track| media| playback| spotify)?$|\b(?:pause|stop) (?:the )?(?:music|song|playback)\b", t):
            return Intent("MEDIA_PAUSE")
        m = self._s(r"^play (.+?)(?: on (?:youtube|spotify))?$", t)
        if m:
            return Intent("SEARCH_YOUTUBE", query=self._strip(m.group(1)))
        return None

    # ---- 10. browser --------------------------------------------------------------

    def _match_browser(self, t: str) -> Intent | None:
        m = self._s(rf"^{self._OPEN_VERBS}(?: up)?(?: the| my| a)? (google chrome|chrome|microsoft edge|edge|firefox|brave|opera|browser|web browser|internet)$", t)
        if m:
            name = m.group(1).lower()
            return Intent("OPEN_BROWSER", application=self._BROWSERS.get(name))
        return None

    # ---- 11. folders --------------------------------------------------------------

    def _match_folders(self, t: str) -> Intent | None:
        names = "|".join(self._FOLDERS)
        m = self._s(rf"^(?:open|show|show me|take me to|go to|launch)(?: up)?(?: the| my)? ({names})(?: folder| directory)?$", t)
        if m:
            return Intent("OPEN_FOLDER", application=m.group(1).lower())
        return None

    # ---- 12. files ----------------------------------------------------------------

    def _match_files(self, t: str) -> Intent | None:
        loc = r"(?:\s+(?:inside|in|under|within|on|into)\s+(?:my |the )?(?P<loc>.+?)(?:\s+folder| directory)?)?"

        if self._s(r"^(?:create|make|add|new)\b.{0,12}\b(?:folder|directory)\b", t):
            name = self._s(r"(?:called|named)\s+[\"']?(.+?)[\"']?(?=\s+(?:inside|in|under|within|on|into)\b|$)", t)
            location = self._s(r"\b(?:inside|in|under|within|on|into)\s+(?:my |the )?(.+?)(?:\s+(?:folder|directory))?$", t)
            if name is None:
                name = self._s(r"(?:folder|directory)\s+(?!called|named|inside|in|under|within|on|into)[\"']?(.+?)[\"']?(?=\s+(?:inside|in|under|within|on|into)\b|$)", t)
            if name is None:  # "make a Reports folder"
                name = self._s(r"^(?:create|make|add|new)\s+(?:a |an |new |a new )?(.+?)\s+(?:folder|directory)\b", t)
                if name and name.group(1).strip().lower() in {"new", "a", "an", "the"}:
                    name = None
            folder_name = self._strip(name.group(1)) if name else None
            if folder_name and folder_name.lower().startswith(("for ", "named ", "called ")):
                folder_name = folder_name.split(" ", 1)[1]
            return Intent("CREATE_FOLDER", query=folder_name,
                          destination=self._strip(location.group(1)) if location else None)

        if self._s(r"^(?:create|make|add|new)\b.{0,12}\b(?:text file|file|document|note)\b", t):
            name = self._s(r"(?:called|named)\s+[\"']?(.+?)[\"']?(?=\s+(?:inside|in|under|within|on|into)\b|$)", t)
            location = self._s(r"\b(?:inside|in|under|within|on|into)\s+(?:my |the )?(.+?)(?:\s+(?:folder|directory))?$", t)
            if name is None:
                name = self._s(r"(?:file|document|note)\s+(?!called|named|inside|in|under|within|on|into)[\"']?(.+?)[\"']?(?=\s+(?:inside|in|under|within|on|into)\b|$)", t)
            return Intent("CREATE_FILE", query=self._strip(name.group(1)) if name else None,
                          destination=self._strip(location.group(1)) if location else None)

        m = self._s(r"\b(?:files?|documents?|downloads)\b.{0,10}\b(?:modified|changed|edited|created|downloaded)\b.{0,6}\b(today|yesterday|this week|recently)\b|\brecent(?:ly)? (?:files?|documents?|downloads)\b", t)
        if m:
            return Intent("FIND_RECENT", query=(m.group(1) or "today").lower())

        m = self._s(r"^(?:find|search for|search|locate|where is|where's|look for)\s+(?:my |the |a )?(.+?)(?:\s+files?)?$", t)
        if m and not self._WEB_CUES.search(t):
            return Intent("FIND_FILE", query=self._strip(m.group(1)))

        m = self._s(r"^(?:delete|remove|trash|bin)\s+(?:the |this |that |my )?(?:file|folder|directory|item)\s+(?:at |called |named )?(.+)$", t)
        if m:
            return Intent("DELETE_FILE", query=self._strip(m.group(1)))
        m = self._s(r"^(?:delete|remove|trash|bin)\s+((?:this|that) (?:file|folder|directory|item)|it|this|that)$", t)
        if m:
            return Intent("DELETE_FILE", query="this file")
        m = self._s(r"^(?:delete|remove|trash|bin)\s+(?:the |my )?(\S*[\\/.]\S*)$", t)
        if m:
            return Intent("DELETE_FILE", query=self._strip(m.group(1)))

        m = self._s(r"^rename\s+(.+?)\s+(?:to|as)\s+(.+)$", t)
        if m:
            return Intent("RENAME_FILE", query=self._strip(m.group(1)), destination=self._strip(m.group(2)))
        m = self._s(r"^rename\s+((?:this|that) (?:file|folder)|it|this|that)$", t)
        if m:
            return Intent("RENAME_FILE", query="this file")
        m = self._s(r"^move\s+(.+?)\s+(?:to|into)\s+(.+)$", t)
        if m and self._FILE_LIKE.search(m.group(1).strip()):
            return Intent("MOVE_FILE", query=self._strip(m.group(1)), destination=self._strip(m.group(2)))
        return None

    # ---- 13. developer ------------------------------------------------------------

    def _match_developer(self, t: str) -> Intent | None:
        # Projects: "open my BTP project", "work on aura", "open a terminal in my BTP project"
        m = self._s(r"^(?:open|launch|start)(?: up)?(?: a| the)? terminal (?:in|at|for|inside) (?:my |the )?(.+?)(?: project)?$", t)
        if m:
            return Intent("OPEN_PROJECT", query=self._strip(m.group(1)), value="terminal")
        m = self._s(rf"^(?:{self._OPEN_VERBS}|work on|switch to|go to)(?: up)?(?: my| the)? (.+?) project$", t)
        if m and self._strip(m.group(1)) and m.group(1).strip().lower() not in {"my", "the", "a", "current", "this"}:
            return Intent("OPEN_PROJECT", query=self._strip(m.group(1)))
        m = self._s(rf"^(?:{self._OPEN_VERBS}|work on) project (.+)$|^work on (?:my |the )?(.+)$", t)
        if m:
            return Intent("OPEN_PROJECT", query=self._strip(m.group(1) or m.group(2)))

        # Git workflow (writes are confirmed by the policy)
        if self._s(r"\b(?:check )?git status\b|\bgit state\b", t):
            return Intent("GIT_STATUS")
        if self._s(r"^(?:what|which) branch am i on$|^(?:what(?:'s| is) the )?current branch$|^git branch --show-current$", t):
            return Intent("GIT_COMMAND", query="branch --show-current")
        m = self._s(r"^(?:create|make|start|new)(?: a)?(?: new)?(?: git)? branch(?: called| named)? (.+)$|^git (?:checkout|switch) -[bc] (\S+)$", t)
        if m:
            return Intent("GIT_BRANCH", query=self._strip(m.group(1) or m.group(2)))
        m = self._s(r"^(?:switch|change|go|move) to (?:the )?(.+?) branch$|^checkout (?:the )?(?:branch )?(.+?)(?: branch)?$|^git (?:checkout|switch) (\S+)$", t)
        if m:
            return Intent("GIT_CHECKOUT", query=self._strip(m.group(1) or m.group(2) or m.group(3)))
        m = self._s(r"^commit(?: everything| all| my changes| the changes| changes| this)?(?: with(?: the)? message| with message| saying| with|:)?(?: [\"'](.+?)[\"']| (.+))?$|^git commit -m [\"']?(.+?)[\"']?$", t)
        if m:
            return Intent("GIT_COMMIT", query=self._strip(m.group(1) or m.group(2) or m.group(3)))
        if self._s(r"^push(?: my| the)?(?: changes| code| commits| it)?(?: to (?:github|origin|remote|the remote))?$|^git push(?: -u)?(?: origin \S+)?$", t):
            return Intent("GIT_PUSH")
        if self._s(r"^pull(?: the)?(?: latest)?(?: changes)?(?: from (?:github|origin|remote|the remote))?$|^git pull$", t):
            return Intent("GIT_PULL")
        m = self._s(r"\bgit\s+(\S.*)$", t)
        if m:
            return Intent("GIT_COMMAND", query=self._strip(m.group(1)))
        if self._s(r"\b(?:run|execute)(?: the| my| all)? (?:tests?|unit tests|test suite|pytest|unittest)\b", t):
            return Intent("RUN_TESTS")
        if self._s(r"\b(?:start|run|launch)(?: the| my)? (?:dev |development |local )?server\b|\bnpm (?:run )?(?:dev|start)\b", t):
            return Intent("START_DEV_SERVER")
        return None

    # ---- 14. close ----------------------------------------------------------------

    def _match_close(self, t: str) -> Intent | None:
        m = self._s(r"^(?:close|quit|exit|kill|shut)\s+(?:the |my )?(.+)$", t)
        if m:
            # WindowManager has its own friendly-name map; pass the words through.
            return Intent("CLOSE_APPLICATION", application=m.group(1).strip().lower())
        return None

    # ---- 15. recall ---------------------------------------------------------------

    def _match_recall(self, t: str) -> Intent | None:
        m = self._s(r"^(?:what(?:'s| is| was)|tell me|recall|do you (?:know|remember)|what do you know about|whats) my (.+)$|^recall (.+)$", t)
        if m:
            key = self._strip(m.group(1) or m.group(2)) or ""
            if key and not self._NOT_A_MEMORY_KEY.search(key):
                return Intent("RECALL", key=key)
        return None

    # ---- 16. window switching -----------------------------------------------------

    def _match_window(self, t: str) -> Intent | None:
        m = self._s(r"^(?:switch to|switch over to|focus on|focus|go to|jump to)\s+(?:the |my )?(.+)$", t)
        if m:
            return Intent("SWITCH_WINDOW", application=self._strip(m.group(1)))
        return None

    # ---- 17. "open my <remembered thing>" -----------------------------------------

    def _match_memory_path(self, t: str) -> Intent | None:
        m = self._s(rf"^{self._OPEN_VERBS}(?: up)? my (.+)$", t)
        if m:
            query = self._strip(m.group(1)) or ""
            # "open my code editor" names an application, not a remembered path.
            app_key = self._APPLICATIONS.get(query.lower())
            if app_key:
                return Intent("OPEN_APPLICATION", application=app_key)
            return Intent("OPEN_MEMORY_PATH", query=query)
        return None

    # ---- 18. known applications ---------------------------------------------------

    def _match_applications(self, t: str) -> Intent | None:
        lowered = t.lower()
        # Longest phrase first so "visual studio code" beats "visual studio" and "code".
        for phrase in sorted(self._APPLICATIONS, key=len, reverse=True):
            app_key = self._APPLICATIONS[phrase]
            phrase_re = rf"(?<![\w+]){re.escape(phrase)}(?![\w+])"
            if re.fullmatch(rf"(?:the )?{phrase_re}", lowered):
                return Intent("OPEN_APPLICATION", application=app_key)
            if re.search(rf"^{self._OPEN_VERBS}(?: up)?(?: the| my| a)?\s+{phrase_re}\s*$", lowered):
                return Intent("OPEN_APPLICATION", application=app_key)
            if re.search(rf"^{self._OPEN_VERBS}\b.*\b{phrase_re}", lowered):
                return Intent("OPEN_APPLICATION", application=app_key)
        return None

    # ---- 19. generic open (goes through safe discovery) ---------------------------

    def _match_generic_open(self, t: str) -> Intent | None:
        m = self._s(rf"^{self._OPEN_VERBS}(?: up)?(?: the| a| an)?\s+(.+)$", t)
        if m:
            return Intent("OPEN_APPLICATION", application=self._strip(m.group(1)))
        return None
