import json
from typing import Annotated

import discord
from agents import RunContextWrapper, function_tool

from moobot.agent.context import AgentContext
from moobot.agent.history import get_message_data
from moobot.agent.tools.channels import get_readable_channel, get_readable_channel_error
from moobot.constants import AGENT_HISTORY_DEFAULT_LIMIT, AGENT_HISTORY_MAX_LIMIT
from moobot.util.discord import channel_mention


async def get_channel_history_data(
    context: AgentContext,
    channel_id: int | None = None,
    before_message_id: int | None = None,
    limit: int = AGENT_HISTORY_DEFAULT_LIMIT,
) -> str:
    if channel_id is None:
        channel_id = context.channel_id
    channel = (
        context.message.channel
        if channel_id == context.channel_id
        else get_readable_channel(context, channel_id)
    )
    if channel is None:
        return get_readable_channel_error(channel_id)
    limit = max(1, min(limit, AGENT_HISTORY_MAX_LIMIT))
    before = discord.Object(before_message_id) if before_message_id is not None else None
    try:
        messages = [message async for message in channel.history(limit=limit, before=before)]
    except discord.HTTPException as error:
        return (
            f"Error: couldn't read the history of {channel_mention(str(channel_id))}:"
            f" {error.text or error.status}."
        )
    bot_user = context.get_bot_user()
    data: dict[str, object] = {
        "channel": channel_mention(str(channel_id)),
        "messages": [get_message_data(message, bot_user) for message in reversed(messages)],
    }
    if len(messages) == limit:
        data["older_messages_before_message_id"] = messages[-1].id
    return json.dumps(data)


@function_tool(
    description_override=(
        "Read a channel's message history, newest messages first. It covers the current channel"
        " unless you pass channel_id. Each page comes back oldest first, with each message's id,"
        " time, author, content, attachments and reaction counts. If there are older messages, the"
        " result includes older_messages_before_message_id: pass it as before_message_id to read"
        " the page before it. Use it to look further back than the recent channel messages you're"
        " given, e.g. to catch up on or summarize a conversation."
    )
)
async def get_channel_history(
    context: RunContextWrapper[AgentContext],
    channel_id: Annotated[
        int | None,
        "The id of the channel to read, if it isn't the current channel.",
    ] = None,
    before_message_id: Annotated[
        int | None,
        "Only read messages older than this message id. Leave it out to start from the newest"
        " message.",
    ] = None,
    limit: Annotated[
        int,
        f"How many messages to read, from 1 to {AGENT_HISTORY_MAX_LIMIT}.",
    ] = AGENT_HISTORY_DEFAULT_LIMIT,
) -> str:
    return await get_channel_history_data(context.context, channel_id, before_message_id, limit)
