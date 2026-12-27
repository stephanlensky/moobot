from sqlalchemy.orm import Session, contains_eager

from moobot.db.crud.birthdays import get_birthdays
from moobot.db.models import (
    CalendarType,
    MoobloomEvent,
    MoobloomEventAttendanceType,
    MoobloomEventRSVP,
)
from moobot.util.calendar_event import CalendarEvent, build_birthday_event, build_calendar_event


def get_rsvps(session: Session, user_id: int) -> list[MoobloomEventRSVP]:
    return (
        session.query(MoobloomEventRSVP)
        .join(MoobloomEventRSVP.event)
        .options(contains_eager(MoobloomEventRSVP.event))
        .filter(MoobloomEventRSVP.user_id == str(user_id))
        .filter(MoobloomEventRSVP.attendance_type != MoobloomEventAttendanceType.NO)
        .filter(MoobloomEvent.deleted == False)
        .order_by(MoobloomEvent.start_date, MoobloomEvent.id)
        .all()
    )


def get_calendar_events(
    session: Session, user_id: int, calendar_type: CalendarType
) -> list[CalendarEvent]:
    if calendar_type == CalendarType.BIRTHDAYS:
        return [build_birthday_event(birthday) for birthday in get_birthdays(session)]
    return [
        build_calendar_event(rsvp.event, MoobloomEventAttendanceType(rsvp.attendance_type))
        for rsvp in get_rsvps(session, user_id)
    ]
