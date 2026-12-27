import hashlib
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy.orm import Session

from moobot.db.crud.calendar_events import get_calendar_events
from moobot.db.crud.calendar_sync import get_calendar_sync_by_feed_token_hash
from moobot.db.models import CalendarType
from moobot.db.session import get_session
from moobot.util.calendar_event import get_ical_feed
from moobot.util.calendar_links import get_token_hash

router = APIRouter(prefix="/calendars")


def is_etag_match(if_none_match: str, etag: str) -> bool:
    # proxies that compress the response turn the etag into a weak one
    etags = [value.strip().removeprefix("W/") for value in if_none_match.split(",")]
    return etag in etags or "*" in etags


@router.api_route("/{token}.ics", methods=["GET", "HEAD"])
def get_calendar_feed(
    token: str,
    session: Annotated[Session, Depends(get_session)],
    if_none_match: Annotated[str, Header()] = "",
) -> Response:
    calendar_sync = get_calendar_sync_by_feed_token_hash(session, get_token_hash(token))
    if calendar_sync is None:
        raise HTTPException(404)

    calendar_type = CalendarType(calendar_sync.calendar_type)
    events = get_calendar_events(session, int(calendar_sync.user_id), calendar_type)
    feed = get_ical_feed(calendar_type, events)
    etag = f'"{hashlib.sha256(feed).hexdigest()}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if is_etag_match(if_none_match, etag):
        return Response(status_code=304, headers=headers)
    return Response(feed, media_type="text/calendar", headers=headers)
