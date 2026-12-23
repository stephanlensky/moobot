import json
from typing import Any

from agents import RunContextWrapper, function_tool
from discord import Member, TextChannel, Thread
from discord.abc import GuildChannel, Messageable

from moobot.agent.context import AgentContext
from moobot.db.crud.events import get_channel_events
from moobot.db.session import Session
from moobot.settings import get_settings
from moobot.util.discord import channel_mention

settings = get_settings()


def get_blocked_channel_ids() -> set[int]:
    return {
        settings.calendar_channel_id,
        settings.event_announce_channel_id,
        *settings.agent_blocked_channel_ids,
    }


def can_send(channel: TextChannel, member: Member) -> bool:
    return channel.permissions_for(member).send_messages


def get_sendable_channels(context: AgentContext) -> list[TextChannel]:
    guild = context.message.guild
    author = guild.get_member(context.author_id) if guild is not None else None
    if guild is None or author is None:
        return []
    blocked_channel_ids = get_blocked_channel_ids()
    return [
        channel
        for channel in guild.text_channels
        if channel.id not in blocked_channel_ids
        and can_send(channel, guild.me)
        and can_send(channel, author)
    ]


def can_read(channel: TextChannel, member: Member) -> bool:
    permissions = channel.permissions_for(member)
    return permissions.view_channel and permissions.read_message_history


def get_readable_channels(context: AgentContext) -> list[TextChannel]:
    guild = context.message.guild
    author = guild.get_member(context.author_id) if guild is not None else None
    if guild is None or author is None:
        return []
    return [
        channel
        for channel in guild.text_channels
        if can_read(channel, guild.me) and can_read(channel, author)
    ]


def get_readable_channel(context: AgentContext, channel_id: int) -> TextChannel | None:
    return next(
        (channel for channel in get_readable_channels(context) if channel.id == channel_id), None
    )


def get_readable_channel_error(channel_id: int) -> str:
    return (
        f"Error: {channel_mention(str(channel_id))} isn't a text channel in this server that"
        " you and the user can both read."
    )


def get_sendable_channel(context: AgentContext, channel_id: int) -> TextChannel | None:
    return next(
        (channel for channel in get_sendable_channels(context) if channel.id == channel_id), None
    )


def get_channel_error(channel_id: int) -> str:
    return (
        f"Error: {channel_mention(str(channel_id))} isn't a text channel in this server that you"
        " and the user can both send messages in. Use get_channels to find one."
    )


def get_channel_data(
    channel: GuildChannel | Thread, event: dict[str, Any] | None
) -> dict[str, Any]:
    return {
        "id": channel.id,
        "name": channel.name,
        "channel": channel_mention(str(channel.id)),
        "category": channel.category.name if channel.category is not None else None,
        "event": event,
    }


def get_current_channel_data(
    channel: Messageable, channel_id: int, event: dict[str, Any] | None
) -> dict[str, Any]:
    event_data = (
        {"id": event["id"], "name": event["name"], "start_date": event["start_date"]}
        if event is not None
        else None
    )
    if isinstance(channel, GuildChannel | Thread):
        return get_channel_data(channel, event_data)
    return {
        "id": channel_id,
        "name": None,
        "channel": channel_mention(str(channel_id)),
        "category": None,
        "event": event_data,
    }


def get_channels_data(context: AgentContext) -> list[dict[str, Any]]:
    with Session() as session:
        events = {
            int(event.channel_id): {
                "id": event.id,
                "name": event.name,
                "start_date": event.start_date.isoformat(),
            }
            for event in get_channel_events(session)
            if event.channel_id is not None
        }
    return [
        get_channel_data(channel, events.get(channel.id))
        for channel in get_sendable_channels(context)
    ]


@function_tool(
    description_override=(
        "List the server's text channels that you and the user can both send messages in, with"
        " each one's id, name, <#channel_id> mention and category. A channel that belongs to an"
        " event includes the event's id, name and start date. Use it to find the channel_id for"
        " send_message and add_reactions when a user asks you to post in another channel."
    )
)
async def get_channels(context: RunContextWrapper[AgentContext]) -> str:
    return json.dumps(get_channels_data(context.context))
