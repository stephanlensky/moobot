import json
from typing import Annotated, Any

import discord
from agents import RunContextWrapper, function_tool
from discord import PartialEmoji, Reaction

from moobot.agent.context import AgentContext
from moobot.agent.tools.channels import (
    get_channel_error,
    get_readable_channel,
    get_sendable_channel,
)
from moobot.constants import AGENT_REACTION_LIMIT, AGENT_REACTION_USER_LIMIT
from moobot.util.discord import channel_mention, mention

UNKNOWN_EMOJI_ERROR_CODE = 10014


def get_reaction_error(emoji: str, error: discord.HTTPException) -> str:
    if error.code == UNKNOWN_EMOJI_ERROR_CODE:
        return (
            f"{emoji!r} isn't a valid emoji. Use the emoji character itself, or <:name:id> for a"
            " custom server emoji"
        )
    return f"couldn't add {emoji!r}: {error.text or error.status}"


def get_added_text(added: list[str]) -> str:
    return f"Added {' '.join(added)}." if added else "Nothing was added."


async def add_message_reactions(
    context: AgentContext, message_id: int, emoji: list[str], channel_id: int | None = None
) -> str:
    if not emoji:
        return "Error: no emoji given. Nothing was added."
    if len(emoji) > AGENT_REACTION_LIMIT:
        return (
            f"Error: at most {AGENT_REACTION_LIMIT} emoji can be added to a message. Nothing was"
            " added."
        )
    if channel_id is None:
        channel_id = context.channel_id
    channel = (
        context.message.channel
        if channel_id == context.channel_id
        else get_sendable_channel(context, channel_id)
    )
    if channel is None:
        return f"{get_channel_error(channel_id)} Nothing was added."
    try:
        message = await channel.fetch_message(message_id)
    except discord.NotFound:
        return (
            f"Error: there's no message with id {message_id} in"
            f" {channel_mention(str(channel_id))}. Nothing was added."
        )
    except discord.HTTPException as error:
        return f"Error: couldn't get message {message_id}: {error.text or error.status}."

    added: list[str] = []
    for value in (item.strip() for item in emoji):
        if not value:
            return f"Error: an emoji is empty. {get_added_text(added)}"
        try:
            await message.add_reaction(PartialEmoji.from_str(value))
        except discord.HTTPException as error:
            return f"Error: {get_reaction_error(value, error)}. {get_added_text(added)}"
        added.append(value)
    return get_added_text(added)


@function_tool(
    description_override=(
        "Add reactions to a message, in the given order. The message is looked up in the current"
        " channel unless you pass channel_id. Use it only to set up a poll a user asked for, by"
        " reacting to your own poll message with each option's emoji. At most"
        f" {AGENT_REACTION_LIMIT} emoji per message."
    )
)
async def add_reactions(
    context: RunContextWrapper[AgentContext],
    message_id: Annotated[int, "The message id, e.g. from send_message's 'Sent as message <id>'."],
    emoji: Annotated[
        list[str],
        "The emoji to react with, in order. Each is an emoji character, or <:name:id> for a"
        " custom server emoji.",
    ],
    channel_id: Annotated[
        int | None,
        "The id of the channel the message is in, if it isn't the current channel. Use the same"
        " channel_id you sent the poll with.",
    ] = None,
) -> str:
    return await add_message_reactions(context.context, message_id, emoji, channel_id)


async def get_reaction_data(reaction: Reaction) -> dict[str, Any]:
    users = [user async for user in reaction.users(limit=AGENT_REACTION_USER_LIMIT)]
    return {
        "emoji": str(reaction.emoji),
        "count": reaction.count,
        "includes_you": reaction.me,
        "users": [{"name": user.display_name, "user": mention(str(user.id))} for user in users],
    }


async def get_message_reactions(
    context: AgentContext, message_id: int, channel_id: int | None = None
) -> str:
    if channel_id is None:
        channel_id = context.channel_id
    channel = (
        context.message.channel
        if channel_id == context.channel_id
        else get_readable_channel(context, channel_id)
    )
    if channel is None:
        return (
            f"Error: {channel_mention(str(channel_id))} isn't a text channel in this server that"
            " you and the user can both read."
        )
    try:
        message = await channel.fetch_message(message_id)
        reactions = [await get_reaction_data(reaction) for reaction in message.reactions]
    except discord.NotFound:
        return (
            f"Error: there's no message with id {message_id} in {channel_mention(str(channel_id))}."
        )
    except discord.HTTPException as error:
        return f"Error: couldn't get the reactions on message {message_id}: {error.text or error.status}."
    return json.dumps(
        {
            "message_id": message.id,
            "author": {
                "name": message.author.display_name,
                "user": mention(str(message.author.id)),
            },
            "content": message.content,
            "reactions": reactions,
        }
    )


@function_tool(
    description_override=(
        "Get the reactions on a message: each emoji, how many people reacted with it, whether you"
        f" did, and who reacted (up to {AGENT_REACTION_USER_LIMIT} people per emoji). The message is"
        " looked up in the current channel unless you pass channel_id. Use it to count poll votes"
        " or answer questions about who reacted to a message."
    )
)
async def get_reactions(
    context: RunContextWrapper[AgentContext],
    message_id: Annotated[
        int,
        "The message id, from send_message's 'Sent as message <id>' or a channel context message.",
    ],
    channel_id: Annotated[
        int | None,
        "The id of the channel the message is in, if it isn't the current channel.",
    ] = None,
) -> str:
    return await get_message_reactions(context.context, message_id, channel_id)
