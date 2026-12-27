import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from moobot.db.crud.calendar_sync import (
    create_calendar_setup_session,
    delete_expired_calendar_setup_sessions,
)
from moobot.db.models import CalendarType
from moobot.db.session import Session
from moobot.settings import get_settings

settings = get_settings()

CALENDAR_SETUP_SESSION_DURATION = timedelta(hours=24)


def create_token() -> str:
    return secrets.token_urlsafe(32)


def get_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def create_calendar_setup_url(user_id: int, calendar_type: CalendarType) -> str:
    token = create_token()
    now = utc_now()
    with Session() as session:
        delete_expired_calendar_setup_sessions(session, now, commit=False)
        create_calendar_setup_session(
            session,
            get_token_hash(token),
            user_id,
            calendar_type,
            now + CALENDAR_SETUP_SESSION_DURATION,
        )
    return f"{settings.google_redirect_uri_host}/calendar_setup/{token}"


def get_calendar_feed_url(token: str) -> str:
    return f"{settings.google_redirect_uri_host}/calendars/{token}.ics"
