import json
from typing import Annotated, Any

from agents import RunContextWrapper, function_tool
from discord import Client
from sqlalchemy.orm import Session as SessionCls
from sqlalchemy.orm import selectinload

from moobot.agent.context import AgentContext
from moobot.calendar_sync import get_display_name
from moobot.db.crud.events import get_event_by_channel_id
from moobot.db.models import MoobloomEvent, MoobloomEventAttendanceType
from moobot.db.session import Session
from moobot.util.discord import channel_mention, mention
from moobot.util.format import format_event_duration
from moobot.util.time import today as local_today


def get_event_data(client: Client, event: MoobloomEvent) -> dict[str, Any]:
    rsvps: dict[str, list[dict[str, str]]] = {
        attendance_type.value: [] for attendance_type in MoobloomEventAttendanceType
    }
    for rsvp in event.rsvps:
        rsvps[rsvp.attendance_type].append(
            {"name": get_display_name(client, int(rsvp.user_id)), "user": mention(rsvp.user_id)}
        )
    for attendees in rsvps.values():
        attendees.sort(key=lambda attendee: attendee["name"].casefold())

    return {
        "id": event.id,
        "name": event.name,
        "when": format_event_duration(
            event.start_date, event.start_time, event.end_date, event.end_time
        ),
        "start_date": event.start_date.isoformat(),
        "start_time": event.start_time.strftime("%H:%M") if event.start_time else None,
        "end_date": event.end_date.isoformat(),
        "end_time": event.end_time.strftime("%H:%M") if event.end_time else None,
        "location": event.location,
        "description": event.description,
        "url": event.url,
        "channel": channel_mention(event.channel_id) if event.channel_id else None,
        "rsvp_counts": {
            attendance_type: len(attendees) for attendance_type, attendees in rsvps.items()
        },
        "rsvps": rsvps,
    }


def get_events_data(
    session: SessionCls, client: Client, name: str | None = None, include_past: bool = False
) -> list[dict[str, Any]]:
    query = (
        session.query(MoobloomEvent)
        .filter(MoobloomEvent.deleted == False)
        .options(selectinload(MoobloomEvent.rsvps))
    )
    if name:
        query = query.filter(MoobloomEvent.name.ilike(f"%{name}%"))
    if not include_past:
        query = query.filter(MoobloomEvent.end_date >= local_today())

    events = query.order_by(MoobloomEvent.start_date, MoobloomEvent.start_time).all()
    return [get_event_data(client, event) for event in events]


def get_channel_event_data(
    session: SessionCls, client: Client, channel_id: int
) -> dict[str, Any] | None:
    event = get_event_by_channel_id(session, channel_id)
    return get_event_data(client, event) if event is not None else None


@function_tool(
    description_override=(
        "Get Moobloom events, ordered by start date. By default returns upcoming and ongoing"
        " events. Each event includes its date and time ('when' is a ready-to-use summary;"
        " times are local), location, description, URL, private event channel, and RSVPs by"
        " attendance type: a count and each person's name and <@user_id> mention."
    )
)
async def get_events(
    context: RunContextWrapper[AgentContext],
    name: Annotated[
        str | None, "Case-insensitive search for events whose name contains this text."
    ] = None,
    include_past: Annotated[bool, "Also include events that have already ended."] = False,
) -> str:
    with Session() as session:
        return json.dumps(get_events_data(session, context.context.bot.client, name, include_past))
