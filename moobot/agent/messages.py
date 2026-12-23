from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from discord import File, Message
from discord.abc import Messageable

from moobot.constants import AGENT_REPLY_ALLOWED_MENTIONS, DISCORD_MESSAGE_LENGTH_LIMIT

if TYPE_CHECKING:
    from moobot.discord.views.agent_action import AgentActionView

CODE_FENCE = "```"
CODE_FENCE_PATTERN = re.compile(r"```([\w+#.-]{0,32})")


def get_open_code_fence(text: str) -> str | None:
    open_fence = None
    for line in text.split("\n"):
        languages = CODE_FENCE_PATTERN.findall(line)
        if len(languages) % 2 == 1:
            open_fence = None if open_fence is not None else f"{CODE_FENCE}{languages[-1]}"
    return open_fence


def get_split_start(text: str) -> int:
    first_line_end = text.find("\n")
    if first_line_end > 0 and get_open_code_fence(text[:first_line_end]) is not None:
        return first_line_end
    return 0


def get_split_index(text: str, limit: int) -> int:
    start = get_split_start(text)
    split_index = text.rfind("\n", start + 1, limit + 1)
    if split_index <= start:
        return limit
    chunk = text[:split_index]
    last_line_start = chunk.rfind("\n")
    if (
        last_line_start > start
        and get_open_code_fence(chunk) is not None
        and get_open_code_fence(chunk[:last_line_start]) is None
    ):
        return last_line_start
    return split_index


def split_message(text: str, limit: int = DISCORD_MESSAGE_LENGTH_LIMIT) -> list[str]:
    closing_fence = f"\n{CODE_FENCE}"
    chunks = []
    while len(text) > limit:
        split_index = get_split_index(text, limit)
        if get_open_code_fence(text[:split_index]) is not None:
            split_index = get_split_index(text, limit - len(closing_fence))
        chunk, text = text[:split_index], text[split_index:].lstrip("\n")
        open_fence = get_open_code_fence(chunk)
        if open_fence is not None:
            chunk += closing_fence
            text = f"{open_fence}\n{text}"
        chunks.append(chunk)
    chunks.append(text)
    return [chunk for chunk in chunks if chunk.strip()]


async def send_chunk(
    channel: Messageable,
    chunk: str | None,
    reply_to: Message | None,
    view: AgentActionView | None,
    files: Sequence[File] = (),
) -> Message:
    kwargs: dict[str, Any] = {"allowed_mentions": AGENT_REPLY_ALLOWED_MENTIONS}
    if view is not None:
        kwargs["view"] = view
    if files:
        kwargs["files"] = list(files)
    if reply_to is not None:
        response = await reply_to.reply(chunk, **kwargs)
    else:
        response = await channel.send(chunk, **kwargs)
    if view is not None:
        view.message = response
    return response


async def send_views(channel: Messageable, views: Sequence[AgentActionView]) -> list[Message]:
    return [await send_chunk(channel, view.label, None, view) for view in views]


async def send_text(
    channel: Messageable,
    text: str,
    reply_to: Message | None,
    views: Sequence[AgentActionView] = (),
    files: Sequence[File] = (),
) -> list[Message]:
    chunks: list[str | None] = [*split_message(text)]
    if files and not chunks:
        chunks.append(None)
    response_messages = []
    for index, chunk in enumerate(chunks):
        is_last = index == len(chunks) - 1
        view = views[0] if views and is_last else None
        response_messages.append(
            await send_chunk(
                channel,
                chunk,
                reply_to if index == 0 else None,
                view,
                files if is_last else (),
            )
        )
    await send_views(channel, views[1:] if chunks else views)
    return response_messages
