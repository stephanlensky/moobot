from datetime import datetime

from sqlalchemy.orm import Session

from moobot.db.models import (
    CaldavUser,
    CalendarProvider,
    CalendarSetupSession,
    CalendarSync,
    CalendarType,
    GoogleApiUser,
)


def get_calendar_sync(
    session: Session, user_id: int, calendar_type: CalendarType
) -> CalendarSync | None:
    return (
        session.query(CalendarSync)
        .filter(CalendarSync.user_id == str(user_id), CalendarSync.calendar_type == calendar_type)
        .first()
    )


def get_calendar_sync_by_feed_token_hash(
    session: Session, feed_token_hash: str
) -> CalendarSync | None:
    return (
        session.query(CalendarSync).filter(CalendarSync.feed_token_hash == feed_token_hash).first()
    )


def get_user_calendar_syncs(session: Session, user_id: int) -> list[CalendarSync]:
    return (
        session.query(CalendarSync)
        .filter(CalendarSync.user_id == str(user_id))
        .order_by(CalendarSync.id)
        .all()
    )


def get_calendar_syncs(
    session: Session,
    calendar_type: CalendarType | None = None,
    setup_finished: bool | None = None,
    needs_sync: bool | None = None,
) -> list[CalendarSync]:
    query = session.query(CalendarSync)
    if calendar_type is not None:
        query = query.filter(CalendarSync.calendar_type == calendar_type)
    if setup_finished is not None:
        query = query.filter(CalendarSync.setup_finished == setup_finished)
    if needs_sync is not None:
        query = query.filter(CalendarSync.needs_sync == needs_sync)
    return query.order_by(CalendarSync.id).all()


def get_calendar_provider(session: Session, user_id: int) -> CalendarProvider | None:
    calendar_syncs = get_user_calendar_syncs(session, user_id)
    return CalendarProvider(calendar_syncs[0].provider) if calendar_syncs else None


def add_calendar_sync(
    session: Session,
    user_id: int,
    calendar_type: CalendarType,
    provider: CalendarProvider,
    feed_token_hash: str | None = None,
    setup_finished: bool = False,
    commit: bool = True,
) -> None:
    session.add(
        CalendarSync(
            user_id=str(user_id),
            calendar_type=calendar_type,
            provider=provider,
            feed_token_hash=feed_token_hash,
            setup_finished=setup_finished,
        )
    )
    if commit:
        session.commit()


def set_calendar_provider(
    session: Session, user_id: int, calendar_type: CalendarType, provider: CalendarProvider
) -> list[CalendarSync]:
    """
    Turn on a sync and move the user's other syncs to the same provider.

    Returns the syncs that have to be set up again. The caller must commit.
    """
    if get_calendar_sync(session, user_id, calendar_type) is None:
        add_calendar_sync(session, user_id, calendar_type, provider, commit=False)
        session.flush()

    updated_syncs = [
        calendar_sync
        for calendar_sync in get_user_calendar_syncs(session, user_id)
        if provider != CalendarProvider.FEED
        or calendar_sync.provider != provider
        or calendar_sync.calendar_type == calendar_type
    ]
    for calendar_sync in updated_syncs:
        calendar_sync.provider = provider
        calendar_sync.feed_token_hash = None
        calendar_sync.setup_finished = False
        calendar_sync.needs_sync = False

    if provider != CalendarProvider.GOOGLE:
        session.query(GoogleApiUser).filter(GoogleApiUser.user_id == str(user_id)).delete()
    if provider != CalendarProvider.CALDAV:
        session.query(CaldavUser).filter(CaldavUser.user_id == str(user_id)).delete()
    return updated_syncs


def _delete_authorization(session: Session, user_id: int) -> None:
    session.query(GoogleApiUser).filter(GoogleApiUser.user_id == str(user_id)).delete()
    session.query(CaldavUser).filter(CaldavUser.user_id == str(user_id)).delete()


def delete_calendar_sync(
    session: Session, user_id: int, calendar_type: CalendarType, commit: bool = True
) -> bool:
    calendar_sync = get_calendar_sync(session, user_id, calendar_type)
    if calendar_sync is None:
        return False
    session.delete(calendar_sync)
    session.flush()
    if not get_user_calendar_syncs(session, user_id):
        _delete_authorization(session, user_id)
    if commit:
        session.commit()
    return True


def delete_user_calendar_syncs(session: Session, user_id: int, commit: bool = True) -> None:
    session.query(CalendarSync).filter(CalendarSync.user_id == str(user_id)).delete()
    _delete_authorization(session, user_id)
    if commit:
        session.commit()


def set_calendar_sync_setup_finished(
    session: Session, calendar_sync: CalendarSync, commit: bool = True
) -> None:
    calendar_sync.setup_finished = True
    if commit:
        session.commit()


def set_calendar_sync_needs_sync(
    session: Session,
    user_id: int,
    calendar_type: CalendarType,
    needs_sync: bool,
    commit: bool = True,
) -> None:
    calendar_sync = get_calendar_sync(session, user_id, calendar_type)
    if calendar_sync is not None:
        calendar_sync.needs_sync = needs_sync
    if commit:
        session.commit()


def create_calendar_setup_session(
    session: Session,
    token_hash: str,
    user_id: int,
    calendar_type: CalendarType,
    expires_at: datetime,
    commit: bool = True,
) -> None:
    session.add(
        CalendarSetupSession(
            token_hash=token_hash,
            user_id=str(user_id),
            calendar_type=calendar_type,
            expires_at=expires_at,
        )
    )
    if commit:
        session.commit()


def get_calendar_setup_session(
    session: Session, token_hash: str, now: datetime
) -> CalendarSetupSession | None:
    return (
        session.query(CalendarSetupSession)
        .filter(CalendarSetupSession.token_hash == token_hash)
        .filter(CalendarSetupSession.expires_at > now)
        .first()
    )


def delete_expired_calendar_setup_sessions(
    session: Session, now: datetime, commit: bool = True
) -> None:
    session.query(CalendarSetupSession).filter(CalendarSetupSession.expires_at <= now).delete()
    if commit:
        session.commit()
