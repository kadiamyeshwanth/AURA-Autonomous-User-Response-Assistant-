"""Calendar from an ICS feed (recurrence, all-day, time zones) and GitHub pages from the repo remote."""
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tars.actions.calendar import CalendarAction
from tars.actions.github import GitHubAction
from tars.core.assistant import Assistant
from support import IsolatedTarsTestCase


def ics(now: datetime) -> str:
    """A calendar with: a timed meeting today, an all-day event today, a weekly standup
    that started three weeks ago on today's weekday, a UTC event tomorrow, and one last week."""
    day = now.strftime("%Y%m%d")
    tomorrow = (now + timedelta(days=1)).strftime("%Y%m%d")
    three_weeks_ago = (now - timedelta(days=21)).strftime("%Y%m%d")
    last_week = (now - timedelta(days=7)).strftime("%Y%m%d")
    return f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:1
DTSTART:{day}T150000
DTEND:{day}T160000
SUMMARY:Design review
LOCATION:Room 4
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTART;VALUE=DATE:{day}
DTEND;VALUE=DATE:{tomorrow}
SUMMARY:Public holiday
END:VEVENT
BEGIN:VEVENT
UID:3
DTSTART:{three_weeks_ago}T093000
DTEND:{three_weeks_ago}T094500
RRULE:FREQ=WEEKLY;COUNT=10
SUMMARY:Standup
END:VEVENT
BEGIN:VEVENT
UID:4
DTSTART:{tomorrow}T040000Z
DTEND:{tomorrow}T050000Z
SUMMARY:Call with London
END:VEVENT
BEGIN:VEVENT
UID:5
DTSTART:{last_week}T100000
DTEND:{last_week}T110000
SUMMARY:Old thing
END:VEVENT
END:VCALENDAR
"""


class CalendarTests(IsolatedTarsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
        self.path = Path(self.tars_home) / "cal.ics"
        self.path.write_text(ics(self.now), encoding="utf-8")

    def test_today_lists_timed_all_day_and_recurring_events_in_order(self):
        result = CalendarAction().day(str(self.path), 0, now=self.now)
        self.assertTrue(result.success, result.response)
        self.assertEqual(
            result.response,
            "You have 3 events today: Public holiday all day; Standup at 9:30 AM; Design review at 3:00 PM.",
        )

    def test_tomorrow_converts_utc_to_local(self):
        result = CalendarAction().day(str(self.path), 1, now=self.now)
        self.assertIn("Call with London at", result.response)

    def test_next_event_skips_past_and_all_day(self):
        result = CalendarAction().next_event(str(self.path), now=self.now.replace(hour=10))
        self.assertEqual(result.response, "Next up: Design review today at 3:00 PM in Room 4.")

    def test_assistant_uses_the_remembered_calendar_link_and_briefing_includes_it(self):
        assistant = Assistant(dry_run=True)
        self.assertIn("remember that my calendar link is", assistant.handle("what's on my calendar today").response)
        assistant.handle(f"remember that my calendar link is {self.path}")
        self.assertIn("Design review at 3:00 PM", assistant.handle("what meetings do I have today").response)
        self.assertIn("Design review", assistant.briefing())

    def test_unreadable_feed_is_reported_softly(self):
        result = CalendarAction().day(str(Path(self.tars_home) / "missing.ics"), 0)
        self.assertFalse(result.success)
        self.assertIn("couldn't read your calendar", result.response)


class GitHubTests(IsolatedTarsTestCase):
    def test_slug_from_https_and_ssh_remotes(self):
        for url in ("https://github.com/kishan/tars.git", "git@github.com:kishan/tars.git",
                    "ssh://git@github.com/kishan/tars", "https://github.com/kishan/tars/"):
            with self.subTest(url=url):
                self.assertEqual(GitHubAction.slug_from_remote(url), "kishan/tars")
        self.assertIsNone(GitHubAction.slug_from_remote("https://gitlab.com/x/y.git"))

    def test_account_pages_need_no_repository(self):
        assistant = Assistant(dry_run=True)
        self.assertEqual(assistant.handle("open my pull requests").response, "I would open your pull requests.")

    def test_repo_pages_use_the_current_project_remote(self):
        assistant = Assistant(dry_run=True)
        assistant.context.last_project = Path(self.tars_home)
        with patch.object(GitHubAction, "slug", return_value="kishan/tars"), patch.object(
            type(assistant), "_repository", return_value=Path(self.tars_home)
        ):
            self.assertEqual(assistant.handle("open this repo on github").response,
                             "I would open the repository for kishan/tars on GitHub.")
            self.assertEqual(assistant.handle("open the current project's issues on github").response,
                             "I would open its issues for kishan/tars on GitHub.")

    def test_without_a_remote_it_explains(self):
        assistant = Assistant(dry_run=True)
        # No project open; the working directory is not a repository either (the
        # test checkout itself has a GitHub origin, so pin that down explicitly).
        with patch.object(type(assistant), "_repository", return_value=None):
            result = assistant.handle("open this repo on github")
        self.assertFalse(result.success)
        self.assertIn("GitHub remote", result.response)


if __name__ == "__main__":
    unittest.main()
