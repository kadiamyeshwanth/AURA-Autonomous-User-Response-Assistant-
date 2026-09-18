from __future__ import annotations

import re

from aura.core.models import Intent


class IntentParser:
    """Natural-language to structured-intent mapper.

    Rules are checked top-to-bottom; the first match wins.
    Every rule is a deterministic regex so results are fast and predictable.
    Replace this class with an NLU provider (Rasa, LLM function-calling, etc.)
    without touching anything else.
    """

    # ------------------------------------------------------------------ #
    # Application name → executable / shortcut key                        #
    # ------------------------------------------------------------------ #
    _APPLICATIONS: dict[str, str] = {
        # System tools
        "calculator": "calculator",
        "calc": "calculator",
        "notepad": "notepad",
        "notepad++": "notepad++",
        "file explorer": "file_explorer",
        "explorer": "file_explorer",
        "command prompt": "command_prompt",
        "cmd": "command_prompt",
        "powershell": "powershell",
        "terminal": "windows_terminal",
        "windows terminal": "windows_terminal",
        "task manager": "task_manager",
        # Browsers
        "chrome": "chrome",
        "google chrome": "chrome",
        "edge": "edge",
        "microsoft edge": "edge",
        "firefox": "firefox",
        "brave": "brave",
        "opera": "opera",
        # Dev tools
        "vs code": "vscode",
        "vscode": "vscode",
        "visual studio code": "vscode",
        "code": "vscode",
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
        "teams": "teams",
        "microsoft teams": "teams",
        "telegram": "telegram",
        "whatsapp": "whatsapp",
        "zoom": "zoom",
        # Media / Entertainment
        "spotify": "spotify",
        "vlc": "vlc",
        "media player": "windows_media_player",
        "netflix": "netflix",
        # Productivity
        "word": "word",
        "microsoft word": "word",
        "excel": "excel",
        "microsoft excel": "excel",
        "powerpoint": "powerpoint",
        "onenote": "onenote",
        "outlook": "outlook",
        "notion": "notion",
        "obsidian": "obsidian",
        # System
        "settings": "windows_settings",
        "control panel": "control_panel",
        "paint": "paint",
        "snipping tool": "snipping_tool",
        "clock": "clock",
        "calendar": "calendar_app",
        "store": "windows_store",
    }

    # Compound connectors that indicate a multi-command sentence
    _COMPOUND_RE = re.compile(r"\b(and|then|also|after that|,)\b", re.I)

    def parse(self, text: str) -> Intent:
        """Parse a single utterance into the most specific Intent."""
        n = self._normalise(text)
        return self._classify(n)

    def parse_multiple(self, text: str) -> list[Intent]:
        """Split compound commands and return one Intent per sub-command.

        Example: "open chrome and vs code" → [OPEN_BROWSER, OPEN_APPLICATION]
        Falls back to [self.parse(text)] when no compound structure is found.
        """
        n = self._normalise(text)
        # Only split on connectors that are NOT inside quotes
        parts = self._split_compound(n)
        if len(parts) <= 1:
            return [self._classify(n)]
        intents: list[Intent] = []
        for part in parts:
            part = part.strip()
            if part:
                intents.append(self._classify(part))
        # Drop UNKNOWN intents that follow real ones (likely connector noise)
        real = [i for i in intents if i.name != "UNKNOWN"]
        return real if real else [self._classify(n)]

    # ------------------------------------------------------------------ #
    # Private helpers                                                       #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _normalise(text: str) -> str:
        n = re.sub(r"\s+", " ", text.lower()).strip(" .?!")
        # Strip common preambles
        n = re.sub(r"^(?:aura[,. ]+)?(?:can you |could you |please |would you |hey |ok |okay )?", "", n)
        n = re.sub(r"^(?:and |then |also )", "", n)
        return n

    @staticmethod
    def _split_compound(text: str) -> list[str]:
        """Split on 'and', 'then', 'also', ',' but only at top level."""
        return re.split(r"\s*(?:,\s*|\band\b|\bthen\b|\balso\b|\bafter that\b)\s*", text)

    def _classify(self, n: str) -> Intent:  # noqa: C901  (long but readable)
        # ---- Memory ----
        if re.search(r"\b(?:show|list) (?:my |available )?(?:workflows|skills|automations)\b", n):
            return Intent("LIST_WORKFLOWS")
        if re.search(r"\b(?:show|open|read|list) (?:my )?(?:command |action )?history\b", n):
            return Intent("SHOW_HISTORY")
        m = re.search(r"(?:remember|note|store|save) (?:that )?(?:my )?(.+)", n)
        if m:
            # Extract key=value if present: "remember that my name is Kadia"
            kv = re.match(r"(.+?)\s+(?:is|=|:)\s+(.+)", m.group(1))
            if kv:
                return Intent("REMEMBER", query=m.group(1), key=kv.group(1).strip(), value=kv.group(2).strip())
            return Intent("REMEMBER", query=m.group(1))

        if re.search(r"\bforget\b", n):
            if re.search(r"(?:everything|all|all memories)", n):
                return Intent("FORGET_ALL")
            m2 = re.search(r"forget (?:about )?(?:my )?(.+)", n)
            return Intent("FORGET", key=m2.group(1).strip() if m2 else None)

        if re.search(r"what do you (?:know|remember) about|show (?:me )?(?:my )?memories|list (?:my )?memories", n):
            return Intent("RECALL_ALL")

        m = re.search(r"(?:recall|what is|tell me|do you know) (?:my )?(?:what )?(?:is )?(?:my )?(.+)", n)
        if m and not re.search(r"\b(time|date|battery|storage|name|version|clipboard|ip|internet|wifi|wi-fi|cpu|ram|memory|resources)\b", m.group(1)):
            return Intent("RECALL", key=m.group(1).strip())

        # ---- System risk ----
        if re.search(r"\b(format|wipe|erase)\b.{0,30}\b(disk|drive|computer|pc)\b", n):
            return Intent("UNSUPPORTED_DANGEROUS")
        if re.search(r"\b(shut ?down|power off|turn off(?: the)? (?:laptop|pc|computer))\b", n):
            return Intent("SHUTDOWN")
        if re.search(r"\b(restart|reboot)\b", n):
            return Intent("RESTART")
        if re.search(r"\block(?: the)? (?:laptop|pc|computer|screen|my computer)?\b", n):
            return Intent("LOCK_PC")
        if re.search(r"\bsign out\b|\blog ?out\b", n):
            return Intent("SIGN_OUT")
        if re.search(r"\bopen(?: windows)? settings\b|\bsettings\b", n):
            return Intent("OPEN_SETTINGS")

        # ---- Battery / Storage / Time ----
        if re.search(r"\b(?:what(?:'s| is) in|read|show) (?:my |the )?clipboard\b", n):
            return Intent("READ_CLIPBOARD")
        if re.search(r"\b(?:am i|are we) (?:online|connected)|\b(?:internet|wifi|wi-fi) (?:status|connection)\b", n):
            return Intent("CHECK_NETWORK")
        if re.search(r"\b(?:what(?:'s| is) )?(?:my )?(?:ip|ip address)\b", n):
            return Intent("CHECK_IP")
        if re.search(r"\b(?:what(?:'s| is) using|top|highest) (?:the )?(?:most )?(?:cpu|ram|memory|resources)\b", n):
            return Intent("TOP_PROCESSES")
        switch_m = re.search(r"\b(?:switch to|go to|focus)\s+(.+)$", n)
        if switch_m and not re.search(r"\b(downloads|documents|desktop|pictures|music|videos)\b", switch_m.group(1)):
            return Intent("SWITCH_WINDOW", application=switch_m.group(1).strip())
        if re.search(r"\b(battery|charge|charging)\b", n):
            return Intent("CHECK_BATTERY")
        if re.search(r"\b(storage|disk space|free space|hard drive)\b", n):
            return Intent("CHECK_STORAGE")
        if re.search(r"\bwhat(?:'s| is)(?: the)? (?:time|date|day)\b|what time is it\b|current (?:time|date)\b", n):
            return Intent("CHECK_TIME")

        # ---- Screenshot ----
        if re.search(r"\b(take|capture|grab|snap)\b.{0,15}\b(screenshot|screen shot|screen)\b", n):
            return Intent("TAKE_SCREENSHOT")

        # ---- Volume / Media ----
        if re.search(r"\bmute\b", n):
            return Intent("MUTE")
        if re.search(r"\bunmute\b", n):
            return Intent("UNMUTE")
        vol_set = re.search(r"(?:set|change) (?:the )?volume (?:to )?(\d+)", n)
        if vol_set:
            return Intent("SET_VOLUME", query=vol_set.group(1))
        if re.search(r"\b(volume up|increase volume|louder|turn (?:it |the volume )?up)\b", n):
            return Intent("VOLUME_UP")
        if re.search(r"\b(volume down|decrease volume|quieter|lower (?:the )?volume|turn (?:it |the volume )?down)\b", n):
            return Intent("VOLUME_DOWN")
        if re.search(r"\b(play|resume)\b.{0,20}\b(music|song|track|spotify)\b|\bplay\b", n):
            return Intent("MEDIA_PLAY")
        if re.search(r"\b(pause|stop)\b.{0,20}\b(music|song|track|spotify)\b|\bpause\b", n):
            return Intent("MEDIA_PAUSE")
        if re.search(r"\bnext (?:song|track|music)\b|\bskip\b", n):
            return Intent("MEDIA_NEXT")
        if re.search(r"\bprevious (?:song|track|music)\b|\bback\b.{0,10}\bsong\b", n):
            return Intent("MEDIA_PREV")

        # ---- Close application ----
        close_m = re.search(r"\b(?:close|quit|exit|kill)\b\s+(?:my )?(.+)", n)
        if close_m:
            return Intent("CLOSE_APPLICATION", application=close_m.group(1).strip())

        # ---- Timer / Reminder ----
        timer_m = re.search(
            r"(?:set (?:a )?timer|timer|remind me|alarm)(?: for)?\s+"
            r"(?:in\s+)?(\d+)\s*(second|minute|min|hour|hr)s?",
            n,
        )
        if timer_m:
            return Intent("SET_TIMER", query=f"{timer_m.group(1)} {timer_m.group(2)}")
        reminder_m = re.search(r"remind me (?:to |that )?(.+?) (?:at|in) (.+)", n)
        if reminder_m:
            return Intent("SET_REMINDER", query=reminder_m.group(1), value=reminder_m.group(2))

        # ---- File operations ----
        if re.search(r"\b(create|make|new)\b.{0,10}\b(folder|directory)\b", n):
            folder_m = re.search(r"(?:folder|directory)(?: called| named)?\s+[\"']?([^\"'\n]+)[\"']?", n)
            name = folder_m.group(1).strip() if folder_m else None
            return Intent("CREATE_FOLDER", query=name)
        if re.search(r"\b(create|make|new)\b.{0,10}\b(file|text file|document)\b", n):
            file_m = re.search(r"(?:file|document)(?: called| named)?\s+[\"']?([^\"'\n]+)[\"']?", n)
            return Intent("CREATE_FILE", query=file_m.group(1).strip() if file_m else None)
        find_m = re.search(r"\b(?:find|search for|locate|where is)\b\s+(?:my |the )?(.+?)(?:\s+file)?\s*$", n)
        if find_m and not re.search(r"\b(google|youtube|web|online)\b", n):
            return Intent("FIND_FILE", query=find_m.group(1).strip())
        delete_m = re.search(r"\b(?:delete|remove)\s+(?:the )?(?:file|folder)\s+(?:at )?(.+)$", n)
        if delete_m:
            return Intent("DELETE_FILE", query=delete_m.group(1).strip())
        rename_m = re.search(r"\brename\s+(.+?)\s+to\s+(.+)$", n)
        if rename_m:
            return Intent("RENAME_FILE", query=rename_m.group(1).strip(), destination=rename_m.group(2).strip())
        move_m = re.search(r"\bmove\s+(.+?)\s+to\s+(.+)$", n)
        if move_m:
            return Intent("MOVE_FILE", query=move_m.group(1).strip(), destination=move_m.group(2).strip())

        # ---- Developer tools ----
        if re.search(r"\bgit status\b", n):
            return Intent("GIT_STATUS")
        if re.search(r"\bgit (?:pull|push|commit|log|branch)\b", n):
            git_m = re.search(r"git (.+)", n)
            return Intent("GIT_COMMAND", query=git_m.group(1).strip() if git_m else None)
        if re.search(r"\brun (?:the )?(?:tests?|unittest|pytest)\b", n):
            return Intent("RUN_TESTS")
        if re.search(r"\bstart (?:the )?(?:dev )?server\b|\bnpm (?:run )?(?:dev|start)\b", n):
            return Intent("START_DEV_SERVER")

        # ---- Productivity ----
        focus_m = re.search(r"(?:start|begin) (?:a )?(?:pomodoro|focus|work) (?:session|timer|mode)?(?:\s+for\s+(\d+))?", n)
        if focus_m:
            return Intent("START_FOCUS", query=focus_m.group(1) or "25")
        add_task_m = re.search(r"(?:add|put)\s+(.+?)\s+(?:to|on)\s+(?:my )?(?:todo|to-do|task) list$", n)
        if add_task_m:
            return Intent("ADD_TASK", query=add_task_m.group(1).strip())
        if re.search(r"\b(?:show|list|read)\s+(?:my )?(?:todo|to-do|task)s?\b", n):
            return Intent("LIST_TASKS")
        if re.search(r"\b(?:clear|delete)\s+(?:my )?(?:todo|to-do|task)s?\b", n):
            return Intent("CLEAR_TASKS")

        # ---- YouTube ----
        if "youtube" in n:
            yt_search = re.search(r"(?:search(?: youtube)? (?:for|about)?|find) (.+)", n)
            if yt_search:
                query = yt_search.group(1).replace("youtube", "").strip(" .?!")
                query = re.sub(r"^open (?:and )?search(?: (?:for|about))? ?", "", query)
                if query and query not in {"open", "and search"}:
                    return Intent("SEARCH_YOUTUBE", query=query)
            if re.search(r"\b(open|launch|start|find|bring up)\b.*youtube", n):
                return Intent("OPEN_YOUTUBE")

        # ---- Website ----
        site = re.search(r"\b(?:open|go to|visit)\s+([a-z0-9-]+\.(?:com|org|net|io|in|ai|dev|co))(?:\b|/)", n)
        if site:
            return Intent("OPEN_WEBSITE", query=site.group(1))

        # ---- Web search ----
        search = re.search(
            r"(?:search(?: google| the web)? (?:for|about)|look up|find (?:on google|online|on the web)|google) (.+)",
            n,
        )
        if search:
            query = re.sub(r"^(?:for|about) ", "", search.group(1)).strip(" .?!")
            return Intent("SEARCH_WEB", query=query)

        # ---- Browser open ----
        if re.search(r"\b(open|launch|start|bring up)\b.*\b(chrome|browser|google|edge|firefox|brave)\b", n):
            browser_m = re.search(r"\b(chrome|edge|firefox|brave)\b", n)
            return Intent("OPEN_BROWSER", application=browser_m.group(1) if browser_m else "chrome")

        # ---- Folders ----
        folder_open = re.search(
            r"\b(open|show|take me to|go to)\b.{0,20}\b(downloads|documents|desktop|pictures|music|videos|onedrive|appdata)\b",
            n,
        )
        if folder_open:
            folder = next(
                name
                for name in ("downloads", "documents", "desktop", "pictures", "music", "videos", "onedrive", "appdata")
                if name in n
            )
            return Intent("OPEN_FOLDER", application=folder)

        # ---- Open my [memory-stored path] ----
        my_path_m = re.search(r"\bopen my (.+?)(?:\s+folder)?\s*$", n)
        if my_path_m:
            return Intent("OPEN_MEMORY_PATH", query=my_path_m.group(1).strip())

        # ---- Known applications ----
        for phrase, app_key in self._APPLICATIONS.items():
            if re.search(rf"\b{re.escape(phrase)}\b", n):
                if re.search(r"\b(open|launch|start|run|bring up)\b", n) or phrase in n:
                    return Intent("OPEN_APPLICATION", application=app_key)

        # ---- Generic open ----
        generic_app = re.search(r"\b(?:open|launch|start|run|bring up)\s+(?:my )?(.+)", n)
        if generic_app:
            return Intent("OPEN_APPLICATION", application=generic_app.group(1).strip(" .?!"))

        return Intent("UNKNOWN")
