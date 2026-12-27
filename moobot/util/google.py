from __future__ import annotations

import logging
from datetime import date, datetime
from typing import TYPE_CHECKING

import google_auth_oauthlib.flow
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from moobot.db.crud.google import create_auth_session, get_calendar_id, set_calendar_id
from moobot.db.models import CalendarType, GoogleApiUser
from moobot.db.session import Session
from moobot.settings import get_settings
from moobot.util.calendar_event import CalendarEvent, get_calendar_name

if TYPE_CHECKING:
    from googleapiclient._apis.calendar.v3.resources import (  # type: ignore
        CalendarResource,
        EventsHttpRequest,
    )
    from googleapiclient._apis.calendar.v3.schemas import (  # type: ignore
        Calendar,
        Event,
        EventDateTime,
    )

_logger = logging.getLogger(__name__)
settings = get_settings()

CLIENT_CONFIG = {
    "web": {
        "client_id": settings.google_client_id,
        "project_id": settings.google_project_id,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
        "client_secret": settings.google_client_secret,
    }
}

SCOPES = ["https://www.googleapis.com/auth/calendar.app.created"]


def _get_flow(code_verifier: str | None = None) -> google_auth_oauthlib.flow.Flow:
    flow = google_auth_oauthlib.flow.Flow.from_client_config(
        CLIENT_CONFIG, SCOPES, code_verifier=code_verifier
    )
    flow.redirect_uri = f"{settings.google_redirect_uri_host}/google_oauth/auth"

    return flow


def get_google_auth_url(user_id: int, calendar_type: CalendarType) -> str:
    flow = _get_flow()
    authorization_url, state = flow.authorization_url(
        # Enable offline access so that you can refresh an access token without
        # re-prompting the user for permission. Recommended for web server apps.
        access_type="offline",
        approval_prompt="force",
        # Enable incremental authorization. Recommended as a best practice.
        include_granted_scopes="true",
    )
    with Session() as session:
        create_auth_session(session, state, flow.code_verifier, user_id, calendar_type)

    return authorization_url


def fetch_credentials(code: str, code_verifier: str) -> Credentials:
    flow = _get_flow(code_verifier)
    flow.fetch_token(code=code)

    return flow.credentials


def get_calendar_service(user: GoogleApiUser) -> CalendarResource:
    credentials = Credentials(
        token=user.token,
        refresh_token=user.refresh_token,
        token_uri=user.token_uri,
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
    )
    service = build("calendar", "v3", credentials=credentials)

    return service


def calendar_exists(service: CalendarResource, calendar_id: str) -> bool:
    try:
        service.calendars().get(calendarId=calendar_id).execute()
    except HttpError as e:
        if e.status_code not in (403, 404):
            raise
        return False
    return True


def create_calendar(service: CalendarResource, calendar_type: CalendarType) -> str:
    calendar: Calendar = {"summary": get_calendar_name(calendar_type)}
    created_calendar = service.calendars().insert(body=calendar).execute()
    return created_calendar["id"]


def _get_gcalendar_time(value: date | datetime) -> EventDateTime:
    if isinstance(value, datetime):
        return {"dateTime": value.isoformat(), "timeZone": settings.tz}
    return {"date": value.isoformat()}


def build_gcalendar_event(event: CalendarEvent) -> Event:
    gcalendar_event: Event = {
        "id": event.id,
        "summary": event.name,
        "start": _get_gcalendar_time(event.start),
        "end": _get_gcalendar_time(event.end),
        "transparency": "opaque" if event.is_busy else "transparent",
        "status": "tentative" if event.is_tentative else "confirmed",
    }
    if event.location is not None:
        gcalendar_event["location"] = event.location
    if event.description is not None:
        gcalendar_event["description"] = event.description
    if event.recurrence is not None:
        gcalendar_event["recurrence"] = [f"RRULE:{event.recurrence}"]

    _logger.debug(f"Built Google Calendar event: {gcalendar_event}")
    return gcalendar_event


def get_gcalendar_event(
    service: CalendarResource, calendar_id: str, gcalendar_event_id: str
) -> Event | None:
    try:
        return service.events().get(calendarId=calendar_id, eventId=gcalendar_event_id).execute()
    except HttpError as e:
        if e.status_code != 404:
            raise
        return None


def set_gcalendar_event(
    service: CalendarResource, calendar_id: str, gcalendar_event: Event
) -> None:
    gcalendar_event_id = gcalendar_event["id"]
    summary = gcalendar_event["summary"]
    existing_event = get_gcalendar_event(service, calendar_id, gcalendar_event_id)
    if existing_event is not None:
        _logger.debug(f"Updating existing Google Calendar event {summary}")
        existing_event.update(gcalendar_event)
        service.events().update(
            calendarId=calendar_id, eventId=gcalendar_event_id, body=existing_event
        ).execute()
        _logger.debug(f"Done updating existing Google Calendar event {summary}")
        return

    _logger.debug(f"Creating new Google Calendar event {summary}")
    try:
        service.events().insert(calendarId=calendar_id, body=gcalendar_event).execute()
        _logger.debug(f"Done creating new Google Calendar event {summary}")
    except HttpError as e:
        if e.status_code != 404:
            raise
        _logger.warning(f"Error creating Google Calendar event {summary}: Calendar does not exist")


def cancel_gcalendar_event(
    service: CalendarResource, calendar_id: str, gcalendar_event_id: str
) -> None:
    existing_event = get_gcalendar_event(service, calendar_id, gcalendar_event_id)
    if existing_event is None or existing_event.get("status") == "cancelled":
        return
    # deleted event ids stay reserved by google, so cancel instead of deleting
    existing_event["status"] = "cancelled"
    service.events().update(
        calendarId=calendar_id, eventId=gcalendar_event_id, body=existing_event
    ).execute()
    _logger.debug(f"Cancelled Google Calendar event {gcalendar_event_id}")


def get_gcalendar_event_ids(service: CalendarResource, calendar_id: str) -> list[str]:
    gcalendar_event_ids: list[str] = []
    request: EventsHttpRequest | None = service.events().list(calendarId=calendar_id)
    while request is not None:
        response = request.execute()
        gcalendar_event_ids.extend(event["id"] for event in response.get("items", []))
        request = service.events().list_next(request, response)
    return gcalendar_event_ids


class GoogleCalendarClient:
    def __init__(self, user: GoogleApiUser) -> None:
        self.user_id = int(user.user_id)
        self.service = get_calendar_service(user)

    def close(self) -> None:
        self.service.close()

    def get_or_create_calendar(self, calendar_type: CalendarType) -> str:
        with Session() as session:
            calendar_id = get_calendar_id(session, self.user_id, calendar_type)
            if calendar_id is None or not calendar_exists(self.service, calendar_id):
                _logger.debug(f"Creating new {calendar_type.value} calendar for {self.user_id}")
                calendar_id = create_calendar(self.service, calendar_type)
                set_calendar_id(session, self.user_id, calendar_type, calendar_id)
            return calendar_id

    def get_event_ids(self, calendar_id: str) -> list[str]:
        return get_gcalendar_event_ids(self.service, calendar_id)

    def set_event(self, calendar_id: str, event: CalendarEvent) -> None:
        set_gcalendar_event(self.service, calendar_id, build_gcalendar_event(event))

    def delete_event(self, calendar_id: str, event_id: str) -> None:
        cancel_gcalendar_event(self.service, calendar_id, event_id)
