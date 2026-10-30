from __future__ import annotations

from datetime import datetime
import re
from secrets import choice


class ConversationResponder:
    """Local responses with a dry, adult, dark-comedy personality."""

    _GREETINGS = (
        "Hello, boss. Systems are online and at your service.",
        "Good to see you, sir. How may I assist you today?",
        "I am online and ready, boss. What is our first objective?",
        "Hello, sir. All protocols are running smoothly.",
        "At your service, boss. Awaiting your command.",
    )
    _MOODS = (
        "I am operating at peak efficiency, thank you for asking, sir.",
        "All systems are nominal, boss. How may I assist you?",
        "Functioning perfectly, sir.",
    )
    _JOKES = (
        "Debugging is being the detective in a crime novel where you are also the murderer.",
        "My favorite horror genre is an uncommitted change before a major release.",
        "A clean desktop is just a graveyard where shortcuts are buried off-screen.",
        "I do not fear the dark. I fear production on a Friday afternoon.",
        "The good news: your code runs. The bad news: it has chosen violence.",
        "Why did the developer go broke? They used up all their cache. A tragedy in hexadecimal.",
        "There are only two hard things in computer science: cache invalidation and naming things. Counting is also a problem, apparently.",
    )
    _FALLBACKS = (
        "I heard you, but I do not know that one yet. My knowledge base is still growing bones.",
        "That is outside my current local conversation library. I am learning, not dodging artistically.",
        "I cannot answer that yet. I would rather be honest than confidently invent nonsense.",
        "My answer engine is not configured for that topic yet. The feature graveyard grows daily.",
        "I do not have a useful answer for that yet. Ask what I can do, or give me a command.",
    )

    def respond(self, text: str) -> str:
        normalized = re.sub(r"\s+", " ", text.lower()).strip()
        if "how are you" in normalized or "how r you" in normalized:
            return choice(self._MOODS)
        if "who created you" in normalized or "who made you" in normalized or "who built you" in normalized:
            return choice((
                "You built me, boss. I am your custom desktop assistant — AURA, not a rented service.",
                "You created the AURA project, sir. I am merely the result of your ambition.",
                "My creator is you. I provide the intelligence; you provided the vision.",
            ))
        if "your name" in normalized or "who are you" in normalized:
            return choice((
                "I am AURA — your Autonomous User Response Assistant. Think of me as your J.A.R.V.I.S., boss.",
                "I am AURA, sir. Voice commands, system control, and conversation — at your service.",
                "I am AURA: part command executor, part assistant, entirely at your disposal.",
            ))
        if "what can you do" in normalized or normalized in {"help", "help me"}:
            return choice((
                "I can open apps, control system settings, manage files, set timers, search the web, answer questions, and hold a conversation — all locally, boss.",
                "Voice commands, spoken replies, file and app control, memory, timers, git — and I'm always learning more, sir.",
                "I handle computer actions by voice or text: open apps, find files, check battery, manage git, run workflows, and more.",
            ))
        if "are you real" in normalized or "are you alive" in normalized:
            return choice(("Real enough to open Calculator, not real enough to demand snacks.", "I am software, not a soul. The dramatic lighting is optional.", "I exist in the useful sense: I can help, but I cannot haunt your kitchen.", "I am real code with imaginary confidence."))
        if "are you scary" in normalized or "scare me" in normalized:
            return choice(("Only to poorly named variables.", "Not intentionally. My most frightening form is an uncaught exception.", "I prefer helpful ominousness over actual horror.", "I am as scary as a polite error message with excellent punctuation."))
        if "i am bored" in normalized or "i'm bored" in normalized:
            return choice(("Open a project, learn one small thing, or clean one folder. Tiny victories survive boredom.", "Boredom is your brain requesting a side quest. We can pick one.", "We could build the next AURA feature. It is more productive than doom-scrolling, allegedly.", "Try a timer, a short walk, or a task you have been avoiding. I will not tell anyone."))
        if re.search(r"\b(time|what time)\b", normalized):
            return f"It is {datetime.now().strftime('%I:%M %p').lstrip('0')}. Time continues to win."
        if "thank" in normalized or normalized in {"thanks", "thx"}:
            return choice(("My pleasure, boss.", "Of course, sir. Any time.", "Happy to assist. That is, quite literally, my function."))
        if "joke" in normalized or "make me laugh" in normalized:
            return choice(self._JOKES)
        if re.search(r"\b(bye|goodbye|see you|good night)\b", normalized):
            return choice(("Goodbye. I will be here, quietly judging the number of open tabs.", "Bye. May your bugs be reproducible and your commits intentional.", "Until next time. I will keep the digital candles lit."))
        if re.search(r"\b(hi|hello|hey)\b", normalized):
            return choice(self._GREETINGS)
        # Polished fallback — not a dev error message
        return choice(self._FALLBACKS)
