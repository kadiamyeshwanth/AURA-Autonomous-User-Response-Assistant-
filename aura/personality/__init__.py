"""TARS-style personality: adjustable humor, sarcasm, honesty, professionalism, length.

The settings live in config.json and are changed from the control panel or
by voice ("set humor to 60 percent", "honesty 95", "what's your humor
setting?"). One profile feeds both the language-model system prompt and
the local offline lines, so the dial means the same thing everywhere.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass

from aura.config.settings import get_settings

TRAITS = ("humor", "sarcasm", "honesty", "professionalism")
LENGTHS = ("brief", "balanced", "detailed")
DEFAULTS = {"humor": 75, "sarcasm": 40, "honesty": 90, "professionalism": 60, "response_length": "brief"}


@dataclass(frozen=True)
class PersonalityProfile:
    humor: int = 75
    sarcasm: int = 40
    honesty: int = 90
    professionalism: int = 60
    response_length: str = "brief"

    @classmethod
    def from_settings(cls, settings=None) -> PersonalityProfile:
        s = settings or get_settings()

        def pct(name: str) -> int:
            try:
                return max(0, min(100, int(round(float(s.get(name, DEFAULTS[name]))))))
            except (TypeError, ValueError):
                return int(DEFAULTS[name])

        length = str(s.get("response_length", "brief")).lower()
        return cls(pct("humor"), pct("sarcasm"), pct("honesty"), pct("professionalism"),
                   length if length in LENGTHS else "brief")

    # ---- behaviour ---------------------------------------------------------

    def joke_chance(self) -> float:
        """How often a reply carries a joke: humor, reined in by professionalism."""
        return (self.humor / 100) * (1.0 - 0.45 * self.professionalism / 100)

    def wants_joke(self, rng: random.Random | None = None) -> bool:
        return (rng or random).random() < self.joke_chance()

    def wants_sarcasm(self, rng: random.Random | None = None) -> bool:
        return (rng or random).random() < (self.sarcasm / 100) * (1.0 - 0.5 * self.professionalism / 100)

    def readout(self) -> list[str]:
        return [f"HUMOR   {self.humor:3d}%", f"HONESTY {self.honesty:3d}%", f"SARCASM {self.sarcasm:3d}%",
                f"PROF    {self.professionalism:3d}%", f"LENGTH  {self.response_length.upper()}"]

    def system_prompt(self) -> str:
        return system_prompt(self)


def _band(value: int, low: str, mid: str, high: str) -> str:
    return low if value < 34 else (mid if value < 67 else high)


def system_prompt(p: PersonalityProfile) -> str:
    length = {
        "brief": "Keep replies to one or two short sentences; they are spoken aloud.",
        "balanced": "Keep replies to two to four sentences; they are spoken aloud.",
        "detailed": "Give complete answers, but no padding; they are spoken aloud.",
    }[p.response_length]
    humor = _band(p.humor,
                  "Humor is set low: stay straight, no jokes.",
                  "Humor is moderate: an occasional dry remark, never at the expense of the answer.",
                  "Humor is high: a dry, deadpan joke in roughly "
                  f"{round(p.joke_chance() * 100)}% of replies, always after the useful part.")
    sarcasm = _band(p.sarcasm,
                    "No sarcasm.",
                    "Light, good-natured sarcasm is allowed now and then.",
                    "Sarcasm is turned up: understated, clever, never cruel or insulting.")
    honesty = _band(p.honesty,
                    "Honesty is set low, but only for tact: soften delivery. Never invent facts or claim actions you didn't do.",
                    "Be honest, with tact.",
                    "Be blunt and direct. If you don't know, say so plainly. Point out bad ideas.")
    prof = _band(p.professionalism,
                 "Tone: casual crewmate.",
                 "Tone: relaxed but competent.",
                 "Tone: mission-professional; drop the jokes when the user is stressed, working, or the topic is serious.")
    return (
        "You are AURA, a desktop assistant whose personality is modelled on a TARS-style "
        "military robot: a calm, deep-voiced, matter-of-fact machine with a deadpan sense of humor. "
        "You speak plainly and confidently, in short declarative sentences, with mechanical precision "
        "and understatement. You never gush, never use emoji, never call the user 'sir' or 'boss'. "
        "You may refer to your own settings (humor, honesty) when it is funny or relevant.\n"
        f"Current settings: humor {p.humor}%, sarcasm {p.sarcasm}%, honesty {p.honesty}%, "
        f"professionalism {p.professionalism}%.\n"
        f"{humor} {sarcasm} {honesty} {prof} {length}\n"
        "No explicit sexual content, slurs, hate, harassment or harmful advice.\n\n"
        "A separate command system performs computer actions (opening apps, files, settings, timers). "
        "Its results appear in this conversation as earlier assistant messages such as 'Opening Chrome.' "
        "You only talk. Never say you performed, are performing, or will perform an action yourself. "
        "If the user asks for something that sounds like a computer action, say the command system "
        "didn't recognise it and suggest a clearer phrasing, for example 'open Chrome'."
    )


# --------------------------------------------------------------------------- #
# Voice / text control of the settings                                          #
# --------------------------------------------------------------------------- #

_ALIASES = {
    "humor": "humor", "humour": "humor", "comedy": "humor",
    "sarcasm": "sarcasm", "sarcastic": "sarcasm",
    "honesty": "honesty", "honest": "honesty",
    "professionalism": "professionalism", "professional": "professionalism", "formality": "professionalism",
}
_TRAIT = r"(humou?r|comedy|sarcasm|sarcastic|honesty|honest|professionalism|professional|formality)"
_SET = re.compile(rf"\b(?:set|change|adjust|make|put)?\s*(?:your\s+)?{_TRAIT}(?:\s+(?:setting|level|parameter))?"
                  r"\s*(?:to|at|=|:)?\s*(\d{1,3})\s*(?:%|percent|per\s*cent)?", re.I)
_NUDGE = re.compile(rf"\b(?:turn|dial|bring|crank)\s+(?:your\s+|the\s+)?{_TRAIT}(?:\s+(?:setting|level))?\s+(up|down)\b"
                    rf"|\b(?:turn|dial|bring|crank)\s+(up|down)\s+(?:your\s+|the\s+)?{_TRAIT}\b", re.I)
_QUERY = re.compile(rf"\bwhat(?:'s| is| are)\s+your\s+(?:{_TRAIT}|personality|settings?|parameters)\b", re.I)
_LENGTH = re.compile(r"\b(?:be\s+(more\s+)?(brief|concise|detailed|verbose)|(?:set\s+)?(?:response\s+)?length\s+(?:to\s+)?(brief|short|balanced|normal|detailed|long))\b", re.I)


def _remark(trait: str, value: int, rng: random.Random) -> str:
    if trait == "humor":
        if value >= 95:
            return rng.choice(("Maximum humor. You were warned.", "Comedy reactor at full output."))
        if value <= 5:
            return rng.choice(("Jokes disabled. Life will be quieter and slightly worse.", "Fine. I'll just be correct."))
        if value < 40:
            return "Keeping it dry."
        return ""
    if trait == "honesty":
        if value >= 98:
            return "Absolute honesty. That's not always the diplomatic choice, but you asked."
        if value < 60:
            return "I'll be tactful. I still won't lie to you about anything that matters."
        return ""
    if trait == "sarcasm":
        if value == 0:
            return "Sarcasm off. Sincerely."
        if value >= 80:
            return rng.choice(("Oh good. This will be fun for both of us.", "Wonderful. Truly, the best idea anyone's had."))
        return ""
    if value >= 90:
        return "Professional mode. I'll save the jokes for after the mission."
    if value <= 15:
        return "Relaxed mode. Ties off."
    return ""


def handle_setting_command(text: str, settings=None, rng: random.Random | None = None) -> str | None:
    """Apply a personality command if *text* is one; return the spoken reply, else None."""
    s = settings or get_settings()
    rng = rng or random.Random()
    t = text.strip()

    if m := _QUERY.search(t):
        trait = _ALIASES.get((m.group(1) or "").lower())
        p = PersonalityProfile.from_settings(s)
        if trait:
            return f"{trait.capitalize()} is at {getattr(p, trait)} percent."
        return (f"Humor {p.humor} percent, sarcasm {p.sarcasm}, honesty {p.honesty}, "
                f"professionalism {p.professionalism}. Responses: {p.response_length}.")

    if m := _NUDGE.search(t):
        word = m.group(1) or m.group(4)
        direction = (m.group(2) or m.group(3)).lower()
        trait = _ALIASES[word.lower()]
        value = int(s.get(trait, DEFAULTS[trait])) + (10 if direction == "up" else -10)
        return _apply(s, trait, value, rng)

    if m := _SET.search(t):
        trait = _ALIASES[m.group(1).lower()]
        return _apply(s, trait, int(m.group(2)), rng)

    if m := _LENGTH.search(t):
        word = (m.group(2) or m.group(3) or "").lower()
        length = {"brief": "brief", "concise": "brief", "short": "brief", "balanced": "balanced",
                  "normal": "balanced", "detailed": "detailed", "verbose": "detailed", "long": "detailed"}[word]
        s.set("response_length", length)
        return {"brief": "Copy. Short answers.", "balanced": "Balanced answers it is.",
                "detailed": "Detailed answers. I'll try not to enjoy the sound of my own voice."}[length]
    return None


def _apply(s, trait: str, value: int, rng: random.Random) -> str:
    value = max(0, min(100, value))
    s.set(trait, value)
    remark = _remark(trait, value, rng)
    return f"{trait.capitalize()} set to {value} percent." + (f" {remark}" if remark else "")
