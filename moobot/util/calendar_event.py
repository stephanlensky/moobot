from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from icalendar import Calendar, Event, vDuration, vRecur

from moobot.db.models import (
    Birthday,
    CalendarType,
    MoobloomEvent,
    MoobloomEventAttendanceType,
)
from moobot.settings import get_settings
from moobot.util.time import local_tz

settings = get_settings()

# a leap year, so that february 29 birthdays have a valid start date
BIRTHDAY_START_YEAR = 2000
CALENDAR_EVENT_ID_PATTERN = re.compile(r"moobb?\d+")
CALENDAR_FEED_REFRESH_INTERVAL = timedelta(hours=1)


@dataclass(frozen=True)
class CalendarEvent:
    """
    An event in the format shared by all calendar providers.

    Times are naive local datetimes. All-day events use dates instead, with an exclusive end date.
    """

    id: str
    name: str
    start: date | datetime
    end: date | datetime
    updated_at: datetime
    location: str | None = None
    description: str | None = None
    recurrence: str | None = None
    is_tentative: bool = False
    is_busy: bool = True

    def is_upcoming(self, today: date) -> bool:
        if self.recurrence is not None:
            return True
        if isinstance(self.end, datetime):
            return self.end.date() >= today
        return self.end > today


def get_calendar_name(calendar_type: CalendarType) -> str:
    if calendar_type == CalendarType.BIRTHDAYS:
        return settings.google_calendar_sync_birthday_calendar_name
    return settings.google_calendar_sync_calendar_name


def get_event_id(event: MoobloomEvent) -> str:
    return f"moob{event.id}"


def get_birthday_event_id(user_id: int) -> str:
    # google event ids only allow the characters a-v and 0-9
    return f"moobb{user_id}"


def is_calendar_event_id(event_id: str) -> bool:
    return CALENDAR_EVENT_ID_PATTERN.fullmatch(event_id) is not None


def build_calendar_event(
    event: MoobloomEvent, attendance_type: MoobloomEventAttendanceType
) -> CalendarEvent:
    start: date | datetime
    end: date | datetime
    if event.start_time:
        start = event.start_time
        # no end time defined, assume end of day
        end = event.end_time or event.start_time.replace(hour=23, minute=59)
    else:
        start = event.start_date
        end = event.end_date + timedelta(days=1)

    return CalendarEvent(
        id=get_event_id(event),
        name=event.name,
        start=start,
        end=end,
        updated_at=event.updated_at,
        location=event.location,
        description=event.description,
        is_tentative=attendance_type == MoobloomEventAttendanceType.MAYBE,
    )


def build_birthday_event(birthday: Birthday) -> CalendarEvent:
    user_id = int(birthday.user_id)
    name = birthday.display_name or f"User {user_id}"
    start = date(BIRTHDAY_START_YEAR, birthday.month, birthday.day)
    is_leap_day = (birthday.month, birthday.day) == (2, 29)
    return CalendarEvent(
        id=get_birthday_event_id(user_id),
        name=f"🎂 {name}'s birthday",
        start=start,
        end=start + timedelta(days=1),
        updated_at=birthday.updated_at,
        recurrence="FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1" if is_leap_day else "FREQ=YEARLY",
        is_busy=False,
    )


def _get_ical_time(value: date | datetime) -> date | datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=local_tz()).astimezone(UTC)
    return value


def _build_ical_event(event: CalendarEvent) -> Event:
    ical_event = Event()
    ical_event.add("uid", f"{event.id}@moobot")
    ical_event.add("dtstamp", event.updated_at.replace(tzinfo=UTC))
    ical_event.add("last-modified", event.updated_at.replace(tzinfo=UTC))
    ical_event.add("summary", event.name)
    start, end = _get_ical_time(event.start), _get_ical_time(event.end)
    ical_event.add("dtstart", start)
    if end > start:
        ical_event.add("dtend", end)
    if event.location is not None:
        ical_event.add("location", event.location)
    if event.description is not None:
        ical_event.add("description", event.description)
    if event.recurrence is not None:
        ical_event.add("rrule", vRecur.from_ical(event.recurrence))
    ical_event.add("status", "TENTATIVE" if event.is_tentative else "CONFIRMED")
    ical_event.add("transp", "OPAQUE" if event.is_busy else "TRANSPARENT")
    return ical_event


def _build_ical_calendar(events: list[CalendarEvent]) -> Calendar:
    ical_calendar = Calendar()
    ical_calendar.add("prodid", "-//moobot//moobot//EN")
    ical_calendar.add("version", "2.0")
    for event in events:
        ical_calendar.add_component(_build_ical_event(event))
    return ical_calendar


def get_ical_event(event: CalendarEvent) -> bytes:
    return _build_ical_calendar([event]).to_ical()


def get_ical_feed(calendar_type: CalendarType, events: list[CalendarEvent]) -> bytes:
    ical_calendar = _build_ical_calendar(events)
    ical_calendar.add("name", get_calendar_name(calendar_type))
    ical_calendar.add("x-wr-calname", get_calendar_name(calendar_type))
    refresh_interval = vDuration(CALENDAR_FEED_REFRESH_INTERVAL)
    refresh_interval.params["VALUE"] = "DURATION"
    ical_calendar.add("refresh-interval", refresh_interval)
    ical_calendar.add("x-published-ttl", vDuration(CALENDAR_FEED_REFRESH_INTERVAL))
    return ical_calendar.to_ical()
