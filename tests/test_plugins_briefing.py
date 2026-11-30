"""User plugins, weather (fake HTTP) and the daily briefing."""
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from tars.actions.results import ExecutionResult
from tars.actions.system import SystemAction
from tars.actions.weather import WeatherAction
from tars.core.assistant import Assistant
from tars.plugins import PluginRegistry
from support import IsolatedTarsTestCase

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "plugins" / "greeter.py"


class PluginTests(IsolatedTarsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.plugins_dir = Path(self.tars_home) / "plugins"
        self.plugins_dir.mkdir(parents=True)

    def test_example_plugin_runs_through_the_assistant(self):
        shutil.copy(EXAMPLE, self.plugins_dir / "greeter.py")
        assistant = Assistant(dry_run=True)
        self.assertEqual(assistant.handle("say hello to Kishan").response, "Hello, Kishan! Nice to meet you.")
        self.assertEqual(assistant.handle("who did you greet last").response, "The last person I greeted was Kishan.")
        self.assertIn("plugins: greeter, greeter-recall", assistant.handle("list my plugins").response)

    def test_confirm_plugins_ask_first(self):
        (self.plugins_dir / "risky.py").write_text(
            "from tars.plugins import Plugin\n"
            "PLUGIN = Plugin(name='wipe-cache', patterns=[r'^wipe the cache$'], handle=lambda m, c: 'Cache wiped.', risk='confirm')\n"
        )
        assistant = Assistant(dry_run=True)
        result = assistant.handle("wipe the cache")
        self.assertTrue(result.requires_confirmation)
        self.assertIn("'wipe-cache' plugin", result.response)
        self.assertEqual(assistant.handle("yes").response, "Cache wiped.")

    def test_broken_plugin_files_are_skipped_and_reported(self):
        (self.plugins_dir / "broken.py").write_text("this is not python\n")
        (self.plugins_dir / "empty.py").write_text("x = 1\n")
        registry = PluginRegistry(self.plugins_dir)
        self.assertEqual(registry.names(), [])
        self.assertIn("broken.py", registry.errors)
        self.assertIn("empty.py", registry.errors)

    def test_plugin_exception_becomes_a_readable_failure(self):
        (self.plugins_dir / "boom.py").write_text(
            "from tars.plugins import Plugin\n"
            "def h(m, c):\n    raise RuntimeError('kaboom')\n"
            "PLUGIN = Plugin(name='boom', patterns=[r'^go boom$'], handle=h)\n"
        )
        result = Assistant(dry_run=True).handle("go boom")
        self.assertFalse(result.success)
        self.assertIn("'boom' failed: kaboom", result.response)

    def test_plugins_do_not_shadow_builtins(self):
        shutil.copy(EXAMPLE, self.plugins_dir / "greeter.py")
        result = Assistant(dry_run=True).handle("what time is it")
        self.assertTrue(result.response.startswith("It is "))


def fake_fetch(url: str) -> dict:
    if "geocoding" in url:
        return {"results": [{"name": "Hyderabad", "country": "India", "latitude": 17.38, "longitude": 78.47}]}
    return {
        "current": {"temperature_2m": 29.4, "weather_code": 2},
        "daily": {"temperature_2m_max": [33.1], "temperature_2m_min": [24.6], "precipitation_probability_max": [45]},
    }


class WeatherAndBriefingTests(IsolatedTarsTestCase):
    def test_weather_sentence(self):
        result = WeatherAction(fetch=fake_fetch).today("Hyderabad")
        self.assertEqual(
            result.response,
            "In Hyderabad, India it's 29 degrees and partly cloudy, with a high of 33 and a low of 25 with a 45 percent chance of rain.",
        )

    def test_weather_needs_a_city_and_explains_how_to_set_one(self):
        result = Assistant(dry_run=True).handle("what's the weather")
        self.assertFalse(result.success)
        self.assertIn("remember that my city is", result.response)

    def test_remembered_city_is_used(self):
        assistant = Assistant(dry_run=True)
        assistant._weather = WeatherAction(fetch=fake_fetch)
        assistant.handle("remember that my city is Hyderabad")
        self.assertIn("In Hyderabad, India", assistant.handle("will it rain today").response)

    def test_briefing_composes_date_weather_battery_and_tasks(self):
        assistant = Assistant(dry_run=True)
        assistant._weather = WeatherAction(fetch=fake_fetch)
        assistant.handle("remember that my city is Hyderabad")
        assistant.handle("add finish the briefing to my task list")
        with patch.object(SystemAction, "battery", return_value=ExecutionResult(True, "Your battery is at 80 percent.")):
            text = assistant.handle("give me my daily briefing").response
        self.assertTrue(text.startswith("It's "))
        self.assertIn("In Hyderabad, India", text)
        self.assertIn("battery is at 80 percent", text)
        self.assertIn("finish the briefing", text)

    def test_weather_service_failure_is_reported_softly(self):
        def failing(url):
            raise OSError("no network")

        result = WeatherAction(fetch=failing).today("Hyderabad")
        self.assertFalse(result.success)
        self.assertIn("couldn't reach the weather service", result.response)


if __name__ == "__main__":
    unittest.main()
