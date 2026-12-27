from sqlalchemy.orm import Session

from moobot.db.models import CaldavUser


def get_caldav_user(session: Session, user_id: int) -> CaldavUser | None:
    return session.query(CaldavUser).filter(CaldavUser.user_id == str(user_id)).first()


def set_caldav_user(
    session: Session,
    user_id: int,
    calendar_home_url: str,
    username: str,
    encrypted_password: str,
    commit: bool = True,
) -> None:
    caldav_user = get_caldav_user(session, user_id)
    if caldav_user is None:
        caldav_user = CaldavUser(user_id=str(user_id))
        session.add(caldav_user)
    caldav_user.calendar_home_url = calendar_home_url
    caldav_user.username = username
    caldav_user.encrypted_password = encrypted_password
    if commit:
        session.commit()
