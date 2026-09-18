from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.request import urlopen

from aura.actions.results import ExecutionResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Event:
    start: datetime
    end: datetime
    title: str
    all_day: bool = False
    location: str = ""

    def when(self) -> str:
        if self.all_day:
            return "all day"
        return self.start.strftime("%I:%M %p").lstrip("0")


class CalendarAction:
    """Today's / tomorrow's events from an iCalendar feed (Google, Outlook, Apple all export one).

    The source is a private ICS URL or a local ``.ics`` file: no OAuth, no
    app registration. Recurring events are expanded with dateutil. The feed
    is cached for ten minutes so the briefing and a follow-up question don't
    fetch twice.
    """

    CACHE_SECONDS = 600

    def __init__(self, fetch=None) -> None:
        self._fetch = fetch or self._read_source
        self._cache: tuple[str, float, list] | None = None

    # ------------------------------------------------------------------ #
    # Source                                                               #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _read_source(source: str) -> bytes:
        if source.lower().startswith(("http://", "https://", "webcal://")):
            url = "https://" + source[len("webcal://"):] if source.lower().startswith("webcal://") else source
            with urlopen(url, timeout=15) as response:
                return response.read()
        return Path(source).expanduser().read_bytes()

    def _components(self, source: str) -> list:
        now = time.monotonic()
        if self._cache and self._cache[0] == source and now - self._cache[1] < self.CACHE_SECONDS:
            return self._cache[2]
        from icalendar import Calendar

        raw = self._fetch(source)
        calendar = Calendar.from_ical(raw)
        events = [component for component in calendar.walk() if component.name == "VEVENT"]
        self._cache = (source, now, events)
        return events

    # ------------------------------------------------------------------ #
    # Expansion                                                            #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _local(value) -> tuple[datetime, bool]:
        """Normalise a DTSTART/DTEND value to a naive local datetime; flag all-day dates."""
        if isinstance(value, datetime):
            if value.tzinfo is not None:
                value = value.astimezone().replace(tzinfo=None)
            return value, False
        if isinstance(value, date):
            return datetime(value.year, value.month, value.day), True
        raise TypeError(f"unsupported date value {value!r}")

    def events_between(self, source: str, start: datetime, end: datetime) -> list[Event]:
        from dateutil.rrule import rrulestr

        found: list[Event] = []
        for component in self._components(source):
            try:
                dtstart_raw = component.decoded("DTSTART")
                first, all_day = self._local(dtstart_raw)
                if "DTEND" in component:
                    last, _ = self._local(component.decoded("DTEND"))
                elif "DURATION" in component:
                    last = first + component.decoded("DURATION")
                else:
                    last = first + (timedelta(days=1) if all_day else timedelta(hours=1))
                duration = last - first
                title = str(component.get("SUMMARY", "Untitled")).strip()
                location = str(component.get("LOCATION", "") or "").strip()
                if "RRULE" in component:
                    rule_text = component["RRULE"].to_ical().decode()
                    rule = rrulestr(rule_text, dtstart=first)
                    occurrences = rule.between(start - duration, end, inc=True)
                else:
                    occurrences = [first]
                for occurrence in occurrences:
                    if occurrence.tzinfo is not None:
                        occurrence = occurrence.astimezone().replace(tzinfo=None)
                    finish = occurrence + duration
                    if finish > start and occurrence < end:
                        found.append(Event(occurrence, finish, title, all_day, location))
            except Exception as exc:  # one odd event must not hide the rest
                logger.debug("Skipping calendar component: %s", exc)
        found.sort(key=lambda e: (not e.all_day, e.start))
        return found

    # ------------------------------------------------------------------ #
    # Spoken answers                                                       #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _needs_source() -> ExecutionResult:
        return ExecutionResult(
            False,
            "I don't have your calendar yet. Say: remember that my calendar link is [the private iCal address "
            "from Google Calendar, Outlook or iCloud].",
        )

    def day(self, source: str | None, day_offset: int = 0, *, now: datetime | None = None) -> ExecutionResult:
        if not source:
            return self._needs_source()
        label = {0: "today", 1: "tomorrow"}.get(day_offset, "that day")
        now = now or datetime.now()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=day_offset)
        end = start + timedelta(days=1)
        try:
            events = self.events_between(source, start, end)
        except Exception as exc:
            logger.warning("Calendar read failed: %s", exc)
            return ExecutionResult(False, "I couldn't read your calendar right now.")
        if not events:
            return ExecutionResult(True, f"Nothing on your calendar {label}.")
        parts = [f"{e.title} {e.when()}" if e.all_day else f"{e.title} at {e.when()}" for e in events]
        count = f"{len(events)} event{'s' if len(events) != 1 else ''}"
        return ExecutionResult(True, f"You have {count} {label}: " + "; ".join(parts) + ".")

    def next_event(self, source: str | None, *, now: datetime | None = None) -> ExecutionResult:
        if not source:
            return self._needs_source()
        now = now or datetime.now()
        try:
            events = [e for e in self.events_between(source, now, now + timedelta(days=14)) if e.start >= now or e.all_day]
        except Exception as exc:
            logger.warning("Calendar read failed: %s", exc)
            return ExecutionResult(False, "I couldn't read your calendar right now.")
        timed = [e for e in events if not e.all_day]
        if not timed:
            return ExecutionResult(True, "Nothing scheduled in the next two weeks.")
        event = timed[0]
        day = "today" if event.start.date() == now.date() else (
            "tomorrow" if event.start.date() == now.date() + timedelta(days=1) else event.start.strftime("on %A")
        )
        where = f" in {event.location}" if event.location else ""
        return ExecutionResult(True, f"Next up: {event.title} {day} at {event.when()}{where}.")
