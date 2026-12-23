import logging
import re
from typing import Any

import discord
from discord import Message
from discord.abc import Messageable, Snowflake

from moobot.agent.images import get_message_images
from moobot.agent.prompts import ChannelMessage, format_author, format_datetime
from moobot.constants import AGENT_CONTEXT_MESSAGE_LIMIT
from moobot.util.discord import channel_mention, mention

_logger = logging.getLogger(__name__)


def get_user_mention_regex(user_id: int) -> str:
    return rf"<@!?{user_id}>"


def get_bot_role_ids(message: Message, bot_user: Snowflake) -> list[int]:
    return [
        role.id
        for role in message.role_mentions
        if role.tags is not None and role.tags.bot_id == bot_user.id
    ]


def get_bot_mention_regex(message: Message, bot_user: Snowflake) -> str:
    role_patterns = [rf"<@&{role_id}>" for role_id in get_bot_role_ids(message, bot_user)]
    return f"(?:{'|'.join([get_user_mention_regex(bot_user.id), *role_patterns])})"


def is_bot_mentioned(message: Message, bot_user: Snowflake) -> bool:
    return bot_user in message.mentions or bool(get_bot_role_ids(message, bot_user))


def format_user_mentions(content: str, message: Message, bot_user: Snowflake) -> str:
    for user in message.mentions:
        if user.id != bot_user.id:
            content = re.sub(
                get_user_mention_regex(user.id),
                f"@{user.display_name} ({mention(str(user.id))})",
                content,
            )
    return content.strip()


def get_message_content(message: Message, bot_user: Snowflake) -> str:
    content = re.sub(rf"\s*{get_bot_mention_regex(message, bot_user)}\s*", " ", message.content)
    return format_user_mentions(content, message, bot_user)


def get_context_message_content(message: Message, bot_user: discord.abc.User) -> str:
    content = re.sub(
        get_bot_mention_regex(message, bot_user), f"@{bot_user.display_name}", message.content
    )
    return format_user_mentions(content, message, bot_user)


def get_message_data(message: Message, bot_user: discord.abc.User) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": message.id,
        "channel": channel_mention(str(message.channel.id)),
        "sent_at": format_datetime(message.created_at),
        "author": format_author(
            message.author.display_name, message.author.name, message.author.id
        ),
        "content": get_context_message_content(message, bot_user),
    }
    if message.attachments:
        data["attachments"] = [attachment.filename for attachment in message.attachments]
    if message.reactions:
        data["reactions"] = [f"{reaction.emoji} {reaction.count}" for reaction in message.reactions]
    return data


async def get_channel_context(
    channel: Messageable,
    before: Message,
    last_seen_message_id: int | None,
    transcript_message_ids: set[int],
    bot_user: discord.abc.User,
) -> list[ChannelMessage]:
    try:
        messages = [
            message
            async for message in channel.history(limit=AGENT_CONTEXT_MESSAGE_LIMIT, before=before)
        ]
    except discord.Forbidden:
        _logger.warning(f"Missing permission to read message history in channel {before.channel}")
        return []

    channel_messages = []
    for message in sorted(messages, key=lambda m: m.id):
        if last_seen_message_id is not None and message.id <= last_seen_message_id:
            continue
        if message.author.id == bot_user.id and message.id in transcript_message_ids:
            continue
        channel_message = get_channel_message(message, bot_user)
        if channel_message.content or channel_message.images:
            channel_messages.append(channel_message)
    return channel_messages


def get_channel_message(message: Message, bot_user: discord.abc.User) -> ChannelMessage:
    return ChannelMessage(
        id=message.id,
        author_name=message.author.display_name,
        author_username=message.author.name,
        author_id=message.author.id,
        created_at=message.created_at,
        content=get_context_message_content(message, bot_user),
        reactions=[f"{reaction.emoji} {reaction.count}" for reaction in message.reactions],
        images=get_message_images(message),
    )


async def get_replied_message(
    message: Message, bot_user: discord.abc.User
) -> ChannelMessage | None:
    reference = message.reference
    if (
        reference is None
        or reference.type != discord.MessageReferenceType.reply
        or reference.message_id is None
        or reference.channel_id != message.channel.id
    ):
        return None
    replied_message = reference.resolved
    if not isinstance(replied_message, Message):
        try:
            replied_message = await message.channel.fetch_message(reference.message_id)
        except discord.HTTPException as error:
            _logger.warning(
                f"Couldn't fetch message {reference.message_id} replied to by message"
                f" {message.id}: {error.text or error.status}"
            )
            return None
    return get_channel_message(replied_message, bot_user)
