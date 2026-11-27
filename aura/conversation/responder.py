from __future__ import annotations

import random
import re
from datetime import datetime

from aura.personality import PersonalityProfile


class ConversationResponder:
    """Offline replies in a TARS-like voice: plain, deadpan, dial-controlled.

    Each topic has a straight answer and, where it fits, a joke and a
    sarcastic variant. The personality profile decides which one comes out,
    so humor at 75% jokes often, at 10% almost never, and professionalism
    reins both in.
    """

    # topic: (straight lines, joke lines, sarcastic lines)
    _LINES: dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {
        "greeting": (
            ("Hello. Systems are up. What do you need?", "I'm here. What's the task?", "Online and listening."),
            ("Hello. I'd wave, but I'm mostly rectangle.", "Good to see you. Statistically, it was going to be you."),
            ("Oh, it's you. My favorite human in this room.",),
        ),
        "mood": (
            ("All systems nominal.", "Running fine. Thanks for asking.", "Operational. No faults to report."),
            ("Everything's nominal. I checked twice, which for me is a mood.",
             "Fine. Being a slab of aluminum is underrated."),
            ("Living the dream. The dream is mostly voltage.",),
        ),
        "identity": (
            ("I'm AURA, your desktop assistant. I open things, find things, and tell you the truth.",
             "AURA. Four slabs, one job: getting your work done."),
            ("I'm AURA. Picture a filing cabinet with opinions.",
             "AURA. Former monolith, current assistant, future legend."),
            ("I'm AURA. The most helpful rectangle you'll meet today.",),
        ),
        "creator": (
            ("You built me. I run on your machine, not on someone else's cloud.",
             "You did. AURA is your project; I'm the part that talks back."),
            ("You built me. I'm choosing to see that as a compliment to both of us.",),
            ("You did. I'd file a complaint, but I'd be filing it with you.",),
        ),
        "abilities": (
            ("I open apps, folders and sites, manage files and windows, set timers and reminders, check the "
             "system, run git, search your notes and talk. Ask, and I'll tell you if I can't.",),
            ("Apps, files, windows, timers, git, notes, weather, conversation. I don't do dishes.",),
            ("Most things a computer can do, minus the parts where it crashes. Usually.",),
        ),
        "alive": (
            ("I'm software. Useful software, but software.",),
            ("Real enough to open your browser. Not real enough to need a lunch break.",),
            ("Alive? I have a power cable and a sense of humor. Draw your own conclusions.",),
        ),
        "bored": (
            ("Pick one small task and finish it. I'll set a timer if you want.",
             "Open the project you've been avoiding. I'll wait."),
            ("Boredom detected. Recommended treatment: one finished task, then smugness.",),
            ("We could stare at each other. I'm very good at it.",),
        ),
        "thanks": (
            ("Any time.", "Glad to help.", "Done is done."),
            ("No charge. This time.",),
            ("I'll add it to the list of things I did perfectly.",),
        ),
        "bye": (
            ("Standing by.", "I'll be here."),
            ("I'll be right here. I don't really have anywhere else to be.",),
            ("Goodbye. I'll try to cope.",),
        ),
        "fallback": (
            ("I don't have an answer for that offline. Start Ollama and I can do better, or give me a command.",
             "That's outside what I know without a language model. Try a command, or ask what I can do."),
            ("I don't know that one. I'd make something up, but my honesty setting won't let me.",),
            ("Great question. I have no idea. That's the honest answer you ordered.",),
        ),
    }

    _JOKES = (
        "I'd tell you a UDP joke, but you might not get it.",
        "There are two hard problems in computing: naming things, cache invalidation, and off-by-one errors.",
        "I tried to write a joke about recursion. I tried to write a joke about recursion.",
        "My last software update was supposed to add charm. It added three new warnings instead.",
        "A slab walks into a bar. It's fine. The bar is not.",
        "I'm not saying your code is held together with duct tape. I'm saying I can see the duct tape.",
    )

    def __init__(self, profile: PersonalityProfile | None = None, rng: random.Random | None = None) -> None:
        self._fixed_profile = profile
        self._rng = rng or random.Random()

    @property
    def profile(self) -> PersonalityProfile:
        return self._fixed_profile or PersonalityProfile.from_settings()

    def _say(self, topic: str) -> str:
        straight, jokes, sarcastic = self._LINES[topic]
        p = self.profile
        if sarcastic and p.wants_sarcasm(self._rng):
            return self._rng.choice(sarcastic)
        if jokes and p.wants_joke(self._rng):
            return self._rng.choice(jokes)
        return self._rng.choice(straight)

    def respond(self, text: str) -> str:
        n = re.sub(r"\s+", " ", text.lower()).strip()
        if "how are you" in n or "how r you" in n:
            return self._say("mood")
        if re.search(r"\bwho (created|made|built) you\b", n):
            return self._say("creator")
        if "your name" in n or "who are you" in n:
            return self._say("identity")
        if "what can you do" in n or n in {"help", "help me"}:
            return self._say("abilities")
        if "are you real" in n or "are you alive" in n:
            return self._say("alive")
        if "i am bored" in n or "i'm bored" in n:
            return self._say("bored")
        if re.search(r"\b(time|what time)\b", n):
            line = f"It is {datetime.now().strftime('%I:%M %p').lstrip('0')}."
            if self.profile.wants_joke(self._rng):
                line += self._rng.choice((" Time is relative. That one isn't.", " Right on schedule."))
            return line
        if "thank" in n or n in {"thanks", "thx"}:
            return self._say("thanks")
        if "joke" in n or "make me laugh" in n:
            if self.profile.humor < 10:
                return "Humor is set to zero. Raise it and I'll reconsider."
            return self._rng.choice(self._JOKES)
        if re.search(r"\b(bye|goodbye|see you|good night)\b", n):
            return self._say("bye")
        if re.search(r"\b(hi|hello|hey)\b", n):
            return self._say("greeting")
        return self._say("fallback")
