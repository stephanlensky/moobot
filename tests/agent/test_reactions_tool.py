import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import discord
from agents import FunctionTool
from agents.tool_context import ToolContext
from discord import PartialEmoji

from moobot.agent.context import AgentContext
from moobot.agent.tools import TOOLS
from moobot.agent.tools.reactions import add_reactions
from moobot.constants import AGENT_REACTION_LIMIT


def _get_http_exception(status: int, code: int, text: str) -> discord.HTTPException:
    response = MagicMock(status=status, reason="Error")
    return discord.HTTPException(response, {"code": code, "message": text})


def _get_context() -> tuple[AgentContext, AsyncMock, MagicMock]:
    target = MagicMock(id=555)
    target.add_reaction = AsyncMock()
    fetch_message = AsyncMock(return_value=target)
    message = MagicMock(id=1)
    message.channel.fetch_message = fetch_message
    context = AgentContext(
        bot=MagicMock(), channel_id=1, author_id=42, author_name="Alice", message=message
    )
    return context, fetch_message, target


def _invoke(tool: FunctionTool, context: AgentContext, **arguments: Any) -> str:
    tool_arguments = json.dumps(arguments)
    tool_context = ToolContext(
        context, tool_name=tool.name, tool_call_id="call_1", tool_arguments=tool_arguments
    )
    return str(asyncio.run(tool.on_invoke_tool(tool_context, tool_arguments)))


def _get_added_emoji(target: MagicMock) -> list[str]:
    return [str(call.args[0]) for call in target.add_reaction.await_args_list]


def test_tools__includes_add_reactions() -> None:
    assert add_reactions in TOOLS


def test_add_reactions__adds_each_emoji_in_order() -> None:
    context, fetch_message, target = _get_context()

    result = _invoke(add_reactions, context, message_id=555, emoji=["🍕", "🌮", "🍔"])

    assert result == "Added 🍕 🌮 🍔."
    fetch_message.assert_awaited_once_with(555)
    assert _get_added_emoji(target) == ["🍕", "🌮", "🍔"]


def test_add_reactions__custom_emoji__adds_it_as_partial_emoji() -> None:
    context, _, target = _get_context()

    result = _invoke(
        add_reactions,
        context,
        message_id=555,
        emoji=["<:moo:1234567890123>", "<a:dance:4567890123456>"],
    )

    assert result == "Added <:moo:1234567890123> <a:dance:4567890123456>."
    [moo], [dance] = (call.args for call in target.add_reaction.await_args_list)
    assert moo == PartialEmoji(name="moo", id=1234567890123)
    assert dance == PartialEmoji(name="dance", id=4567890123456, animated=True)


def test_add_reactions__unknown_message__returns_error_without_reacting() -> None:
    context, fetch_message, target = _get_context()
    fetch_message.side_effect = discord.NotFound(
        MagicMock(status=404, reason="Not Found"), {"code": 10008, "message": "Unknown Message"}
    )

    result = _invoke(add_reactions, context, message_id=999, emoji=["🍕"])

    assert result == ("Error: there's no message with id 999 in this channel. Nothing was added.")
    target.add_reaction.assert_not_awaited()


def test_add_reactions__invalid_emoji__stops_and_reports_what_was_added() -> None:
    context, _, target = _get_context()
    target.add_reaction.side_effect = [
        None,
        _get_http_exception(400, 10014, "Unknown Emoji"),
    ]

    result = _invoke(add_reactions, context, message_id=555, emoji=["🍕", ":taco:", "🍔"])

    assert result == (
        "Error: ':taco:' isn't a valid emoji. Use the emoji character itself, or <:name:id> for a"
        " custom server emoji. Added 🍕."
    )
    assert target.add_reaction.await_count == 2


def test_add_reactions__other_http_error__returns_discord_error_text() -> None:
    context, _, target = _get_context()
    target.add_reaction.side_effect = _get_http_exception(403, 50013, "Missing Permissions")

    result = _invoke(add_reactions, context, message_id=555, emoji=["🍕"])

    assert result == "Error: couldn't add '🍕': Missing Permissions. Nothing was added."


def test_add_reactions__over_limit__returns_error_without_reacting() -> None:
    context, fetch_message, target = _get_context()

    result = _invoke(
        add_reactions, context, message_id=555, emoji=["🍕"] * (AGENT_REACTION_LIMIT + 1)
    )

    assert result == "Error: at most 20 emoji can be added to a message. Nothing was added."
    fetch_message.assert_not_awaited()
    target.add_reaction.assert_not_awaited()


def test_add_reactions__no_emoji__returns_error_without_reacting() -> None:
    context, _, target = _get_context()

    result = _invoke(add_reactions, context, message_id=555, emoji=[])

    assert result == "Error: no emoji given. Nothing was added."
    target.add_reaction.assert_not_awaited()


def test_add_reactions__empty_emoji__returns_error() -> None:
    context, _, target = _get_context()

    result = _invoke(add_reactions, context, message_id=555, emoji=["🍕", " "])

    assert result == "Error: an emoji is empty. Added 🍕."
    assert target.add_reaction.await_count == 1
