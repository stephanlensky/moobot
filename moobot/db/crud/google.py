from sqlalchemy.orm import Session

from moobot.db.models import (
    CalendarType,
    GoogleApiAuthSession,
    GoogleApiUser,
    GoogleCalendar,
)


def create_auth_session(
    session: Session,
    state: str,
    code_verifier: str,
    user_id: int,
    calendar_type: CalendarType,
    commit: bool = True,
) -> None:
    session.add(
        GoogleApiAuthSession(
            state=state,
            code_verifier=code_verifier,
            user_id=str(user_id),
            calendar_type=calendar_type,
        )
    )
    if commit:
        session.commit()


def get_auth_session_by_state(session: Session, state: str) -> GoogleApiAuthSession | None:
    return session.query(GoogleApiAuthSession).filter(GoogleApiAuthSession.state == state).first()


def set_api_user(
    session: Session,
    user_id: int,
    token: str,
    refresh_token: str,
    token_uri: str,
    scopes: str,
    commit: bool = True,
) -> None:
    api_user = get_api_user_by_user_id(session, user_id)
    if api_user is None:
        api_user = GoogleApiUser(user_id=str(user_id))
        session.add(api_user)
    api_user.token = token
    api_user.refresh_token = refresh_token
    api_user.token_uri = token_uri
    api_user.scopes = scopes
    if commit:
        session.commit()


def get_api_user_by_user_id(session: Session, user_id: int) -> GoogleApiUser | None:
    return session.query(GoogleApiUser).filter(GoogleApiUser.user_id == str(user_id)).first()


def get_calendar_id(session: Session, user_id: int, calendar_type: CalendarType) -> str | None:
    calendar = (
        session.query(GoogleCalendar)
        .filter(
            GoogleCalendar.user_id == str(user_id), GoogleCalendar.calendar_type == calendar_type
        )
        .first()
    )
    return calendar.calendar_id if calendar else None


def set_calendar_id(
    session: Session,
    user_id: int,
    calendar_type: CalendarType,
    calendar_id: str,
    commit: bool = True,
) -> None:
    calendar = (
        session.query(GoogleCalendar)
        .filter(
            GoogleCalendar.user_id == str(user_id), GoogleCalendar.calendar_type == calendar_type
        )
        .first()
    )
    if calendar is None:
        session.add(
            GoogleCalendar(
                user_id=str(user_id), calendar_type=calendar_type, calendar_id=calendar_id
            )
        )
    else:
        calendar.calendar_id = calendar_id
    if commit:
        session.commit()
