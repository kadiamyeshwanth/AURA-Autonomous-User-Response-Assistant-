"""Personality dials: settings, voice commands, prompt, and the offline responder."""
import random
import unittest

import numpy as np

from aura.conversation.responder import ConversationResponder
from aura.personality import PersonalityProfile, handle_setting_command, system_prompt
from aura.voice.text_to_speech import SapiSynthesizer
from aura.voice.voice_fx import tars_voice
from aura.config.settings import get_settings
from support import IsolatedAuraTestCase


class PersonalityCommandTests(IsolatedAuraTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.settings = get_settings()

    def test_set_humor_by_voice(self):
        reply = handle_setting_command("set humor to 60 percent", self.settings)
        self.assertTrue(reply.startswith("Humor set to 60 percent"))
        self.assertEqual(self.settings.get("humor"), 60)

    def test_other_phrasings(self):
        handle_setting_command("honesty 95%", self.settings)
        self.assertEqual(self.settings.get("honesty"), 95)
        handle_setting_command("Set your sarcasm level at 10", self.settings)
        self.assertEqual(self.settings.get("sarcasm"), 10)
        handle_setting_command("turn your humour down", self.settings)
        self.assertEqual(self.settings.get("humor"), 65)
        handle_setting_command("crank up the professionalism", self.settings)
        self.assertEqual(self.settings.get("professionalism"), 70)

    def test_values_are_clamped(self):
        handle_setting_command("set humor to 400", self.settings)
        self.assertEqual(self.settings.get("humor"), 100)

    def test_queries(self):
        self.settings.set("humor", 42)
        self.assertEqual(handle_setting_command("what's your humor setting?", self.settings), "Humor is at 42 percent.")
        self.assertIn("honesty 90", handle_setting_command("what are your settings", self.settings))

    def test_response_length(self):
        handle_setting_command("be more detailed", self.settings)
        self.assertEqual(self.settings.get("response_length"), "detailed")

    def test_ordinary_text_is_not_a_command(self):
        for text in ("open chrome", "tell me a joke", "how honest are politicians", "set a timer for 5 minutes"):
            self.assertIsNone(handle_setting_command(text, self.settings), text)

    def test_assistant_handles_the_command(self):
        from aura.core.assistant import Assistant

        result = Assistant(dry_run=True).handle("set humor to 30 percent")
        self.assertTrue(result.success)
        self.assertIn("30 percent", result.response)


class ProfileTests(unittest.TestCase):
    def test_professionalism_reins_in_jokes(self):
        loose = PersonalityProfile(humor=80, professionalism=0)
        strict = PersonalityProfile(humor=80, professionalism=100)
        self.assertGreater(loose.joke_chance(), strict.joke_chance())
        self.assertEqual(PersonalityProfile(humor=0).joke_chance(), 0.0)

    def test_prompt_reflects_the_dials(self):
        prompt = system_prompt(PersonalityProfile(humor=10, sarcasm=90, honesty=95, response_length="detailed"))
        self.assertIn("humor 10%", prompt)
        self.assertIn("no jokes", prompt)
        self.assertIn("Sarcasm is turned up", prompt)
        self.assertIn("blunt", prompt)
        self.assertIn("complete answers", prompt)
        self.assertIn("Never say you performed", prompt)

    def test_humor_dial_changes_offline_replies(self):
        rng = random.Random(5)
        dry = ConversationResponder(PersonalityProfile(humor=0, sarcasm=0), rng)
        funny = ConversationResponder(PersonalityProfile(humor=100, sarcasm=0, professionalism=0), rng)
        straight = set(ConversationResponder._LINES["mood"][0])
        self.assertTrue(all(dry.respond("how are you") in straight for _ in range(20)))
        self.assertTrue(all(funny.respond("how are you") not in straight for _ in range(20)))
        self.assertIn("zero", dry.respond("tell me a joke"))

    def test_no_butler_honorifics(self):
        r = ConversationResponder(PersonalityProfile(humor=50, sarcasm=50), random.Random(1))
        for text in ("hello", "who are you", "how are you", "thanks", "bye", "what can you do", "blah"):
            for _ in range(10):
                self.assertNotRegex(r.respond(text).lower(), r"\b(sir|boss)\b")


class VoiceTests(unittest.TestCase):
    def test_fx_preserves_length_and_type(self):
        rate = 22050
        t = np.arange(rate) / rate
        x = (np.sin(2 * np.pi * 180 * t) * 12000).astype(np.int16)
        y = tars_voice(x, rate, 60)
        self.assertEqual(len(y), len(x))
        self.assertEqual(y.dtype, np.int16)
        self.assertFalse(np.array_equal(x, y))
        self.assertLessEqual(int(np.abs(y.astype(np.int32)).max()), 32767)

    def test_fx_off_is_identity(self):
        x = np.arange(-1000, 1000, dtype=np.int16)
        self.assertIs(tars_voice(x, 22050, 0), x)

    def test_markup_escapes_text_and_sets_pitch(self):
        xml = SapiSynthesizer.markup("Tom & <Jerry>", -4)
        self.assertEqual(xml, '<pitch absmiddle="-4">Tom &amp; &lt;Jerry&gt;</pitch>')


if __name__ == "__main__":
    unittest.main()
