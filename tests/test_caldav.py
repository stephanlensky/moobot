from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import httpx
import pytest
from pytest_mock import MockerFixture

from moobot.db.models import CalendarType
from moobot.exceptions import (
    CaldavAddressError,
    CaldavConnectionError,
    CaldavError,
    CalendarAuthorizationError,
)
from moobot.util.caldav import (
    CaldavClient,
    PublicHostTransport,
    get_public_address,
    get_server_url,
)
from moobot.util.calendar_event import CalendarEvent

HOME_URL = "https://dav.example/dav/cal/alice/"
CALENDAR_URL = f"{HOME_URL}moobot-events/"

Handler = Callable[[httpx.Request], httpx.Response]


def _get_multistatus(*responses: tuple[str, str]) -> httpx.Response:
    body = "".join(
        f"<D:response><D:href>{href}</D:href><D:propstat><D:prop>{prop}</D:prop>"
        "<D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>"
        for href, prop in responses
    )
    return httpx.Response(
        207,
        text=f'<D:multistatus xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">{body}'
        "</D:multistatus>",
    )


def _get_client(handler: Handler, home_url: str = HOME_URL) -> CaldavClient:
    client = CaldavClient(home_url, "alice", "password")
    client.client = httpx.Client(
        auth=httpx.BasicAuth("alice", "password"), transport=httpx.MockTransport(handler)
    )
    return client


def _mock_addresses(mocker: MockerFixture, *addresses: str) -> None:
    mocker.patch(
        "moobot.util.caldav.socket.getaddrinfo",
        return_value=[(0, 0, 0, "", (address, 443)) for address in addresses],
    )


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "192.168.1.183",
        "169.254.169.254",
        "100.64.0.1",
        "224.0.0.1",
        "::1",
        "fd00::1",
        "::ffff:10.0.0.1",
    ],
)
def test_get_public_address__any_private_address__raises(
    mocker: MockerFixture, address: str
) -> None:
    _mock_addresses(mocker, "8.8.8.8", address)

    with pytest.raises(CaldavAddressError):
        get_public_address("dav.example", 443)


def _send_with_transport(mocker: MockerFixture) -> httpx.Request:
    handle_request = mocker.patch.object(
        httpx.HTTPTransport, "handle_request", return_value=httpx.Response(200)
    )
    with httpx.Client(transport=PublicHostTransport()) as client:
        client.get("https://dav.example/path")
    request: httpx.Request = handle_request.call_args.args[0]
    return request


def test_transport__connects_to_checked_address_as_original_host(mocker: MockerFixture) -> None:
    _mock_addresses(mocker, "8.8.8.8")

    request = _send_with_transport(mocker)

    assert request.url == "https://8.8.8.8/path"
    assert request.headers["Host"] == "dav.example"
    assert request.extensions["sni_hostname"] == "dav.example"


def test_transport__private_host_setting__allows_private_address(mocker: MockerFixture) -> None:
    mocker.patch("moobot.util.caldav.settings.caldav_private_hosts", ["dav.example"])
    _mock_addresses(mocker, "192.168.1.183")

    assert _send_with_transport(mocker).url == "https://dav.example/path"


@pytest.mark.parametrize(
    ("address", "expected_url"),
    [
        (" dav.example ", "https://dav.example"),
        ("https://dav.example/dav/", "https://dav.example/dav/"),
    ],
)
def test_get_server_url__valid(address: str, expected_url: str) -> None:
    assert get_server_url(address) == expected_url


@pytest.mark.parametrize(
    "address",
    ["", "http://dav.example", "file:///etc/passwd", "https://a:b@dav.example", "https://["],
)
def test_get_server_url__invalid__raises(address: str) -> None:
    with pytest.raises(CaldavAddressError):
        get_server_url(address)


def test_set_calendar_home_url__follows_redirect_and_principal() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/caldav":
            return httpx.Response(307, headers={"Location": "/dav"})
        if request.url.path == "/dav":
            return _get_multistatus(
                (
                    "/dav",
                    "<D:current-user-principal><D:href>/alice/</D:href></D:current-user-principal>",
                )
            )
        assert request.url.path == "/alice/"
        return _get_multistatus(
            (
                "/alice/",
                (
                    "<C:calendar-home-set><D:href>https://p1.dav.example/home/</D:href>"
                    "</C:calendar-home-set>"
                ),
            )
        )

    client = _get_client(handler, "")
    client.set_calendar_home_url("https://dav.example")

    assert client.calendar_home_url == "https://p1.dav.example/home/"


def test_set_calendar_home_url__well_known_hidden__uses_stalwart_path() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/dav/cal/":
            return httpx.Response(403)
        return _get_multistatus(
            (
                "/dav/cal/",
                "<C:calendar-home-set><D:href>/dav/cal/alice/</D:href></C:calendar-home-set>",
            )
        )

    client = _get_client(handler, "")
    client.set_calendar_home_url("https://dav.example")

    assert client.calendar_home_url == HOME_URL


def _raise_connect_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("refused")


@pytest.mark.parametrize(
    ("handler", "expected_error"),
    [
        (lambda request: httpx.Response(401), CalendarAuthorizationError),
        (lambda request: httpx.Response(207, text="<html>"), CaldavError),
        (lambda request: httpx.Response(200, text="hello"), CaldavError),
        (
            lambda request: httpx.Response(302, headers={"Location": "http://dav.example/"}),
            CaldavAddressError,
        ),
        (lambda request: httpx.Response(302, headers={"Location": "/loop"}), CaldavError),
        (_raise_connect_error, CaldavConnectionError),
    ],
)
def test_set_calendar_home_url__errors(handler: Handler, expected_error: type[Exception]) -> None:
    with pytest.raises(expected_error):
        _get_client(handler, "").set_calendar_home_url("https://dav.example")


@pytest.mark.parametrize(
    ("status", "expected_methods"), [(207, ["PROPFIND"]), (404, ["PROPFIND", "MKCALENDAR"])]
)
def test_get_or_create_calendar__only_creates_missing_calendar(
    status: int, expected_methods: list[str]
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status if request.method == "PROPFIND" else 201)

    assert _get_client(handler).get_or_create_calendar(CalendarType.EVENTS) == CALENDAR_URL
    assert [request.method for request in requests] == expected_methods
    assert {str(request.url) for request in requests} == {CALENDAR_URL}


def test_get_event_ids__returns_ical_file_names() -> None:
    path = "/dav/cal/alice/moobot-events/"
    client = _get_client(
        lambda request: _get_multistatus(
            (path, "<D:getetag/>"),
            (f"{path}moob1.ics", "<D:getetag>1</D:getetag>"),
            (f"{path}my%20event.ics", "<D:getetag>2</D:getetag>"),
        )
    )

    assert client.get_event_ids(CALENDAR_URL) == ["moob1", "my event"]


@pytest.mark.parametrize(
    ("method", "status", "is_error"),
    [
        ("set", 201, False),
        ("set", 204, False),
        ("set", 507, True),
        ("delete", 204, False),
        ("delete", 404, False),
        ("delete", 500, True),
    ],
)
def test_set_and_delete_event(method: str, status: int, is_error: bool) -> None:
    requests: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, str(request.url)))
        return httpx.Response(status)

    client = _get_client(handler)

    def update() -> None:
        if method == "set":
            event = CalendarEvent(
                "moob1",
                "event",
                date(2026, 1, 1),
                date(2026, 1, 2),
                datetime.fromisoformat("2026-01-01T00:00"),
            )
            client.set_event(CALENDAR_URL, event)
        else:
            client.delete_event(CALENDAR_URL, "moob1")

    if is_error:
        with pytest.raises(CaldavError):
            update()
    else:
        update()
    assert requests == [("PUT" if method == "set" else "DELETE", f"{CALENDAR_URL}moob1.ics")]
