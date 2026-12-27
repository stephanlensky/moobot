from __future__ import annotations

from datetime import date, datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, Index, UniqueConstraint, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates

from moobot.settings import get_settings

settings = get_settings()


class Base(DeclarativeBase):
    pass


class MoobloomEvent(Base):
    __tablename__ = "moobloomevent"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    create_channel: Mapped[bool] = mapped_column(default=True)
    channel_name: Mapped[str | None]

    # event time fields
    # start_date and end_date must always be set
    # for single-day events, end_date == start_date
    # for events with a start time and without a set end time, end_time should be None
    start_date: Mapped[date]
    start_time: Mapped[datetime | None]
    end_date: Mapped[date]
    end_time: Mapped[datetime | None]

    location: Mapped[str | None]
    description: Mapped[str | None]
    url: Mapped[str | None]
    image_url: Mapped[str | None]
    thumbnail_url: Mapped[str | None]

    announcement_message_id: Mapped[str | None]
    channel_id: Mapped[str | None]
    channel_introduction_message_id: Mapped[str | None]

    out_of_sync: Mapped[bool] = mapped_column(default=False)

    # discord user ID
    created_by: Mapped[str | None]
    updated_by: Mapped[str | None]

    deleted: Mapped[bool] = mapped_column(default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

    reactions_created: Mapped[bool] = mapped_column(default=False)
    rsvps: Mapped[list[MoobloomEventRSVP]] = relationship(back_populates="event")

    @validates("channel_name")
    def remove_pound_symbol_from_channel_name(self, key: str, value: str | None) -> str | None:
        """
        Channel names are often written the way they're mentioned in Discord ("#some-channel"), but
        the API expects a bare name.
        """
        return value.removeprefix("#") if value else value


class MoobloomEventAttendanceType(str, Enum):
    YES = "attending"
    MAYBE = "maybe"
    NO = "no"

    @classmethod
    def from_rsvp_react_emoji(cls, emoji: str) -> MoobloomEventAttendanceType:
        if emoji == settings.rsvp_yes_emoji:
            return MoobloomEventAttendanceType.YES
        if emoji == settings.rsvp_maybe_emoji:
            return MoobloomEventAttendanceType.MAYBE
        if emoji == settings.rsvp_no_emoji:
            return MoobloomEventAttendanceType.NO
        raise NotImplementedError(emoji)

    @property
    def rsvp_react_emoji(self) -> str:
        if self == MoobloomEventAttendanceType.YES:
            return settings.rsvp_yes_emoji
        if self == MoobloomEventAttendanceType.MAYBE:
            return settings.rsvp_maybe_emoji
        if self == MoobloomEventAttendanceType.NO:
            return settings.rsvp_no_emoji
        raise NotImplementedError(self)


class MoobloomEventRSVP(Base):
    __tablename__ = "moobloomeventrsvp"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str]
    event_id: Mapped[int] = mapped_column(ForeignKey("moobloomevent.id"))
    attendance_type: Mapped[str]

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    event: Mapped[MoobloomEvent] = relationship(back_populates="rsvps")


class GoogleApiAuthSession(Base):
    __tablename__ = "googleapiauthsession"

    id: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(unique=True)
    code_verifier: Mapped[str]
    user_id: Mapped[str] = mapped_column()
    calendar_type: Mapped[str]

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class GoogleApiUser(Base):
    __tablename__ = "googleapiuser"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(unique=True)
    token: Mapped[str]
    refresh_token: Mapped[str]
    token_uri: Mapped[str]
    scopes: Mapped[str]

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class CalendarType(str, Enum):
    EVENTS = "events"
    BIRTHDAYS = "birthdays"


class CalendarProvider(str, Enum):
    GOOGLE = "google"
    CALDAV = "caldav"
    FEED = "feed"


class CalendarSync(Base):
    __tablename__ = "calendarsync"
    __table_args__ = (UniqueConstraint("user_id", "calendar_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str]
    calendar_type: Mapped[str]
    # all of a user's syncs always have the same provider
    provider: Mapped[str]
    feed_token_hash: Mapped[str | None] = mapped_column(unique=True)

    # Discord bot server must send a DM and create the existing events before setup is finished
    setup_finished: Mapped[bool] = mapped_column(default=False)
    # set when a sync fails, until the whole calendar has been synced again
    needs_sync: Mapped[bool] = mapped_column(default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class CalendarSetupSession(Base):
    __tablename__ = "calendarsetupsession"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(unique=True)
    user_id: Mapped[str]
    calendar_type: Mapped[str]
    expires_at: Mapped[datetime] = mapped_column(DateTime)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class CaldavUser(Base):
    __tablename__ = "caldavuser"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(unique=True)
    calendar_home_url: Mapped[str]
    username: Mapped[str]
    encrypted_password: Mapped[str]

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class GoogleCalendar(Base):
    __tablename__ = "googlecalendar"
    __table_args__ = (UniqueConstraint("user_id", "calendar_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str]
    calendar_type: Mapped[str]
    calendar_id: Mapped[str]

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class Birthday(Base):
    __tablename__ = "birthday"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(unique=True)
    month: Mapped[int]
    day: Mapped[int]
    # the web server can't look up names on Discord, so the bot saves them here
    display_name: Mapped[str | None]

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())


class AgentConversation(Base):
    __tablename__ = "agentconversation"
    # one active (not cleared) conversation per channel
    __table_args__ = (
        Index(
            "agentconversation_channel_id_active_key",
            "channel_id",
            unique=True,
            postgresql_where=text("cleared_at IS NULL"),
            sqlite_where=text("cleared_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    channel_id: Mapped[str]
    transcript_key: Mapped[str]
    last_seen_message_id: Mapped[str | None]
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

    turns: Mapped[list[AgentTurn]] = relationship(
        back_populates="conversation", order_by="AgentTurn.id"
    )


class AgentTurnStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AgentTurn(Base):
    __tablename__ = "agentturn"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("agentconversation.id"))
    status: Mapped[str] = mapped_column(default=AgentTurnStatus.QUEUED)

    message_id: Mapped[str] = mapped_column(unique=True)
    author_id: Mapped[str]
    author_name: Mapped[str]
    content: Mapped[str]

    prompt: Mapped[str | None]
    output: Mapped[str | None]
    error: Mapped[str | None]
    response_message_id: Mapped[str | None]

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

    conversation: Mapped[AgentConversation] = relationship(back_populates="turns")
