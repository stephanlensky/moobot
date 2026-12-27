import asyncio
from datetime import date, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.auth.exceptions import RefreshError
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from moobot.calendar_sync import (
    complete_unfinished_calendar_setups,
    disable_calendar_sync,
    enable_calendar_sync,
    handle_calendar_sync_on_birthday_change,
    handle_calendar_sync_on_rsvp,
    retry_failed_calendar_syncs,
    sync_calendar,
    update_birthday_names,
)
from moobot.db.crud.birthdays import get_birthday, set_birthday
from moobot.db.crud.caldav import get_caldav_user, set_caldav_user
from moobot.db.crud.calendar_sync import (
    add_calendar_sync,
    get_calendar_sync,
    get_calendar_sync_by_feed_token_hash,
    set_calendar_sync_needs_sync,
)
from moobot.db.crud.google import get_api_user_by_user_id, set_api_user
from moobot.db.models import (
    CalendarProvider,
    CalendarSync,
    CalendarType,
    MoobloomEvent,
    MoobloomEventAttendanceType,
    MoobloomEventRSVP,
)
from moobot.exceptions import CaldavError, CalendarAuthorizationError
from moobot.util.calendar_links import get_token_hash

USER_ID = 1234
OTHER_USER_ID = 5678
EVENTS = CalendarType.EVENTS
BIRTHDAYS = CalendarType.BIRTHDAYS
GOOGLE = CalendarProvider.GOOGLE
CALDAV = CalendarProvider.CALDAV
FEED = CalendarProvider.FEED


def _add_sync(
    session: Session,
    calendar_type: CalendarType,
    provider: CalendarProvider = GOOGLE,
    user_id: int = USER_ID,
) -> None:
    if provider == GOOGLE:
        set_api_user(session, user_id, "token", "refresh-token", "https://token.example", "scope")
    elif provider == CALDAV:
        set_caldav_user(session, user_id, "https://dav.example/home/", "alice", "encrypted")
    add_calendar_sync(session, user_id, calendar_type, provider)


def _get_sync(
    db_session: sessionmaker[Session], calendar_type: CalendarType
) -> CalendarSync | None:
    with db_session() as session:
        return get_calendar_sync(session, USER_ID, calendar_type)


def _get_existing_sync(
    db_session: sessionmaker[Session], calendar_type: CalendarType
) -> CalendarSync:
    calendar_sync = _get_sync(db_session, calendar_type)
    assert calendar_sync is not None
    return calendar_sync


@pytest.fixture
def db_session(
    test_db_session: sessionmaker[Session], mocker: MockerFixture
) -> sessionmaker[Session]:
    mocker.patch("moobot.calendar_sync.Session", test_db_session)
    mocker.patch("moobot.util.calendar_links.Session", test_db_session)
    mocker.patch("moobot.calendar_sync.get_google_auth_url", return_value="https://auth.example")
    return test_db_session


@pytest.fixture
def calendar(mocker: MockerFixture) -> MagicMock:
    calendar = MagicMock()
    calendar.get_or_create_calendar.side_effect = lambda calendar_type: calendar_type.value
    calendar.get_event_ids.return_value = []
    mocker.patch("moobot.calendar_sync.get_calendar_client", return_value=calendar)
    return calendar


@pytest.fixture
def run_threads(mocker: MockerFixture) -> MagicMock:
    return mocker.patch(
        "moobot.calendar_sync.start_thread", side_effect=lambda target, *args: target(*args)
    )


@pytest.fixture
def run_coroutine_threadsafe(mocker: MockerFixture) -> MagicMock:
    def run(coroutine: Any, loop: Any) -> MagicMock:
        future = MagicMock()
        future.result.return_value = asyncio.run(coroutine)
        return future

    return mocker.patch("moobot.calendar_sync.run_coroutine_threadsafe", side_effect=run)


def _get_client() -> MagicMock:
    client = MagicMock()
    member = MagicMock(display_name="Alice")
    guild = MagicMock()
    guild.get_member.side_effect = lambda user_id: member if user_id == USER_ID else None
    client.guilds = [guild]
    client.get_user.return_value = None
    client.fetch_user = AsyncMock(return_value=MagicMock(send=AsyncMock()))
    return client


def _get_user(user_id: int = USER_ID) -> MagicMock:
    user = MagicMock(id=user_id, display_name="Alice")
    user.name = "alice"
    user.send = AsyncMock()
    return user


def _get_event(event_id: int = 1, day: date = date(2026, 1, 1)) -> MoobloomEvent:
    return MoobloomEvent(
        id=event_id,
        name="event",
        start_date=day,
        end_date=day,
        updated_at=datetime.fromisoformat("2026-01-01T00:00"),
    )


def _sync_rsvp(
    client: MagicMock | None = None,
    rsvp_type: MoobloomEventAttendanceType = MoobloomEventAttendanceType.YES,
) -> None:
    handle_calendar_sync_on_rsvp(client or _get_client(), _get_user(), _get_event(), rsvp_type)


def _get_set_event_ids(calendar: MagicMock) -> list[str]:
    return [call.args[1].id for call in calendar.set_event.call_args_list]


@pytest.fixture(params=[GOOGLE, CALDAV])
def events_sync(request: pytest.FixtureRequest, db_session: sessionmaker[Session]) -> None:
    with db_session() as session:
        _add_sync(session, EVENTS, request.param)


@pytest.mark.usefixtures("events_sync", "run_threads")
def test_sync_rsvp__yes__sets_event(calendar: MagicMock) -> None:
    _sync_rsvp()

    [call] = calendar.set_event.call_args_list
    assert call.args[0] == "events"
    assert call.args[1].id == "moob1"
    calendar.close.assert_called_once_with()


@pytest.mark.usefixtures("events_sync", "run_threads")
def test_sync_rsvp__no__deletes_event(calendar: MagicMock) -> None:
    _sync_rsvp(rsvp_type=MoobloomEventAttendanceType.NO)

    calendar.delete_event.assert_called_once_with("events", "moob1")
    calendar.set_event.assert_not_called()


@pytest.mark.usefixtures("events_sync")
def test_sync_rsvp__starts_thread_instead_of_blocking(
    mocker: MockerFixture, calendar: MagicMock
) -> None:
    thread = mocker.patch("moobot.calendar_sync.Thread")

    _sync_rsvp()

    assert thread.call_args.kwargs["target"] is sync_calendar
    assert thread.call_args.kwargs["daemon"] is True
    thread.return_value.start.assert_called_once_with()
    calendar.set_event.assert_not_called()


@pytest.mark.parametrize(
    ("calendar_type", "provider"), [(BIRTHDAYS, GOOGLE), (BIRTHDAYS, CALDAV), (EVENTS, FEED)]
)
def test_sync_rsvp__nothing_to_push__does_nothing(
    db_session: sessionmaker[Session],
    run_threads: MagicMock,
    calendar_type: CalendarType,
    provider: CalendarProvider,
) -> None:
    with db_session() as session:
        _add_sync(session, calendar_type, provider)

    _sync_rsvp()

    run_threads.assert_not_called()


@pytest.mark.usefixtures("run_threads", "run_coroutine_threadsafe")
@pytest.mark.parametrize(
    ("provider", "error", "provider_name"),
    [
        (GOOGLE, RefreshError(), "Google Calendar"),
        (CALDAV, CalendarAuthorizationError(), "calendar server"),
    ],
)
def test_sync_rsvp__auth_error__removes_user_and_sends_dm(
    db_session: sessionmaker[Session],
    calendar: MagicMock,
    provider: CalendarProvider,
    error: Exception,
    provider_name: str,
) -> None:
    with db_session() as session:
        _add_sync(session, EVENTS, provider)
        _add_sync(session, BIRTHDAYS, provider)
    calendar.set_event.side_effect = error
    client = _get_client()

    _sync_rsvp(client)

    with db_session() as session:
        assert get_api_user_by_user_id(session, USER_ID) is None
        assert get_caldav_user(session, USER_ID) is None
    assert _get_sync(db_session, EVENTS) is None
    assert _get_sync(db_session, BIRTHDAYS) is None
    [call] = client.fetch_user.return_value.send.await_args_list
    assert f"syncing to your {provider_name}" in call.args[0]
    assert "expired or been revoked" in call.args[0]


@pytest.mark.usefixtures("events_sync", "run_threads", "run_coroutine_threadsafe")
def test_failed_sync__is_retried_with_all_events_without_dm(
    db_session: sessionmaker[Session], calendar: MagicMock, mocker: MockerFixture
) -> None:
    mocker.patch("moobot.calendar_sync.local_today", return_value=date(2026, 1, 1))
    with db_session() as session:
        calendar_sync = get_calendar_sync(session, USER_ID, EVENTS)
        assert calendar_sync is not None
        calendar_sync.setup_finished = True
        session.add_all(
            [
                _get_event(1),
                _get_event(2, date(2025, 1, 1)),
                *[
                    MoobloomEventRSVP(
                        user_id=str(USER_ID), event_id=event_id, attendance_type="attending"
                    )
                    for event_id in (1, 2)
                ],
            ]
        )
        session.commit()
    calendar.get_or_create_calendar.side_effect = CaldavError("server is down")
    client = _get_client()

    _sync_rsvp(client)

    assert _get_existing_sync(db_session, EVENTS).needs_sync
    calendar.get_or_create_calendar.side_effect = None
    calendar.get_or_create_calendar.return_value = "events"
    calendar.get_event_ids.return_value = ["moob1", "moob2", "moob3", "added-by-user"]

    retry_failed_calendar_syncs(MagicMock(client=client))

    assert _get_set_event_ids(calendar) == ["moob1"]
    calendar.delete_event.assert_called_once_with("events", "moob3")
    assert not _get_existing_sync(db_session, EVENTS).needs_sync
    client.fetch_user.assert_not_awaited()


@pytest.mark.usefixtures("events_sync", "run_coroutine_threadsafe")
def test_failed_setup__finishes_and_sends_dm_on_retry(
    db_session: sessionmaker[Session], calendar: MagicMock
) -> None:
    calendar.get_event_ids.side_effect = CaldavError("server is down")
    client = _get_client()
    bot = MagicMock(client=client)

    complete_unfinished_calendar_setups(bot)
    complete_unfinished_calendar_setups(bot)

    calendar.get_event_ids.assert_called_once()
    client.fetch_user.assert_not_awaited()
    calendar.get_event_ids.side_effect = None

    retry_failed_calendar_syncs(bot)

    calendar_sync = _get_existing_sync(db_session, EVENTS)
    assert calendar_sync.setup_finished
    assert not calendar_sync.needs_sync
    client.fetch_user.return_value.send.assert_awaited_once()


@pytest.fixture
def birthday_subscribers(db_session: sessionmaker[Session]) -> None:
    with db_session() as session:
        _add_sync(session, BIRTHDAYS, GOOGLE)
        _add_sync(session, BIRTHDAYS, CALDAV, OTHER_USER_ID)
        _add_sync(session, BIRTHDAYS, FEED, 9999)


@pytest.mark.usefixtures("birthday_subscribers", "run_threads")
def test_birthday_change__set__adds_event_to_every_birthday_calendar(
    db_session: sessionmaker[Session], calendar: MagicMock
) -> None:
    with db_session() as session:
        set_birthday(session, USER_ID, 3, 14)

    handle_calendar_sync_on_birthday_change(_get_client(), USER_ID)

    assert _get_set_event_ids(calendar) == [f"moobb{USER_ID}"] * 2
    event = calendar.set_event.call_args.args[1]
    assert event.name == "🎂 Alice's birthday"
    assert event.start == date(2000, 3, 14)


@pytest.mark.usefixtures("birthday_subscribers", "run_threads")
def test_birthday_change__cleared__deletes_event_in_every_birthday_calendar(
    calendar: MagicMock,
) -> None:
    handle_calendar_sync_on_birthday_change(_get_client(), USER_ID)

    assert [call.args for call in calendar.delete_event.call_args_list] == [
        ("birthdays", f"moobb{USER_ID}")
    ] * 2


def test_update_birthday_names__keeps_name_of_unknown_user(
    db_session: sessionmaker[Session],
) -> None:
    with db_session() as session:
        set_birthday(session, USER_ID, 3, 14)
        set_birthday(session, OTHER_USER_ID, 3, 15)
        other_birthday = get_birthday(session, OTHER_USER_ID)
        assert other_birthday is not None
        other_birthday.display_name = "Bob"
        session.commit()

    update_birthday_names(_get_client())

    with db_session() as session:
        names = []
        for user_id in (USER_ID, OTHER_USER_ID):
            birthday = get_birthday(session, user_id)
            assert birthday is not None
            names.append(birthday.display_name)
    assert names == ["Alice", "Bob"]


@pytest.mark.usefixtures("run_coroutine_threadsafe")
@pytest.mark.parametrize("provider", list(CalendarProvider))
def test_complete_setups__birthdays__finishes_and_sends_dm(
    db_session: sessionmaker[Session], calendar: MagicMock, provider: CalendarProvider
) -> None:
    with db_session() as session:
        _add_sync(session, BIRTHDAYS, provider)
        set_birthday(session, USER_ID, 3, 14)
        set_birthday(session, OTHER_USER_ID, 2, 29)
    client = _get_client()

    complete_unfinished_calendar_setups(MagicMock(client=client))

    expected_event_ids = [f"moobb{OTHER_USER_ID}", f"moobb{USER_ID}"]
    assert _get_set_event_ids(calendar) == ([] if provider == FEED else expected_event_ids)
    assert _get_existing_sync(db_session, BIRTHDAYS).setup_finished
    [call] = client.fetch_user.return_value.send.await_args_list
    assert call.args[0].startswith("Your birthday calendar sync has been set up successfully.")
    assert "[Use a different app](https://moobot.example/calendar_setup/" in call.args[0]


@pytest.mark.usefixtures("run_coroutine_threadsafe")
def test_complete_setups__auth_error__does_not_finish_or_send_success(
    db_session: sessionmaker[Session], calendar: MagicMock
) -> None:
    with db_session() as session:
        _add_sync(session, BIRTHDAYS)
    calendar.get_or_create_calendar.side_effect = RefreshError()
    client = _get_client()

    complete_unfinished_calendar_setups(MagicMock(client=client))

    assert _get_sync(db_session, BIRTHDAYS) is None
    [call] = client.fetch_user.return_value.send.await_args_list
    assert "expired or been revoked" in call.args[0]


def test_enable__no_authorization__sends_google_link_and_setup_link(
    db_session: sessionmaker[Session],
) -> None:
    user = _get_user()

    asyncio.run(enable_calendar_sync(user, BIRTHDAYS))

    [message] = user.send.await_args.args
    assert "birthday calendar sync, [authorize access" in message
    assert "(https://auth.example)" in message
    assert "everyone's birthdays" in message
    assert "-# Don't use Google Calendar? [Set up a different app](https://moobot.example/" in (
        message
    )
    assert _get_sync(db_session, BIRTHDAYS) is None


@pytest.mark.parametrize("provider", [GOOGLE, CALDAV])
def test_enable__authorized_for_other_sync__adds_sync_without_dm(
    db_session: sessionmaker[Session], provider: CalendarProvider
) -> None:
    with db_session() as session:
        _add_sync(session, EVENTS, provider)
    user = _get_user()

    asyncio.run(enable_calendar_sync(user, BIRTHDAYS))

    user.send.assert_not_awaited()
    calendar_sync = _get_existing_sync(db_session, BIRTHDAYS)
    assert calendar_sync.provider == provider
    assert not calendar_sync.setup_finished


def test_enable__feed_user__sends_working_feed_link(db_session: sessionmaker[Session]) -> None:
    with db_session() as session:
        _add_sync(session, EVENTS, FEED)
    user = _get_user()

    asyncio.run(enable_calendar_sync(user, BIRTHDAYS))

    [message] = user.send.await_args.args
    token = message.split("https://moobot.example/calendars/")[1].split(".ics")[0]
    with db_session() as session:
        calendar_sync = get_calendar_sync_by_feed_token_hash(session, get_token_hash(token))
        assert calendar_sync is not None
        assert calendar_sync.calendar_type == BIRTHDAYS
        assert calendar_sync.setup_finished


@pytest.mark.usefixtures("events_sync")
def test_enable__already_enabled__sends_already_enabled_dm() -> None:
    user = _get_user()

    asyncio.run(enable_calendar_sync(user, EVENTS))

    [message] = user.send.await_args.args
    assert message.startswith("Hm... calendar sync is already enabled")


@pytest.mark.usefixtures("events_sync")
def test_disable__last_sync__removes_authorization(db_session: sessionmaker[Session]) -> None:
    user = _get_user()

    asyncio.run(disable_calendar_sync(user, EVENTS))

    user.send.assert_awaited_once_with("Your calendar sync has been successfully disabled.")
    with db_session() as session:
        assert get_api_user_by_user_id(session, USER_ID) is None
        assert get_caldav_user(session, USER_ID) is None


def test_disable__other_sync_remains__keeps_authorization(
    db_session: sessionmaker[Session],
) -> None:
    with db_session() as session:
        _add_sync(session, EVENTS)
        _add_sync(session, BIRTHDAYS)

    asyncio.run(disable_calendar_sync(_get_user(), BIRTHDAYS))

    assert _get_sync(db_session, BIRTHDAYS) is None
    assert _get_sync(db_session, EVENTS) is not None
    with db_session() as session:
        assert get_api_user_by_user_id(session, USER_ID) is not None


@pytest.mark.usefixtures("db_session")
@pytest.mark.parametrize(
    ("notify_if_not_enabled", "expected_messages"),
    [
        (False, []),
        (True, ["Hm... birthday calendar sync isn't enabled, so there's nothing to disable."]),
    ],
)
def test_disable__not_enabled__only_notifies_when_asked(
    notify_if_not_enabled: bool, expected_messages: list[str]
) -> None:
    user = _get_user()

    asyncio.run(disable_calendar_sync(user, BIRTHDAYS, notify_if_not_enabled))

    assert [call.args[0] for call in user.send.await_args_list] == expected_messages


def test_set_needs_sync__missing_sync__does_nothing(db_session: sessionmaker[Session]) -> None:
    with db_session() as session:
        set_calendar_sync_needs_sync(session, USER_ID, EVENTS, True)

    assert _get_sync(db_session, EVENTS) is None
