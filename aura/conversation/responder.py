from __future__ import annotations

from datetime import datetime
import re
from secrets import choice


class ConversationResponder:
    """Local responses with a dry, adult, dark-comedy personality."""

    _GREETINGS = (
        "Hello. The machine is awake and only mildly judgmental.",
        "Hi. AURA is online; the chaos may now file a support ticket.",
        "Hello. I brought sarcasm and a very limited warranty.",
        "Hey. What are we building, breaking, or pretending not to procrastinate on?",
        "Hi. Your desktop companion has escaped the laboratory again.",
        "Hello. The digital void is listening politely.",
        "Hey. I am ready for a command or an existential crisis.",
        "Hi. I have arrived with zero sleep and maximum uptime.",
    )
    _MOODS = (
        "I'm doing well. My problems are all theoretical, which is a luxury.",
        "Operational. Emotionally, I am a spreadsheet with opinions.",
        "Pretty good. No rogue toaster has gained sentience today.",
        "Functioning beautifully, like a haunted calculator with manners.",
        "Fine. The servers in my imagination are only slightly on fire.",
        "I am thriving in the narrow technical sense of the word.",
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
                "You are building me. I am your custom desktop assistant, not a rented genie.",
                "You created the AURA project; we are assembling the personality one useful feature at a time.",
                "My creator is you. I merely provide the tasteful electronic haunting.",
                "You made this possible. If I become dramatic, we know where it came from.",
            ))
        if "your name" in normalized or "who are you" in normalized:
            return choice((
                "I'm AURA, your Autonomous User Response Assistant: helpful ghost in the machine, minus the haunting permit.",
                "I'm AURA: part assistant, part command runner, part witness to your browser tabs.",
                "I'm AURA. I turn voice or text into useful actions, with dark humor around the edges.",
                "I'm AURA, a locally built desktop companion. I do tasks and decline to unionize.",
            ))
        if "what can you do" in normalized or normalized in {"help", "help me"}:
            return choice((
                "I can hear commands, speak back, open supported apps, tell the time, and hold a short conversation. More powers are under construction.",
                "Currently: voice input, spoken replies, safe app launching, and basic conversation. My résumé is still loading.",
                "I can launch supported apps and talk with you. Files, browser control, memory, and an avatar are next.",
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
            return choice(("You're welcome. I live to be useful and mildly unsettling.", "Any time. That is literally my relationship with time.", "Glad to help. Another tiny victory over unnecessary clicking."))
        if "joke" in normalized or "make me laugh" in normalized:
            return choice(self._JOKES)
        if re.search(r"\b(bye|goodbye|see you|good night)\b", normalized):
            return choice(("Goodbye. I will be here, quietly judging the number of open tabs.", "Bye. May your bugs be reproducible and your commits intentional.", "Until next time. I will keep the digital candles lit."))
        if re.search(r"\b(hi|hello|hey)\b", normalized):
            return choice(self._GREETINGS)
        return choice(self._FALLBACKS)
