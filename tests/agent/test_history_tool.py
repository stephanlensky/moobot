import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

import discord
from agents.tool_context import ToolContext

from moobot.agent.context import AgentContext
from moobot.agent.tools import TOOLS
from moobot.agent.tools.history import get_channel_history
from moobot.constants import AGENT_HISTORY_MAX_LIMIT
from tests.agent.test_channels_tool import _get_guild, _get_text_channel

CREATED_AT = datetime(2026, 12, 20, 17, 30, tzinfo=UTC)


def _get_user(user_id: int, display_name: str) -> MagicMock:
    user = MagicMock(id=user_id, display_name=display_name)
    user.name = display_name.lower()
    return user


BOT_USER = _get_user(999, "Moobot")
ALICE = _get_user(42, "Alice")


def _get_message(message_id: int, content: str, channel_id: int = 1) -> MagicMock:
    attachment = MagicMock()
    attachment.filename = "cow.png"
    return MagicMock(
        id=message_id,
        channel=MagicMock(id=channel_id),
        author=ALICE,
        content=content,
        mentions=[],
        role_mentions=[],
        created_at=CREATED_AT,
        attachments=[attachment] if message_id == 3 else [],
        reactions=[],
    )


async def _iterate(messages: list[MagicMock]) -> AsyncIterator[MagicMock]:
    for message in messages:
        yield message


def _get_context(messages: list[MagicMock]) -> tuple[AgentContext, MagicMock, MagicMock]:
    current_channel = MagicMock()
    current_channel.history = MagicMock(side_effect=lambda **kwargs: _iterate(messages))
    other_channel = _get_text_channel(10, "general")
    other_channel.history = MagicMock(side_effect=lambda **kwargs: _iterate(messages))
    message = MagicMock(id=100, channel=current_channel, guild=_get_guild([other_channel]))
    bot = MagicMock()
    bot.client.user = BOT_USER
    context = AgentContext(
        bot=bot, channel_id=1, author_id=42, author_name="Alice", message=message
    )
    return context, current_channel, other_channel


def _invoke(context: AgentContext, **arguments: Any) -> str:
    tool_arguments = json.dumps(arguments)
    tool_context = ToolContext(
        context,
        tool_name=get_channel_history.name,
        tool_call_id="call_1",
        tool_arguments=tool_arguments,
    )
    return str(asyncio.run(get_channel_history.on_invoke_tool(tool_context, tool_arguments)))


def test_tools__includes_get_channel_history() -> None:
    assert get_channel_history in TOOLS


def test_get_channel_history__current_channel__returns_messages_oldest_first() -> None:
    context, channel, _ = _get_context([_get_message(3, "newest"), _get_message(2, "older")])

    result = json.loads(_invoke(context))

    channel.history.assert_called_once_with(limit=25, before=None)
    assert result == {
        "channel": "<#1>",
        "messages": [
            {
                "id": 2,
                "channel": "<#1>",
                "sent_at": "Sun. December 20, 2026 12:30 PM",
                "author": "Alice (@alice, <@42>)",
                "content": "older",
            },
            {
                "id": 3,
                "channel": "<#1>",
                "sent_at": "Sun. December 20, 2026 12:30 PM",
                "author": "Alice (@alice, <@42>)",
                "content": "newest",
                "attachments": ["cow.png"],
            },
        ],
    }


def test_get_channel_history__full_page__returns_before_id_for_next_page() -> None:
    context, channel, _ = _get_context([_get_message(5, "b"), _get_message(4, "a")])

    result = json.loads(_invoke(context, limit=2, before_message_id=6))

    assert channel.history.call_args.kwargs["limit"] == 2
    assert channel.history.call_args.kwargs["before"].id == 6
    assert result["older_messages_before_message_id"] == 4


def test_get_channel_history__limit_above_max__is_capped() -> None:
    context, channel, _ = _get_context([])

    _invoke(context, limit=500)

    assert channel.history.call_args.kwargs["limit"] == AGENT_HISTORY_MAX_LIMIT


def test_get_channel_history__other_readable_channel__reads_it() -> None:
    context, current_channel, other_channel = _get_context([_get_message(2, "hi", 10)])

    result = json.loads(_invoke(context, channel_id=10))

    current_channel.history.assert_not_called()
    other_channel.history.assert_called_once()
    assert result["channel"] == "<#10>"
    assert [message["content"] for message in result["messages"]] == ["hi"]


def test_get_channel_history__unreadable_channel__returns_error() -> None:
    context, _, _ = _get_context([])

    result = _invoke(context, channel_id=20)

    assert result == (
        "Error: <#20> isn't a text channel in this server that you and the user can both read."
    )


def test_get_channel_history__forbidden__returns_error() -> None:
    context, channel, _ = _get_context([])
    channel.history = MagicMock(
        side_effect=discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "Missing Access")
    )

    result = _invoke(context)

    assert result == "Error: couldn't read the history of <#1>: Missing Access."
