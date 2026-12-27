import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from moobot.db.crud.caldav import set_caldav_user
from moobot.db.crud.calendar_sync import (
    get_calendar_setup_session,
    get_calendar_sync,
    set_calendar_provider,
)
from moobot.db.models import CalendarProvider, CalendarSetupSession, CalendarType
from moobot.db.session import get_session
from moobot.exceptions import (
    CaldavAddressError,
    CaldavConnectionError,
    CaldavError,
    CalendarAuthorizationError,
)
from moobot.settings import get_settings
from moobot.util.caldav import CaldavClient, get_server_url
from moobot.util.calendar_links import (
    create_token,
    get_calendar_feed_url,
    get_token_hash,
    utc_now,
)
from moobot.util.encryption import encrypt
from moobot.util.google import get_google_auth_url

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/calendar_setup")
templates = Jinja2Templates(directory="templates")
settings = get_settings()

CALENDAR_TITLES = {
    CalendarType.EVENTS: "Moobloom events",
    CalendarType.BIRTHDAYS: "Moobloom birthdays",
}
PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
}


def get_setup_session(
    token: str, session: Annotated[Session, Depends(get_session)]
) -> CalendarSetupSession | None:
    return get_calendar_setup_session(session, get_token_hash(token), utc_now())


SetupSession = Annotated[CalendarSetupSession | None, Depends(get_setup_session)]


def get_page(
    request: Request, template: str, context: dict[str, Any], status_code: int = 200
) -> HTMLResponse:
    return templates.TemplateResponse(
        request, template, context, status_code=status_code, headers=PAGE_HEADERS
    )


def get_expired_page(request: Request) -> HTMLResponse:
    return get_page(request, "calendar_setup_expired.html", {}, status_code=404)


def get_setup_path(request: Request) -> str:
    return f"/calendar_setup/{request.path_params['token']}"


def get_redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303, headers=PAGE_HEADERS)


def get_setup_page(
    request: Request,
    session: Session,
    setup_session: CalendarSetupSession,
    context: dict[str, Any] | None = None,
) -> HTMLResponse:
    calendar_type = CalendarType(setup_session.calendar_type)
    calendar_sync = get_calendar_sync(session, int(setup_session.user_id), calendar_type)
    return get_page(
        request,
        "calendar_setup.html",
        {
            "title": CALENDAR_TITLES[calendar_type],
            "setup_path": get_setup_path(request),
            "has_feed": calendar_sync is not None
            and calendar_sync.provider == CalendarProvider.FEED,
            "is_caldav_enabled": settings.caldav_encryption_key is not None,
            **(context or {}),
        },
    )


@router.get("/{token}")
def get_calendar_setup(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    setup_session: SetupSession,
) -> HTMLResponse:
    if setup_session is None:
        return get_expired_page(request)
    return get_setup_page(request, session, setup_session)


@router.get("/{token}/feed")
@router.get("/{token}/caldav")
def get_calendar_setup_redirect(request: Request) -> RedirectResponse:
    return get_redirect(get_setup_path(request))


@router.get("/{token}/connected")
def get_calendar_connected(request: Request, setup_session: SetupSession) -> HTMLResponse:
    if setup_session is None:
        return get_expired_page(request)
    return get_page(request, "calendar_connected.html", {})


@router.post("/{token}/feed")
def create_calendar_feed(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    setup_session: SetupSession,
) -> HTMLResponse:
    if setup_session is None:
        return get_expired_page(request)

    feeds = []
    for calendar_sync in set_calendar_provider(
        session,
        int(setup_session.user_id),
        CalendarType(setup_session.calendar_type),
        CalendarProvider.FEED,
    ):
        feed_token = create_token()
        calendar_sync.feed_token_hash = get_token_hash(feed_token)
        url = get_calendar_feed_url(feed_token)
        feeds.append(
            {
                "title": CALENDAR_TITLES[CalendarType(calendar_sync.calendar_type)],
                "url": url,
                "app_url": url.replace("https://", "webcal://", 1),
            }
        )
    session.commit()
    return get_page(request, "calendar_feed.html", {"feeds": feeds})


@router.post("/{token}/google")
def connect_google(request: Request, setup_session: SetupSession) -> Response:
    if setup_session is None:
        return get_expired_page(request)
    auth_url = get_google_auth_url(
        int(setup_session.user_id), CalendarType(setup_session.calendar_type)
    )
    return get_redirect(auth_url)


def get_calendar_home_url(
    address: str, username: str, password: str, calendar_type: CalendarType
) -> str:
    caldav_client = CaldavClient("", username, password)
    try:
        caldav_client.set_calendar_home_url(get_server_url(address))
        caldav_client.get_or_create_calendar(calendar_type)
        return caldav_client.calendar_home_url
    finally:
        caldav_client.close()


def get_caldav_error_message(error: Exception) -> str:
    if isinstance(error, CalendarAuthorizationError):
        return "That username or password didn't work."
    if isinstance(error, CaldavAddressError):
        return "That address can't be used. It has to be a public https address."
    if isinstance(error, CaldavConnectionError):
        return "Couldn't connect to that server. Check the address and try again."
    return "Couldn't find or create a calendar on that server. Check the address and try again."


@router.post("/{token}/caldav")
def connect_caldav(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    setup_session: SetupSession,
    address: Annotated[str, Form()],
    username: Annotated[str, Form()],
    password: Annotated[str, Form()],
) -> Response:
    if setup_session is None or settings.caldav_encryption_key is None:
        return get_expired_page(request)

    user_id = int(setup_session.user_id)
    calendar_type = CalendarType(setup_session.calendar_type)
    username = username.strip()
    try:
        calendar_home_url = get_calendar_home_url(address, username, password, calendar_type)
    except (CaldavError, CalendarAuthorizationError) as e:
        _logger.info(f"Failed to connect CalDAV server for user {user_id}: {e}")
        return get_setup_page(
            request,
            session,
            setup_session,
            {
                "caldav_error": get_caldav_error_message(e),
                "address": address,
                "username": username,
            },
        )

    set_caldav_user(session, user_id, calendar_home_url, username, encrypt(password), commit=False)
    set_calendar_provider(session, user_id, calendar_type, CalendarProvider.CALDAV)
    session.commit()
    return get_redirect(f"{get_setup_path(request)}/connected")
