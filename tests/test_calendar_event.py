from datetime import UTC, date, datetime, timedelta

import pytest
from icalendar import Calendar

from moobot.db.models import (
    Birthday,
    CalendarType,
    MoobloomEvent,
    MoobloomEventAttendanceType,
)
from moobot.util.calendar_event import (
    CalendarEvent,
    build_birthday_event,
    build_calendar_event,
    get_ical_event,
    get_ical_feed,
)

UPDATED_AT = datetime.fromisoformat("2026-01-01T00:00")
YES = MoobloomEventAttendanceType.YES


def _get_event(
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    end_date: date = date(2026, 7, 4),
) -> MoobloomEvent:
    return MoobloomEvent(
        id=1,
        name="Party, at; the \\ park\nBEGIN:VEVENT",
        start_date=date(2026, 7, 4),
        start_time=start_time,
        end_date=end_date,
        end_time=end_time,
        updated_at=UPDATED_AT,
    )


def _get_birthday(month: int, day: int) -> Birthday:
    return Birthday(
        user_id="1234", month=month, day=day, display_name="Alice", updated_at=UPDATED_AT
    )


@pytest.mark.parametrize(
    ("event", "expected_start", "expected_end"),
    [
        (_get_event(), date(2026, 7, 4), date(2026, 7, 5)),
        (_get_event(end_date=date(2026, 7, 6)), date(2026, 7, 4), date(2026, 7, 7)),
        (
            _get_event(datetime.fromisoformat("2026-07-04T19:00")),
            datetime.fromisoformat("2026-07-04T19:00"),
            datetime.fromisoformat("2026-07-04T23:59"),
        ),
        (
            _get_event(
                datetime.fromisoformat("2026-07-04T19:00"),
                datetime.fromisoformat("2026-07-04T22:00"),
            ),
            datetime.fromisoformat("2026-07-04T19:00"),
            datetime.fromisoformat("2026-07-04T22:00"),
        ),
    ],
)
def test_build_calendar_event__times(
    event: MoobloomEvent, expected_start: date, expected_end: date
) -> None:
    calendar_event = build_calendar_event(event, YES)

    assert (calendar_event.start, calendar_event.end) == (expected_start, expected_end)


@pytest.mark.parametrize(
    ("month", "day", "expected_recurrence"),
    [(3, 14, "FREQ=YEARLY"), (2, 29, "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1")],
)
def test_build_birthday_event__recurs_yearly(
    month: int, day: int, expected_recurrence: str
) -> None:
    event = build_birthday_event(_get_birthday(month, day))

    assert event.name == "🎂 Alice's birthday"
    assert event.start == date(2000, month, day)
    assert event.end == date(2000, month, day) + timedelta(days=1)
    assert event.recurrence == expected_recurrence


@pytest.mark.parametrize(
    ("event", "today", "expected"),
    [
        (_get_event(), date(2026, 7, 4), True),
        (_get_event(), date(2026, 7, 5), False),
        (_get_event(datetime.fromisoformat("2026-07-04T19:00")), date(2026, 7, 4), True),
        (_get_event(datetime.fromisoformat("2026-07-04T19:00")), date(2026, 7, 5), False),
    ],
)
def test_is_upcoming(event: MoobloomEvent, today: date, expected: bool) -> None:
    assert build_calendar_event(event, YES).is_upcoming(today) == expected


def test_get_ical_event__escapes_text_and_converts_times_to_utc() -> None:
    event = _get_event(
        datetime.fromisoformat("2026-07-04T19:00"), datetime.fromisoformat("2026-07-04T22:00")
    )
    calendar_event = build_calendar_event(event, MoobloomEventAttendanceType.MAYBE)

    [ical_event] = Calendar.from_ical(get_ical_event(calendar_event)).walk("VEVENT")

    assert ical_event["uid"] == "moob1@moobot"
    assert ical_event["summary"] == event.name
    assert ical_event["status"] == "TENTATIVE"
    assert ical_event.decoded("dtstart") == datetime(2026, 7, 4, 23, tzinfo=UTC)
    assert ical_event.decoded("dtend") == datetime(2026, 7, 5, 2, tzinfo=UTC)


def test_get_ical_event__no_duration__leaves_out_end() -> None:
    start = datetime.fromisoformat("2026-07-04T23:59")
    event = CalendarEvent("moob1", "event", start, start, UPDATED_AT)

    assert b"DTEND" not in get_ical_event(event)


def test_get_ical_feed__birthdays__is_named_all_day_and_recurring() -> None:
    lines = (
        get_ical_feed(CalendarType.BIRTHDAYS, [build_birthday_event(_get_birthday(2, 29))])
        .decode()
        .splitlines()
    )

    assert "X-WR-CALNAME:Moobloom Birthdays" in lines
    assert "REFRESH-INTERVAL;VALUE=DURATION:PT1H" in lines
    assert "DTSTART;VALUE=DATE:20000229" in lines
    assert "RRULE:FREQ=YEARLY;BYMONTHDAY=-1;BYMONTH=2" in lines
    assert "TRANSP:TRANSPARENT" in lines
