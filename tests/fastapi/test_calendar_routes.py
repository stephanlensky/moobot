import logging
import re
from collections.abc import Generator
from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from moobot.db.crud.birthdays import set_birthday
from moobot.db.crud.caldav import get_caldav_user
from moobot.db.crud.calendar_sync import (
    add_calendar_sync,
    delete_calendar_sync,
    get_user_calendar_syncs,
)
from moobot.db.crud.google import create_auth_session, get_api_user_by_user_id, set_api_user
from moobot.db.models import (
    CalendarProvider,
    CalendarSetupSession,
    CalendarType,
    MoobloomEvent,
    MoobloomEventRSVP,
)
from moobot.db.session import get_session
from moobot.exceptions import (
    CaldavAddressError,
    CaldavConnectionError,
    CaldavError,
    CalendarAuthorizationError,
)
from moobot.fastapi.access_log import redact_tokens
from moobot.fastapi.app import app
from moobot.util.calendar_links import create_calendar_setup_url
from moobot.util.encryption import decrypt

USER_ID = 1234
BASE_URL = "https://moobot.example"
EVENTS = CalendarType.EVENTS
BIRTHDAYS = CalendarType.BIRTHDAYS
GOOGLE = CalendarProvider.GOOGLE
CALDAV = CalendarProvider.CALDAV
FEED = CalendarProvider.FEED
FEED_URL_PATTERN = re.compile(rf'data-copy="({BASE_URL}/calendars/[\w-]+\.ics)"')
CALDAV_FORM = {"address": "dav.example", "username": " alice ", "password": "hunter2"}


@pytest.fixture
def db_session(
    test_db_session: sessionmaker[Session], mocker: MockerFixture
) -> sessionmaker[Session]:
    mocker.patch("moobot.util.calendar_links.Session", test_db_session)
    mocker.patch("moobot.util.google.Session", test_db_session)
    return test_db_session


@pytest.fixture
def web(db_session: sessionmaker[Session]) -> Generator[TestClient]:
    def get_test_session() -> Generator[Session]:
        with db_session() as session:
            yield session

    app.dependency_overrides[get_session] = get_test_session
    yield TestClient(app, base_url=BASE_URL, follow_redirects=False)
    app.dependency_overrides.clear()


@pytest.fixture
def caldav_client(mocker: MockerFixture) -> MagicMock:
    client: MagicMock = mocker.patch(
        "moobot.fastapi.routers.calendar_setup.CaldavClient"
    ).return_value
    client.calendar_home_url = "https://dav.example/home/"
    return client


def _get_syncs(db_session: sessionmaker[Session]) -> dict[str, str]:
    with db_session() as session:
        return {s.calendar_type: s.provider for s in get_user_calendar_syncs(session, USER_ID)}


def _add_google_syncs(db_session: sessionmaker[Session]) -> None:
    with db_session() as session:
        set_api_user(session, USER_ID, "token", "refresh", "https://token.example", "scope")
        for calendar_type in CalendarType:
            add_calendar_sync(session, USER_ID, calendar_type, GOOGLE, setup_finished=True)


def _create_feed(web: TestClient, calendar_type: CalendarType = EVENTS) -> list[str]:
    response = web.post(f"{create_calendar_setup_url(USER_ID, calendar_type)}/feed")
    assert response.status_code == 200
    return FEED_URL_PATTERN.findall(response.text)


def _add_event(
    session: Session, event_id: int, attendance_type: str, deleted: bool = False
) -> None:
    day = date(2026, 1, 1)
    session.add_all(
        [
            MoobloomEvent(
                id=event_id,
                name=f"event {event_id}",
                start_date=day,
                end_date=day,
                deleted=deleted,
            ),
            MoobloomEventRSVP(
                user_id=str(USER_ID), event_id=event_id, attendance_type=attendance_type
            ),
        ]
    )


def test_setup_page__opening_it__changes_nothing(
    web: TestClient, db_session: sessionmaker[Session]
) -> None:
    response = web.get(create_calendar_setup_url(USER_ID, EVENTS))

    assert response.status_code == 200
    assert "Add Moobloom events to your calendar" in response.text
    assert "Advanced: connect a CalDAV server" in response.text
    assert "You already have a link" not in response.text
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert _get_syncs(db_session) == {}


def test_setup_page__no_encryption_key__hides_and_rejects_caldav(
    web: TestClient, mocker: MockerFixture, caldav_client: MagicMock
) -> None:
    mocker.patch("moobot.fastapi.routers.calendar_setup.settings.caldav_encryption_key", None)
    url = create_calendar_setup_url(USER_ID, EVENTS)

    assert "CalDAV" not in web.get(url).text
    assert web.post(f"{url}/caldav", data=CALDAV_FORM).status_code == 404
    caldav_client.set_calendar_home_url.assert_not_called()


@pytest.mark.parametrize("path", ["/feed", "/caldav"])
def test_setup__reloading_submitted_form__redirects_to_setup_page(
    web: TestClient, db_session: sessionmaker[Session], path: str
) -> None:
    url = create_calendar_setup_url(USER_ID, EVENTS)

    response = web.get(url + path)

    assert response.status_code == 303
    assert BASE_URL + response.headers["Location"] == url
    assert _get_syncs(db_session) == {}


def test_connected_page__unknown_token__shows_expired_page(web: TestClient) -> None:
    response = web.get("/calendar_setup/unknown/connected")

    assert response.status_code == 404
    assert "This link has expired" in response.text


@pytest.mark.parametrize("path", ["", "/feed", "/google", "/caldav"])
@pytest.mark.parametrize("is_expired", [False, True])
def test_setup__unknown_or_expired_token__shows_expired_page(
    web: TestClient, db_session: sessionmaker[Session], path: str, is_expired: bool
) -> None:
    url = f"{BASE_URL}/calendar_setup/unknown"
    if is_expired:
        url = create_calendar_setup_url(USER_ID, EVENTS)
        with db_session() as session:
            setup_session = session.query(CalendarSetupSession).one()
            setup_session.expires_at -= timedelta(hours=24)
            session.commit()

    response = web.post(url + path, data=CALDAV_FORM) if path else web.get(url)

    assert response.status_code == 404
    assert "This link has expired" in response.text
    assert _get_syncs(db_session) == {}


def test_feed__contains_only_attended_events(
    web: TestClient, db_session: sessionmaker[Session]
) -> None:
    with db_session() as session:
        _add_event(session, 1, "attending")
        _add_event(session, 2, "maybe")
        _add_event(session, 3, "no")
        _add_event(session, 4, "attending", deleted=True)
        session.commit()
    [url] = _create_feed(web)

    response = web.get(url)

    assert response.headers["Content-Type"] == "text/calendar; charset=utf-8"
    assert re.findall(r"UID:(\w+)@moobot", response.text) == ["moob1", "moob2"]


@pytest.mark.parametrize("prefix", ["", "W/"])
def test_feed__etag__only_matches_until_feed_changes(
    web: TestClient, db_session: sessionmaker[Session], prefix: str
) -> None:
    [url] = _create_feed(web, BIRTHDAYS)
    headers = {"If-None-Match": prefix + web.get(url).headers["ETag"]}

    assert web.get(url, headers=headers).status_code == 304
    with db_session() as session:
        set_birthday(session, USER_ID, 3, 14)
    assert web.get(url, headers=headers).status_code == 200


def test_feed__disabled__stops_working(web: TestClient, db_session: sessionmaker[Session]) -> None:
    [url] = _create_feed(web)
    assert web.get(url).status_code == 200

    with db_session() as session:
        delete_calendar_sync(session, USER_ID, EVENTS)

    assert web.get(url).status_code == 404


def test_create_feed__again__only_replaces_that_link(web: TestClient) -> None:
    [events_url] = _create_feed(web, EVENTS)
    [birthdays_url] = _create_feed(web, BIRTHDAYS)
    assert "You already have a link" in web.get(create_calendar_setup_url(USER_ID, EVENTS)).text
    [new_events_url] = _create_feed(web, EVENTS)

    assert [web.get(url).status_code for url in (events_url, birthdays_url, new_events_url)] == [
        404,
        200,
        200,
    ]


def test_create_feed__google_user__moves_both_syncs(
    web: TestClient, db_session: sessionmaker[Session]
) -> None:
    _add_google_syncs(db_session)

    assert len(_create_feed(web)) == 2

    assert _get_syncs(db_session) == {EVENTS: FEED, BIRTHDAYS: FEED}
    with db_session() as session:
        assert get_api_user_by_user_id(session, USER_ID) is None


def test_connect_caldav__google_user__moves_both_syncs_and_encrypts_password(
    web: TestClient, db_session: sessionmaker[Session], caldav_client: MagicMock
) -> None:
    _add_google_syncs(db_session)

    url = create_calendar_setup_url(USER_ID, EVENTS)

    response = web.post(f"{url}/caldav", data=CALDAV_FORM)

    assert response.status_code == 303
    assert BASE_URL + response.headers["Location"] == f"{url}/connected"
    assert "Connected!" in web.get(response.headers["Location"]).text
    caldav_client.set_calendar_home_url.assert_called_once_with("https://dav.example")
    caldav_client.get_or_create_calendar.assert_called_once_with(EVENTS)
    assert _get_syncs(db_session) == {EVENTS: CALDAV, BIRTHDAYS: CALDAV}
    with db_session() as session:
        assert get_api_user_by_user_id(session, USER_ID) is None
        assert not any(s.setup_finished for s in get_user_calendar_syncs(session, USER_ID))
        caldav_user = get_caldav_user(session, USER_ID)
        assert caldav_user is not None
        assert caldav_user.username == "alice"
        assert "hunter2" not in caldav_user.encrypted_password
        assert decrypt(caldav_user.encrypted_password) == "hunter2"


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (CalendarAuthorizationError(), "username or password"),
        (CaldavAddressError(), "address can&#39;t be used"),
        (CaldavConnectionError(), "connect to that server"),
        (CaldavError(), "find or create a calendar"),
    ],
)
def test_connect_caldav__error__shows_it_and_keeps_existing_sync(
    web: TestClient,
    db_session: sessionmaker[Session],
    caldav_client: MagicMock,
    error: Exception,
    message: str,
) -> None:
    _add_google_syncs(db_session)
    caldav_client.set_calendar_home_url.side_effect = error

    response = web.post(f"{create_calendar_setup_url(USER_ID, EVENTS)}/caldav", data=CALDAV_FORM)

    assert message in response.text
    assert 'value="dav.example"' in response.text
    assert "hunter2" not in response.text
    assert _get_syncs(db_session) == {EVENTS: GOOGLE, BIRTHDAYS: GOOGLE}


def test_connect_google__redirects_to_authorization(web: TestClient) -> None:
    response = web.post(f"{create_calendar_setup_url(USER_ID, EVENTS)}/google")

    assert response.status_code == 303
    assert response.headers["Location"].startswith("https://accounts.google.com/")


def test_google_oauth__feed_user__moves_both_syncs(
    web: TestClient, db_session: sessionmaker[Session], mocker: MockerFixture
) -> None:
    with db_session() as session:
        add_calendar_sync(session, USER_ID, BIRTHDAYS, FEED, feed_token_hash="hash")
        create_auth_session(session, "state", "verifier", USER_ID, EVENTS)
    mocker.patch(
        "moobot.fastapi.routers.google_oauth.fetch_credentials",
        return_value=MagicMock(
            token="token", refresh_token="refresh", token_uri="https://t.example", scopes="scope"
        ),
    )

    response = web.get("/google_oauth/auth", params={"code": "code", "state": "state"})

    assert "Success" in response.text
    assert _get_syncs(db_session) == {EVENTS: GOOGLE, BIRTHDAYS: GOOGLE}


@pytest.mark.parametrize(
    ("path", "expected_path"),
    [
        ("/calendars/secret-token.ics", "/calendars/[redacted].ics"),
        ("/calendar_setup/secret/feed", "/calendar_setup/[redacted]/feed"),
        ("/health", "/health"),
    ],
)
def test_redact_tokens(path: str, expected_path: str) -> None:
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, "%s %s %d", ("GET", path, 200), None
    )

    redact_tokens(record)

    assert record.getMessage() == f"GET {expected_path} 200"
