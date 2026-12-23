from sqlalchemy.orm import Session

from moobot.db.models import MoobloomEvent


def get_event_by_id(
    session: Session, id: int, include_deleted: bool = False
) -> MoobloomEvent | None:
    query = session.query(MoobloomEvent).filter(MoobloomEvent.id == id)
    if not include_deleted:
        query = query.filter(MoobloomEvent.deleted == False)

    return query.one_or_none()


def get_event_by_name(
    session: Session, name: str, include_deleted: bool = False
) -> MoobloomEvent | None:
    query = session.query(MoobloomEvent).filter(MoobloomEvent.name == name)
    if not include_deleted:
        query = query.filter(MoobloomEvent.deleted == False)

    return query.first()


def get_event_by_channel_id(
    session: Session, channel_id: int, include_deleted: bool = False
) -> MoobloomEvent | None:
    query = session.query(MoobloomEvent).filter(MoobloomEvent.channel_id == str(channel_id))
    if not include_deleted:
        query = query.filter(MoobloomEvent.deleted == False)

    return query.first()


def get_channel_events(session: Session, include_deleted: bool = False) -> list[MoobloomEvent]:
    query = session.query(MoobloomEvent).filter(MoobloomEvent.channel_id != None)
    if not include_deleted:
        query = query.filter(MoobloomEvent.deleted == False)

    return query.all()
