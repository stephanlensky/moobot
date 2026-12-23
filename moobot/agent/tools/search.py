import asyncio
import json
from datetime import datetime
from typing import Annotated, Any, Literal

import discord
from agents import RunContextWrapper, function_tool
from discord import Client, TextChannel
from discord.http import Route
from discord.utils import time_snowflake

from moobot.agent.context import AgentContext
from moobot.agent.history import get_message_data
from moobot.agent.tools.channels import get_readable_channels
from moobot.constants import (
    AGENT_SEARCH_INDEX_RETRY_LIMIT,
    AGENT_SEARCH_MAX_OFFSET,
    AGENT_SEARCH_PAGE_SIZE,
)
from moobot.util.discord import channel_mention
from moobot.util.time import local_tz

SEARCH_INDEX_NOT_READY_CODE = 110000

SearchAttachment = Literal[
    "image", "sound", "video", "file", "sticker", "embed", "link", "poll", "snapshot"
]
SearchSort = Literal["recent", "relevance"]


def get_snowflake(value: str) -> int:
    time = datetime.fromisoformat(value)
    if time.tzinfo is None:
        time = time.replace(tzinfo=local_tz())
    return time_snowflake(time)


def get_search_params(
    channel_ids: list[int],
    query: str | None,
    author_ids: list[int] | None,
    after: str | None,
    before: str | None,
    has: list[SearchAttachment] | None,
    sort: SearchSort,
    offset: int,
) -> list[tuple[str, str]]:
    params = [("limit", str(AGENT_SEARCH_PAGE_SIZE)), ("offset", str(offset))]
    params += [("channel_id", str(channel_id)) for channel_id in channel_ids]
    params += [("author_id", str(author_id)) for author_id in author_ids or []]
    params += [("has", value) for value in has or []]
    if query:
        params.append(("content", query))
    if after:
        params.append(("min_id", str(get_snowflake(after))))
    if before:
        params.append(("max_id", str(get_snowflake(before))))
    if sort == "relevance":
        params.append(("sort_by", "relevance"))
    else:
        params += [("sort_by", "timestamp"), ("sort_order", "desc")]
    return params


async def get_search_response(
    client: Client, guild_id: int, params: list[tuple[str, str]]
) -> dict[str, Any]:
    route = Route("GET", "/guilds/{guild_id}/messages/search", guild_id=guild_id)
    response = await client.http.request(route, params=params)
    for _ in range(AGENT_SEARCH_INDEX_RETRY_LIMIT):
        if response.get("code") != SEARCH_INDEX_NOT_READY_CODE:
            break
        await asyncio.sleep(response.get("retry_after") or 1)
        response = await client.http.request(route, params=params)
    return response


def get_search_messages(
    context: AgentContext, response: dict[str, Any], channels: dict[int, TextChannel]
) -> list[dict[str, Any]]:
    state = context.bot.client._connection
    messages = []
    for group in response.get("messages", []):
        for data in group:
            channel = channels.get(int(data["channel_id"]))
            if channel is None or not data.get("hit", True):
                continue
            message = discord.Message(state=state, channel=channel, data=data)
            messages.append(get_message_data(message, context.get_bot_user()))
    return messages


async def search_guild_messages(
    context: AgentContext,
    query: str | None = None,
    channel_ids: list[int] | None = None,
    author_ids: list[int] | None = None,
    after: str | None = None,
    before: str | None = None,
    has: list[SearchAttachment] | None = None,
    sort: SearchSort = "recent",
    offset: int = 0,
) -> str:
    guild = context.message.guild
    if guild is None:
        return "Error: search only works in a server."
    channels = {channel.id: channel for channel in get_readable_channels(context)}
    if unreadable := [channel_id for channel_id in channel_ids or [] if channel_id not in channels]:
        mentions = ", ".join(channel_mention(str(channel_id)) for channel_id in unreadable)
        return (
            f"Error: {mentions} aren't text channels in this server that you and the user can"
            " both read. Use get_channels to find channels."
        )
    if not channels:
        return "Error: there are no channels in this server that you and the user can both read."
    offset = max(0, min(offset, AGENT_SEARCH_MAX_OFFSET))
    try:
        params = get_search_params(
            channel_ids or list(channels), query, author_ids, after, before, has, sort, offset
        )
    except ValueError as error:
        return f"Error: {error}. Use ISO dates like 2026-12-01 or 2026-12-01T18:00."
    try:
        response = await get_search_response(context.bot.client, guild.id, params)
    except discord.HTTPException as error:
        return f"Error: the search failed: {error.text or error.status}."
    if response.get("code") == SEARCH_INDEX_NOT_READY_CODE:
        return (
            "Error: Discord hasn't finished indexing this server's messages for search yet. Try"
            " again in a minute, or use get_channel_history to read a channel directly."
        )
    total_results = response.get("total_results", 0)
    data: dict[str, Any] = {
        "total_results": total_results,
        "offset": offset,
        "messages": get_search_messages(context, response, channels),
    }
    next_offset = offset + AGENT_SEARCH_PAGE_SIZE
    if next_offset < total_results and next_offset <= AGENT_SEARCH_MAX_OFFSET:
        data["next_offset"] = next_offset
    if response.get("doing_deep_historical_index"):
        data["note"] = "Discord is still indexing older messages, so some may be missing."
    return json.dumps(data)


@function_tool(
    description_override=(
        "Search the server's message history across every channel that you and the user can both"
        " read, or only the channels you pass. Every filter is optional and they combine. Returns"
        f" up to {AGENT_SEARCH_PAGE_SIZE} messages per page with each one's id, channel, time,"
        " author, content and attachments (no reactions; use get_reactions for those), plus"
        " total_results. When there are more, the result includes next_offset: pass it as offset"
        " to get the next page. Use it to find past messages, like when something was said, who"
        " posted a link, or what someone said about a topic."
    )
)
async def search_messages(
    context: RunContextWrapper[AgentContext],
    query: Annotated[
        str | None,
        "Words to search message text for. Discord matches whole words, not substrings.",
    ] = None,
    channel_ids: Annotated[
        list[int] | None,
        "Only search these channels, by id. Leave it out to search every channel you can.",
    ] = None,
    author_ids: Annotated[
        list[int] | None,
        "Only messages from these users, by id, from a <@user_id> mention or get_members.",
    ] = None,
    after: Annotated[
        str | None,
        "Only messages sent at or after this local date or time, in ISO format (2026-12-01 or"
        " 2026-12-01T18:00).",
    ] = None,
    before: Annotated[
        str | None,
        "Only messages sent before this local date or time, in ISO format.",
    ] = None,
    has: Annotated[
        list[SearchAttachment] | None,
        "Only messages that have all of these, e.g. ['link'] or ['image'].",
    ] = None,
    sort: Annotated[
        SearchSort,
        "'recent' for newest first, or 'relevance' for the best matches to query first.",
    ] = "recent",
    offset: Annotated[int, "How many results to skip, from a previous page's next_offset."] = 0,
) -> str:
    return await search_guild_messages(
        context.context, query, channel_ids, author_ids, after, before, has, sort, offset
    )
