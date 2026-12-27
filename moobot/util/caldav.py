from __future__ import annotations

import logging
import socket
import time
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from ipaddress import ip_address
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import httpx

from moobot.db.models import CalendarType
from moobot.exceptions import (
    CaldavAddressError,
    CaldavConnectionError,
    CaldavError,
    CalendarAuthorizationError,
)
from moobot.settings import get_settings
from moobot.util.calendar_event import CalendarEvent, get_calendar_name, get_ical_event

_logger = logging.getLogger(__name__)
settings = get_settings()

CALDAV_TIMEOUT_SECONDS = 10
CALDAV_RESPONSE_TIMEOUT_SECONDS = 30
CALDAV_RESPONSE_SIZE_LIMIT = 5 * 1024 * 1024
CALDAV_REDIRECT_LIMIT = 5
# stalwart serves this path directly, even where a proxy hides the well-known one
CALDAV_DISCOVERY_PATHS = ["/.well-known/caldav", "/", "/dav/cal/"]

DAV = "{DAV:}"
CALDAV = "{urn:ietf:params:xml:ns:caldav}"
XML_NAMESPACES = 'xmlns="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"'
XML_HEADERS = {"Content-Type": "application/xml; charset=utf-8"}


def get_public_address(host: str, port: int) -> str:
    try:
        addresses = [
            str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        ]
    except (OSError, UnicodeError) as e:
        raise CaldavAddressError(f"Could not resolve {host}") from e
    for address in addresses:
        ip = ip_address(address)
        if not ip.is_global or ip.is_multicast:
            raise CaldavAddressError(f"{host} does not have a public address")
    return addresses[0]


class PublicHostTransport(httpx.HTTPTransport):
    """Connects to the address that was checked, so that DNS can't return another one later."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host in settings.caldav_private_hosts:
            return super().handle_request(request)
        address = get_public_address(host, request.url.port or 443)
        return super().handle_request(
            httpx.Request(
                request.method,
                request.url.copy_with(host=address),
                headers=request.headers,
                stream=request.stream,
                extensions={**request.extensions, "sni_hostname": host},
            )
        )


@dataclass(frozen=True)
class CaldavResponse:
    status: int
    url: str
    content: bytes


def get_server_url(address: str) -> str:
    address = address.strip()
    return get_url("", address if "://" in address else f"https://{address}")


def get_url(base_url: str, href: str) -> str:
    try:
        url = urljoin(base_url, href)
        urlsplit(url)
        parsed_url = httpx.URL(url)
    except (httpx.InvalidURL, ValueError) as e:
        raise CaldavAddressError("Invalid CalDAV URL") from e
    if parsed_url.scheme != "https" or not parsed_url.host or parsed_url.userinfo:
        raise CaldavAddressError("CalDAV URLs must use https and can't include a login")
    return url


def _get_properties(response: CaldavResponse) -> Iterator[tuple[str, ElementTree.Element]]:
    try:
        multistatus = ElementTree.fromstring(response.content)
    except ElementTree.ParseError as e:
        raise CaldavError(f"Invalid XML from {response.url}") from e
    for dav_response in multistatus.iter(f"{DAV}response"):
        href = dav_response.findtext(f"{DAV}href", "").strip()
        for propstat in dav_response.iter(f"{DAV}propstat"):
            if " 200" in propstat.findtext(f"{DAV}status", ""):
                for prop in propstat.iter(f"{DAV}prop"):
                    yield href, prop


def _get_property_url(response: CaldavResponse, name: str) -> str | None:
    for _, prop in _get_properties(response):
        if href := prop.findtext(f"{name}/{DAV}href"):
            return get_url(response.url, href.strip())
    return None


class CaldavClient:
    def __init__(self, calendar_home_url: str, username: str, password: str) -> None:
        self.calendar_home_url = calendar_home_url
        self.client = httpx.Client(
            auth=httpx.BasicAuth(username, password),
            transport=PublicHostTransport(),
            timeout=CALDAV_TIMEOUT_SECONDS,
            headers={"User-Agent": "moobot"},
        )

    def close(self) -> None:
        self.client.close()

    def _send(
        self,
        method: str,
        url: str,
        content: str | bytes = "",
        headers: dict[str, str] | None = None,
    ) -> tuple[CaldavResponse, str | None]:
        deadline = time.monotonic() + CALDAV_RESPONSE_TIMEOUT_SECONDS
        try:
            with self.client.stream(method, url, content=content, headers=headers) as response:
                body = b""
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > CALDAV_RESPONSE_SIZE_LIMIT or time.monotonic() > deadline:
                        raise CaldavConnectionError(f"Response from {url} is too large or slow")
        except httpx.HTTPError as e:
            raise CaldavConnectionError(f"Could not connect to {url}") from e
        if response.status_code == 401:
            raise CalendarAuthorizationError(f"Login rejected by {url}")
        location = response.headers.get("Location") if response.is_redirect else None
        return CaldavResponse(response.status_code, url, body), location

    def _request(
        self,
        method: str,
        url: str,
        expected_statuses: Collection[int],
        content: str | bytes = "",
        headers: dict[str, str] | None = None,
    ) -> CaldavResponse:
        for _ in range(CALDAV_REDIRECT_LIMIT):
            response, location = self._send(method, url, content, headers)
            if location is None:
                break
            url = get_url(url, location)
        if response.status not in expected_statuses:
            raise CaldavError(f"Unexpected status {response.status} for {method} {url}")
        return response

    def _get_properties(
        self, url: str, properties: str, depth: int = 0, expected_statuses: Collection[int] = (207,)
    ) -> CaldavResponse:
        return self._request(
            "PROPFIND",
            url,
            expected_statuses,
            f"<propfind {XML_NAMESPACES}><prop>{properties}</prop></propfind>",
            {**XML_HEADERS, "Depth": str(depth)},
        )

    def _get_calendar_home_url(self, url: str) -> str | None:
        response = self._get_properties(url, "<current-user-principal/><c:calendar-home-set/>")
        if home_url := _get_property_url(response, f"{CALDAV}calendar-home-set"):
            return home_url
        principal_url = _get_property_url(response, f"{DAV}current-user-principal")
        if principal_url is None:
            return None
        response = self._get_properties(principal_url, "<c:calendar-home-set/>")
        return _get_property_url(response, f"{CALDAV}calendar-home-set")

    def set_calendar_home_url(self, server_url: str) -> None:
        discovery_urls = [urljoin(server_url, path) for path in CALDAV_DISCOVERY_PATHS]
        if urlsplit(server_url).path not in ("", "/"):
            discovery_urls.insert(0, server_url)
        for url in discovery_urls:
            try:
                home_url = self._get_calendar_home_url(url)
            except CaldavAddressError, CaldavConnectionError:
                raise
            except CaldavError as e:
                _logger.debug(f"No CalDAV server at {url}: {e}")
                continue
            if home_url is not None:
                self.calendar_home_url = home_url
                return
        raise CaldavError(f"Could not find a CalDAV server at {server_url}")

    def get_or_create_calendar(self, calendar_type: CalendarType) -> str:
        calendar_url = f"{self.calendar_home_url.rstrip('/')}/moobot-{calendar_type.value}/"
        response = self._get_properties(
            calendar_url, "<resourcetype/>", expected_statuses={207, 404}
        )
        if response.status == 404:
            self._request(
                "MKCALENDAR",
                calendar_url,
                {201},
                f"<c:mkcalendar {XML_NAMESPACES}><set><prop>"
                f"<displayname>{escape(get_calendar_name(calendar_type))}</displayname>"
                "</prop></set></c:mkcalendar>",
                XML_HEADERS,
            )
        return calendar_url

    def get_event_ids(self, calendar_id: str) -> list[str]:
        response = self._get_properties(calendar_id, "<getetag/>", depth=1)
        file_names = [
            unquote(urlsplit(href).path).rsplit("/", 1)[-1] for href, _ in _get_properties(response)
        ]
        return [name.removesuffix(".ics") for name in file_names if name.endswith(".ics")]

    def set_event(self, calendar_id: str, event: CalendarEvent) -> None:
        self._request(
            "PUT",
            f"{calendar_id}{event.id}.ics",
            {200, 201, 204},
            get_ical_event(event),
            {"Content-Type": "text/calendar; charset=utf-8"},
        )

    def delete_event(self, calendar_id: str, event_id: str) -> None:
        self._request("DELETE", f"{calendar_id}{event_id}.ics", {200, 204, 404})
