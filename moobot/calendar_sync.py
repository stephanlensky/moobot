from __future__ import annotations

import logging
from asyncio import run_coroutine_threadsafe
from collections.abc import Callable
from threading import Lock, Thread
from typing import TYPE_CHECKING, Any, Protocol

import discord
from discord import Member, User
from google.auth.exceptions import RefreshError
from sqlalchemy.orm import Session as SessionCls

from moobot.constants import (
    CALENDAR_SYNC_ALREADY_ENABLED_DM,
    CALENDAR_SYNC_DISABLE_DM,
    CALENDAR_SYNC_ENABLE_DM_TEMPLATE,
    CALENDAR_SYNC_FEED_DM_TEMPLATE,
    CALENDAR_SYNC_NOT_AUTHORIZED_DM,
    CALENDAR_SYNC_NOT_ENABLED_DM,
    CALENDAR_SYNC_SETUP_COMPLETE_DM,
)
from moobot.db.crud.birthdays import get_birthday, get_birthdays
from moobot.db.crud.caldav import get_caldav_user
from moobot.db.crud.calendar_events import get_calendar_events
from moobot.db.crud.calendar_sync import (
    add_calendar_sync,
    delete_calendar_sync,
    delete_user_calendar_syncs,
    get_calendar_provider,
    get_calendar_sync,
    get_calendar_syncs,
    set_calendar_sync_needs_sync,
    set_calendar_sync_setup_finished,
)
from moobot.db.crud.google import get_api_user_by_user_id
from moobot.db.models import (
    CalendarProvider,
    CalendarType,
    MoobloomEvent,
    MoobloomEventAttendanceType,
)
from moobot.db.session import Session
from moobot.exceptions import CalendarAuthorizationError
from moobot.util.caldav import CaldavClient
from moobot.util.calendar_event import (
    CalendarEvent,
    build_birthday_event,
    build_calendar_event,
    get_birthday_event_id,
    get_event_id,
    is_calendar_event_id,
)
from moobot.util.calendar_links import (
    create_calendar_setup_url,
    create_token,
    get_calendar_feed_url,
    get_token_hash,
)
from moobot.util.encryption import decrypt
from moobot.util.google import GoogleCalendarClient, get_google_auth_url
from moobot.util.time import today as local_today

if TYPE_CHECKING:
    from moobot.discord.discord_bot import DiscordBot

_logger = logging.getLogger(__name__)

CALENDAR_SYNC_LABELS = {
    CalendarType.EVENTS: "calendar sync",
    CalendarType.BIRTHDAYS: "birthday calendar sync",
}
CALENDAR_SYNC_DESCRIPTIONS = {
    CalendarType.EVENTS: "your RSVPs",
    CalendarType.BIRTHDAYS: "everyone's birthdays",
}
CALENDAR_PROVIDER_NAMES = {
    CalendarProvider.GOOGLE: "Google Calendar",
    CalendarProvider.CALDAV: "calendar server",
}


class CalendarClient(Protocol):
    def close(self) -> None: ...

    def get_or_create_calendar(self, calendar_type: CalendarType) -> str: ...

    def get_event_ids(self, calendar_id: str) -> list[str]: ...

    def set_event(self, calendar_id: str, event: CalendarEvent) -> None: ...

    def delete_event(self, calendar_id: str, event_id: str) -> None: ...


UpdateCalendar = Callable[[CalendarClient, str], None]

_calendar_locks: dict[tuple[int, CalendarType], Lock] = {}
_calendar_locks_lock = Lock()


def get_calendar_lock(user_id: int, calendar_type: CalendarType) -> Lock:
    with _calendar_locks_lock:
        return _calendar_locks.setdefault((user_id, calendar_type), Lock())


def start_thread(target: Callable[..., object], *args: Any) -> None:
    Thread(target=target, args=args, daemon=True).start()


def has_calendar_sync(user_id: int, calendar_type: CalendarType) -> bool:
    with Session() as session:
        return get_calendar_sync(session, user_id, calendar_type) is not None


def get_guild_member(client: discord.Client, user_id: int) -> Member | None:
    for guild in client.guilds:
        if (member := guild.get_member(user_id)) is not None:
            return member
    return None


def get_display_name(client: discord.Client, user_id: int) -> str:
    if (member := get_guild_member(client, user_id)) is not None:
        return member.display_name
    if (user := client.get_user(user_id)) is not None:
        return user.display_name
    return f"User {user_id}"


def update_birthday_names(client: discord.Client) -> None:
    with Session() as session:
        for birthday in get_birthdays(session):
            user_id = int(birthday.user_id)
            user = get_guild_member(client, user_id) or client.get_user(user_id)
            if user is not None and birthday.display_name != user.display_name:
                birthday.display_name = user.display_name
        session.commit()


async def send_not_authorized_dm(
    client: discord.Client, user_id: int, provider: CalendarProvider
) -> None:
    user = await client.fetch_user(user_id)
    await user.send(
        CALENDAR_SYNC_NOT_AUTHORIZED_DM.format(
            name=user.display_name, provider=CALENDAR_PROVIDER_NAMES[provider]
        )
    )


def get_calendar_client(
    session: SessionCls, user_id: int, provider: CalendarProvider
) -> CalendarClient | None:
    if provider == CalendarProvider.GOOGLE:
        api_user = get_api_user_by_user_id(session, user_id)
        if api_user is None:
            raise CalendarAuthorizationError(f"No Google authorization for user {user_id}")
        return GoogleCalendarClient(api_user)
    if provider == CalendarProvider.CALDAV:
        caldav_user = get_caldav_user(session, user_id)
        if caldav_user is None:
            raise CalendarAuthorizationError(f"No CalDAV login for user {user_id}")
        return CaldavClient(
            caldav_user.calendar_home_url,
            caldav_user.username,
            decrypt(caldav_user.encrypted_password),
        )
    return None


def _update_calendar(
    user_id: int,
    calendar_type: CalendarType,
    provider: CalendarProvider,
    update_calendar: UpdateCalendar,
) -> bool:
    with Session() as session:
        calendar_client = get_calendar_client(session, user_id, provider)
    if calendar_client is None:
        return False
    try:
        update_calendar(calendar_client, calendar_client.get_or_create_calendar(calendar_type))
    finally:
        calendar_client.close()
    return True


def sync_calendar(
    client: discord.Client,
    user_id: int,
    calendar_type: CalendarType,
    update_calendar: UpdateCalendar,
) -> bool:
    with get_calendar_lock(user_id, calendar_type):
        with Session() as session:
            calendar_sync = get_calendar_sync(session, user_id, calendar_type)
            if calendar_sync is None:
                return False
            provider = CalendarProvider(calendar_sync.provider)

        try:
            return _update_calendar(user_id, calendar_type, provider, update_calendar)
        except RefreshError, CalendarAuthorizationError:
            _logger.exception(f"Auth error while syncing calendar for user {user_id}")
            with Session() as session:
                delete_user_calendar_syncs(session, user_id)
            run_coroutine_threadsafe(send_not_authorized_dm(client, user_id, provider), client.loop)
        except Exception:
            _logger.exception(f"Error syncing {calendar_type.value} calendar for user {user_id}")
            with Session() as session:
                set_calendar_sync_needs_sync(session, user_id, calendar_type, True)
        return False


def sync_all_events(client: discord.Client, user_id: int, calendar_type: CalendarType) -> bool:
    def update_calendar(calendar_client: CalendarClient, calendar_id: str) -> None:
        with Session() as session:
            events = get_calendar_events(session, user_id, calendar_type)
        event_ids = {event.id for event in events}
        for event_id in calendar_client.get_event_ids(calendar_id):
            if is_calendar_event_id(event_id) and event_id not in event_ids:
                calendar_client.delete_event(calendar_id, event_id)

        today = local_today()
        upcoming_events = [event for event in events if event.is_upcoming(today)]
        _logger.info(f"Syncing {len(upcoming_events)} {calendar_type.value} for user {user_id}")
        for event in upcoming_events:
            calendar_client.set_event(calendar_id, event)

        with Session() as session:
            set_calendar_sync_needs_sync(session, user_id, calendar_type, False)

    return sync_calendar(client, user_id, calendar_type, update_calendar)


def get_set_event(event: CalendarEvent) -> UpdateCalendar:
    return lambda calendar_client, calendar_id: calendar_client.set_event(calendar_id, event)


def get_delete_event(event_id: str) -> UpdateCalendar:
    return lambda calendar_client, calendar_id: calendar_client.delete_event(calendar_id, event_id)


def handle_calendar_sync_on_rsvp(
    client: discord.Client,
    user: Member | User,
    event: MoobloomEvent,
    rsvp_type: MoobloomEventAttendanceType,
) -> None:
    with Session() as session:
        calendar_sync = get_calendar_sync(session, user.id, CalendarType.EVENTS)
        if calendar_sync is None or calendar_sync.provider == CalendarProvider.FEED:
            return

    _logger.debug(f"Handling calendar sync for {user.name}'s RSVP {rsvp_type} to {event.name}")
    if rsvp_type == MoobloomEventAttendanceType.NO:
        update_calendar = get_delete_event(get_event_id(event))
    else:
        update_calendar = get_set_event(build_calendar_event(event, rsvp_type))
    start_thread(sync_calendar, client, user.id, CalendarType.EVENTS, update_calendar)


def handle_calendar_sync_on_birthday_change(client: discord.Client, user_id: int) -> None:
    update_birthday_names(client)
    with Session() as session:
        subscriber_ids = [
            int(s.user_id)
            for s in get_calendar_syncs(session, CalendarType.BIRTHDAYS)
            if s.provider != CalendarProvider.FEED
        ]
        birthday = get_birthday(session, user_id)
        if birthday is not None:
            update_calendar = get_set_event(build_birthday_event(birthday))
        else:
            update_calendar = get_delete_event(get_birthday_event_id(user_id))
    if not subscriber_ids:
        return

    _logger.info(f"Syncing birthday change for user {user_id} to {len(subscriber_ids)} calendars")
    start_thread(sync_birthday_change, client, subscriber_ids, update_calendar)


def sync_birthday_change(
    client: discord.Client, subscriber_ids: list[int], update_calendar: UpdateCalendar
) -> None:
    for subscriber_id in subscriber_ids:
        sync_calendar(client, subscriber_id, CalendarType.BIRTHDAYS, update_calendar)


def complete_calendar_sync_setup(
    client: discord.Client, user_id: int, calendar_type: CalendarType, provider: CalendarProvider
) -> None:
    _logger.info(f"Completing {calendar_type.value} calendar sync setup for user {user_id}")
    if provider != CalendarProvider.FEED and not sync_all_events(client, user_id, calendar_type):
        return

    with Session() as session:
        calendar_sync = get_calendar_sync(session, user_id, calendar_type)
        if calendar_sync is None or calendar_sync.provider != provider:
            _logger.info(f"Calendar sync for user {user_id} was changed during setup")
            return
        set_calendar_sync_setup_finished(session, calendar_sync)

    discord_user = run_coroutine_threadsafe(client.fetch_user(user_id), client.loop).result()
    run_coroutine_threadsafe(
        discord_user.send(
            CALENDAR_SYNC_SETUP_COMPLETE_DM.format(
                label=CALENDAR_SYNC_LABELS[calendar_type],
                setup_url=create_calendar_setup_url(user_id, calendar_type),
            ),
            suppress_embeds=True,
        ),
        client.loop,
    ).result()
    _logger.info(f"Done {calendar_type.value} calendar sync setup for user {user_id}")


def complete_unfinished_calendar_setups(bot: DiscordBot) -> None:
    with Session() as session:
        unfinished_syncs = [
            (int(s.user_id), CalendarType(s.calendar_type), CalendarProvider(s.provider))
            for s in get_calendar_syncs(session, setup_finished=False, needs_sync=False)
        ]

    for user_id, calendar_type, provider in unfinished_syncs:
        complete_calendar_sync_setup(bot.client, user_id, calendar_type, provider)


def retry_failed_calendar_syncs(bot: DiscordBot) -> None:
    with Session() as session:
        failed_syncs = [
            (
                int(s.user_id),
                CalendarType(s.calendar_type),
                CalendarProvider(s.provider),
                s.setup_finished,
            )
            for s in get_calendar_syncs(session, needs_sync=True)
        ]

    for user_id, calendar_type, provider, setup_finished in failed_syncs:
        if setup_finished:
            sync_all_events(bot.client, user_id, calendar_type)
        else:
            complete_calendar_sync_setup(bot.client, user_id, calendar_type, provider)


async def enable_calendar_sync(user: Member | User, calendar_type: CalendarType) -> None:
    label = CALENDAR_SYNC_LABELS[calendar_type]
    with Session() as session:
        if get_calendar_sync(session, user.id, calendar_type) is not None:
            _logger.info(f"{label} already enabled for {user.display_name}")
            await user.send(CALENDAR_SYNC_ALREADY_ENABLED_DM.format(label=label))
            return
        provider = get_calendar_provider(session, user.id)
        if provider in (CalendarProvider.GOOGLE, CalendarProvider.CALDAV):
            _logger.info(f"Enabling {label} for {user.display_name} with existing authorization")
            add_calendar_sync(session, user.id, calendar_type, provider)
            return

    if provider == CalendarProvider.FEED:
        await enable_calendar_feed(user, calendar_type)
        return

    _logger.info(f"Sending {label} authorization link to {user.display_name}")
    await user.send(
        CALENDAR_SYNC_ENABLE_DM_TEMPLATE.format(
            label=label,
            auth_url=get_google_auth_url(user.id, calendar_type),
            description=CALENDAR_SYNC_DESCRIPTIONS[calendar_type],
            setup_url=create_calendar_setup_url(user.id, calendar_type),
        ),
        suppress_embeds=True,
    )


async def enable_calendar_feed(user: Member | User, calendar_type: CalendarType) -> None:
    label = CALENDAR_SYNC_LABELS[calendar_type]
    _logger.info(f"Sending {label} feed link to {user.display_name}")
    feed_token = create_token()
    await user.send(
        CALENDAR_SYNC_FEED_DM_TEMPLATE.format(
            label=label,
            feed_url=get_calendar_feed_url(feed_token),
            setup_url=create_calendar_setup_url(user.id, calendar_type),
        ),
        suppress_embeds=True,
    )
    with Session() as session:
        add_calendar_sync(
            session,
            user.id,
            calendar_type,
            CalendarProvider.FEED,
            feed_token_hash=get_token_hash(feed_token),
            setup_finished=True,
        )


async def disable_calendar_sync(
    user: Member | User, calendar_type: CalendarType, notify_if_not_enabled: bool = False
) -> None:
    label = CALENDAR_SYNC_LABELS[calendar_type]
    with Session() as session:
        disabled = delete_calendar_sync(session, user.id, calendar_type)
    if disabled:
        _logger.info(f"Disabled {label} for {user.display_name}")
        await user.send(CALENDAR_SYNC_DISABLE_DM.format(label=label))
    elif notify_if_not_enabled:
        await user.send(CALENDAR_SYNC_NOT_ENABLED_DM.format(label=label))
