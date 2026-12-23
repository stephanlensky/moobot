import asyncio
import json
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import discord
from agents import FunctionTool
from agents.tool_context import ToolContext
from discord import PartialEmoji

from moobot.agent.context import AgentContext
from moobot.agent.tools import TOOLS
from moobot.agent.tools.reactions import add_reactions, get_reactions
from moobot.constants import AGENT_REACTION_LIMIT
from tests.agent.test_channels_tool import _get_guild, _get_text_channel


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
    message.guild = _get_guild([_get_text_channel(10, "general")])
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

    assert result == "Error: there's no message with id 999 in <#1>. Nothing was added."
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


def test_add_reactions__other_channel__reacts_to_message_there() -> None:
    context, fetch_message, _ = _get_context()
    [general] = cast(MagicMock, context.message).guild.text_channels
    target = MagicMock(id=777)
    target.add_reaction = AsyncMock()
    general.fetch_message = AsyncMock(return_value=target)

    result = _invoke(add_reactions, context, message_id=777, emoji=["🍕", "🌮"], channel_id=10)

    assert result == "Added 🍕 🌮."
    general.fetch_message.assert_awaited_once_with(777)
    fetch_message.assert_not_awaited()
    assert _get_added_emoji(target) == ["🍕", "🌮"]


def test_add_reactions__current_channel_id__uses_current_channel() -> None:
    context, fetch_message, _ = _get_context()

    result = _invoke(add_reactions, context, message_id=555, emoji=["🍕"], channel_id=1)

    assert result == "Added 🍕."
    fetch_message.assert_awaited_once_with(555)


def test_add_reactions__unknown_channel__returns_error_without_reacting() -> None:
    context, fetch_message, target = _get_context()

    result = _invoke(add_reactions, context, message_id=555, emoji=["🍕"], channel_id=99)

    assert result == (
        "Error: <#99> isn't a text channel in this server that you and the user can both send"
        " messages in. Use get_channels to find one. Nothing was added."
    )
    fetch_message.assert_not_awaited()
    target.add_reaction.assert_not_awaited()


async def _iterate_users(users: list[MagicMock]) -> Any:
    for user in users:
        yield user


def _get_reaction(emoji: str, users: list[MagicMock], me: bool = False) -> MagicMock:
    reaction = MagicMock(emoji=emoji, count=len(users), me=me)
    reaction.users = MagicMock(side_effect=lambda **kwargs: _iterate_users(users))
    return reaction


def _get_user(user_id: int, name: str) -> MagicMock:
    return MagicMock(id=user_id, display_name=name)


def test_tools__includes_get_reactions() -> None:
    assert get_reactions in TOOLS


def test_get_reactions__returns_emoji_counts_and_users() -> None:
    context, fetch_message, target = _get_context()
    bot = _get_user(999, "Moobot")
    target.author = bot
    target.content = "🍕 pizza\n🌮 tacos"
    target.reactions = [
        _get_reaction("🍕", [bot, _get_user(42, "Alice"), _get_user(43, "Bob")], me=True),
        _get_reaction("🌮", [bot], me=True),
    ]

    result = json.loads(_invoke(get_reactions, context, message_id=555))

    fetch_message.assert_awaited_once_with(555)
    assert result == {
        "message_id": 555,
        "author": {"name": "Moobot", "user": "<@999>"},
        "content": "🍕 pizza\n🌮 tacos",
        "reactions": [
            {
                "emoji": "🍕",
                "count": 3,
                "includes_you": True,
                "users": [
                    {"name": "Moobot", "user": "<@999>"},
                    {"name": "Alice", "user": "<@42>"},
                    {"name": "Bob", "user": "<@43>"},
                ],
            },
            {
                "emoji": "🌮",
                "count": 1,
                "includes_you": True,
                "users": [{"name": "Moobot", "user": "<@999>"}],
            },
        ],
    }


def test_get_reactions__unknown_message__returns_error() -> None:
    context, fetch_message, _ = _get_context()
    fetch_message.side_effect = discord.NotFound(MagicMock(status=404, reason="Not Found"), "")

    result = _invoke(get_reactions, context, message_id=555)

    assert result == "Error: there's no message with id 555 in <#1>."


def test_get_reactions__other_channel__reads_it_there() -> None:
    context, _, _ = _get_context()
    channel = cast(MagicMock, context.message.guild).text_channels[0]
    other_message = MagicMock(id=777, author=_get_user(42, "Alice"), content="lunch?")
    other_message.reactions = [_get_reaction("👍", [_get_user(43, "Bob")])]
    channel.fetch_message = AsyncMock(return_value=other_message)
    cast(MagicMock, context.message.guild).get_channel.side_effect = lambda channel_id: (
        channel if channel_id == 10 else None
    )

    result = json.loads(_invoke(get_reactions, context, message_id=777, channel_id=10))

    channel.fetch_message.assert_awaited_once_with(777)
    assert result["reactions"][0]["users"] == [{"name": "Bob", "user": "<@43>"}]


def test_get_reactions__unreadable_channel__returns_error() -> None:
    context, _, _ = _get_context()
    cast(MagicMock, context.message.guild).get_channel.return_value = None

    result = _invoke(get_reactions, context, message_id=777, channel_id=30)

    assert result == (
        "Error: <#30> isn't a text channel in this server that you and the user can both read."
    )
