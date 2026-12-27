from datetime import date, datetime
from unittest.mock import MagicMock

import pytest
from googleapiclient.errors import HttpError
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from moobot.db.crud.google import get_calendar_id, set_calendar_id
from moobot.db.models import CalendarType, GoogleApiUser
from moobot.util.calendar_event import CalendarEvent
from moobot.util.google import (
    GoogleCalendarClient,
    build_gcalendar_event,
    cancel_gcalendar_event,
    get_gcalendar_event_ids,
    set_gcalendar_event,
)

CALENDAR_ID = "calendar"


def _get_http_error(status: int) -> HttpError:
    return HttpError(MagicMock(status=status, reason="error"), b"")


def _get_service(existing_event: dict | None) -> MagicMock:
    service = MagicMock()
    get = service.events.return_value.get.return_value.execute
    if existing_event is None:
        get.side_effect = _get_http_error(404)
    else:
        get.return_value = existing_event
    return service


def _get_birthday_event() -> CalendarEvent:
    return CalendarEvent(
        id="moobb1234",
        name="🎂 Alice's birthday",
        start=date(2000, 3, 14),
        end=date(2000, 3, 15),
        updated_at=datetime.fromisoformat("2026-01-01T00:00"),
        recurrence="FREQ=YEARLY",
        is_busy=False,
    )


def test_build_gcalendar_event__all_day_recurring() -> None:
    assert build_gcalendar_event(_get_birthday_event()) == {
        "id": "moobb1234",
        "summary": "🎂 Alice's birthday",
        "start": {"date": "2000-03-14"},
        "end": {"date": "2000-03-15"},
        "recurrence": ["RRULE:FREQ=YEARLY"],
        "transparency": "transparent",
        "status": "confirmed",
    }


def test_build_gcalendar_event__tentative_with_times() -> None:
    event = CalendarEvent(
        id="moob1",
        name="party",
        start=datetime.fromisoformat("2026-07-04T19:00"),
        end=datetime.fromisoformat("2026-07-04T22:00"),
        updated_at=datetime.fromisoformat("2026-01-01T00:00"),
        location="park",
        description="fun",
        is_tentative=True,
    )

    assert build_gcalendar_event(event) == {
        "id": "moob1",
        "summary": "party",
        "start": {"dateTime": "2026-07-04T19:00:00", "timeZone": "America/New_York"},
        "end": {"dateTime": "2026-07-04T22:00:00", "timeZone": "America/New_York"},
        "location": "park",
        "description": "fun",
        "transparency": "opaque",
        "status": "tentative",
    }


@pytest.mark.parametrize("status", ["confirmed", "cancelled"])
def test_set_gcalendar_event__existing_event__updates_it(status: str) -> None:
    service = _get_service({"id": "moobb1234", "status": status, "etag": "1"})
    event = build_gcalendar_event(_get_birthday_event())

    set_gcalendar_event(service, CALENDAR_ID, event)

    service.events.return_value.insert.assert_not_called()
    update_kwargs = service.events.return_value.update.call_args.kwargs
    assert update_kwargs["eventId"] == "moobb1234"
    assert update_kwargs["body"] == {**event, "etag": "1"}


def test_set_gcalendar_event__no_existing_event__inserts_it() -> None:
    service = _get_service(None)
    event = build_gcalendar_event(_get_birthday_event())

    set_gcalendar_event(service, CALENDAR_ID, event)

    service.events.return_value.insert.assert_called_once_with(calendarId=CALENDAR_ID, body=event)


def test_cancel_gcalendar_event__existing_event__sets_cancelled_instead_of_deleting() -> None:
    service = _get_service({"id": "moobb1234", "status": "confirmed"})

    cancel_gcalendar_event(service, CALENDAR_ID, "moobb1234")

    service.events.return_value.delete.assert_not_called()
    assert service.events.return_value.update.call_args.kwargs["body"]["status"] == "cancelled"


@pytest.mark.parametrize("existing_event", [None, {"id": "moobb1234", "status": "cancelled"}])
def test_cancel_gcalendar_event__missing_or_cancelled__does_nothing(
    existing_event: dict | None,
) -> None:
    service = _get_service(existing_event)

    cancel_gcalendar_event(service, CALENDAR_ID, "moobb1234")

    service.events.return_value.update.assert_not_called()


def test_get_gcalendar_event_ids__several_pages__returns_all() -> None:
    service = MagicMock()
    events = service.events.return_value
    events.list.return_value.execute.return_value = {"items": [{"id": "moob1"}]}
    second_request = MagicMock()
    second_request.execute.return_value = {"items": [{"id": "moob2"}]}
    events.list_next.side_effect = [second_request, None]

    assert get_gcalendar_event_ids(service, CALENDAR_ID) == ["moob1", "moob2"]


@pytest.mark.parametrize(
    ("stored_calendar_id", "exists", "expected_calendar_id"),
    [
        (None, False, "new-calendar"),
        ("old-calendar", True, "old-calendar"),
        ("old-calendar", False, "new-calendar"),
    ],
)
def test_get_or_create_calendar__only_creates_missing_calendar(
    test_db_session: sessionmaker[Session],
    mocker: MockerFixture,
    stored_calendar_id: str | None,
    exists: bool,
    expected_calendar_id: str,
) -> None:
    mocker.patch("moobot.util.google.Session", test_db_session)
    mocker.patch("moobot.util.google.get_calendar_service")
    mocker.patch("moobot.util.google.calendar_exists", return_value=exists)
    mocker.patch("moobot.util.google.create_calendar", return_value="new-calendar")
    if stored_calendar_id is not None:
        with test_db_session() as session:
            set_calendar_id(session, 1234, CalendarType.EVENTS, stored_calendar_id)

    client = GoogleCalendarClient(GoogleApiUser(user_id="1234"))

    assert client.get_or_create_calendar(CalendarType.EVENTS) == expected_calendar_id
    with test_db_session() as session:
        assert get_calendar_id(session, 1234, CalendarType.EVENTS) == expected_calendar_id
        assert get_calendar_id(session, 1234, CalendarType.BIRTHDAYS) is None
