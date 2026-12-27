import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from agents import FunctionTool
from agents.tool_context import ToolContext

from moobot.agent.context import AgentContext, SentMessage
from moobot.agent.tools import TOOLS
from moobot.agent.tools.messages import send_message
from moobot.constants import AGENT_REPLY_ALLOWED_MENTIONS, AGENT_SEND_MESSAGE_LIMIT
from tests.agent.test_channels_tool import BOT_MEMBER, _get_guild, _get_text_channel


def _get_context() -> tuple[AgentContext, MagicMock]:
    message = MagicMock(id=1)
    message.reply = AsyncMock(side_effect=lambda *args, **kwargs: MagicMock(id=1001))
    send_ids = iter(range(2001, 2100))
    message.channel.send = AsyncMock(
        side_effect=lambda *args, **kwargs: MagicMock(id=next(send_ids))
    )
    message.guild = _get_guild(
        [
            _get_text_channel(10, "general"),
            _get_text_channel(20, "announcements", members=(BOT_MEMBER,)),
        ]
    )
    context = AgentContext(
        bot=MagicMock(), channel_id=1, author_id=42, author_name="Alice", message=message
    )
    return context, message


def _get_view(label: str) -> MagicMock:
    view = MagicMock(label=label)
    view.message = None
    return view


async def _invoke_async(
    tool: FunctionTool, context: AgentContext, text: str, **arguments: Any
) -> str:
    tool_arguments = json.dumps({"text": text, **arguments})
    tool_context = ToolContext(
        context, tool_name=tool.name, tool_call_id="call_1", tool_arguments=tool_arguments
    )
    return str(await tool.on_invoke_tool(tool_context, tool_arguments))


def _invoke(tool: FunctionTool, context: AgentContext, text: str, **arguments: Any) -> str:
    return asyncio.run(_invoke_async(tool, context, text, **arguments))


def test_tools__includes_send_message() -> None:
    assert send_message in TOOLS


def test_send_message__first_message__replies_and_returns_message_id() -> None:
    context, message = _get_context()

    result = _invoke(send_message, context, "mooo hi")

    assert result == "Sent as message 1001"
    message.reply.assert_awaited_once_with("mooo hi", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS)
    message.channel.send.assert_not_awaited()
    assert context.sent_messages == [SentMessage(id=1001, channel_id=1, text="mooo hi")]


def test_send_message__later_messages__send_to_channel() -> None:
    context, message = _get_context()

    _invoke(send_message, context, "first")
    result = _invoke(send_message, context, "second")

    assert result == "Sent as message 2001"
    message.reply.assert_awaited_once()
    message.channel.send.assert_awaited_once_with(
        "second", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS
    )


def test_send_message__over_limit__returns_error_without_sending() -> None:
    context, message = _get_context()
    for index in range(AGENT_SEND_MESSAGE_LIMIT):
        assert _invoke(send_message, context, f"moo {index}").startswith("Sent as message ")

    result = _invoke(send_message, context, "one more")

    assert result.startswith("Error: you already sent 10 messages this turn")
    assert "Nothing was sent" in result
    assert message.reply.await_count + message.channel.send.await_count == AGENT_SEND_MESSAGE_LIMIT
    assert len(context.sent_messages) == AGENT_SEND_MESSAGE_LIMIT


def test_send_message__parallel_calls__never_exceed_limit() -> None:
    context, message = _get_context()

    async def invoke_all() -> list[str]:
        return await asyncio.gather(
            *(
                _invoke_async(send_message, context, f"moo {index}")
                for index in range(AGENT_SEND_MESSAGE_LIMIT + 2)
            )
        )

    results = asyncio.run(invoke_all())

    assert sum(result.startswith("Sent as message ") for result in results) == (
        AGENT_SEND_MESSAGE_LIMIT
    )
    assert sum(result.startswith("Error:") for result in results) == 2
    message.reply.assert_awaited_once()
    assert message.channel.send.await_count == AGENT_SEND_MESSAGE_LIMIT - 1


def test_send_message__empty_text__returns_error_without_sending() -> None:
    context, message = _get_context()

    result = _invoke(send_message, context, "  \n")

    assert result == "Error: the message is empty. Nothing was sent."
    message.reply.assert_not_awaited()
    assert context.sent_messages == []


def test_send_message__queued_views__attaches_them_once() -> None:
    context, message = _get_context()
    view = _get_view("Create event: Hayride")
    context.views.append(view)

    _invoke(send_message, context, "click it moo")
    _invoke(send_message, context, "pls")

    message.reply.assert_awaited_once_with(
        "click it moo", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS, view=view
    )
    message.channel.send.assert_awaited_once_with(
        "pls", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS
    )
    assert view.message.id == 1001


def _get_guild_channel(message: MagicMock, channel_id: int) -> MagicMock:
    return next(channel for channel in message.guild.text_channels if channel.id == channel_id)


def test_send_message__other_channel__sends_there_without_reply_or_views() -> None:
    context, message = _get_context()
    general = _get_guild_channel(message, 10)
    view = _get_view("Create event: Hayride")
    context.views.append(view)

    result = _invoke(send_message, context, "poll: pizza or tacos?", channel_id=10)

    assert result == "Sent as message 100"
    general.send.assert_awaited_once_with(
        "poll: pizza or tacos?", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS
    )
    message.reply.assert_not_awaited()
    message.channel.send.assert_not_awaited()
    assert view.message is None
    assert context.sent_messages == [
        SentMessage(id=100, channel_id=10, text="poll: pizza or tacos?")
    ]


def test_send_message__after_other_channel__still_replies_in_current_channel() -> None:
    context, message = _get_context()
    view = _get_view("Create event: Hayride")
    context.views.append(view)

    _invoke(send_message, context, "poll: pizza or tacos?", channel_id=10)
    result = _invoke(send_message, context, "posted it in general moo")

    assert result == "Sent as message 1001"
    message.reply.assert_awaited_once_with(
        "posted it in general moo", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS, view=view
    )


def test_send_message__current_channel_id__replies_in_current_channel() -> None:
    context, message = _get_context()

    result = _invoke(send_message, context, "moo", channel_id=1)

    assert result == "Sent as message 1001"
    message.reply.assert_awaited_once()
    assert context.sent_messages == [SentMessage(id=1001, channel_id=1, text="moo")]


def test_send_message__unknown_channel__returns_error_without_sending() -> None:
    context, message = _get_context()

    result = _invoke(send_message, context, "moo", channel_id=99)

    assert result == (
        "Error: <#99> isn't a text channel in this server that you and the user can both send"
        " messages in. Use get_channels to find one. Nothing was sent."
    )
    message.reply.assert_not_awaited()
    assert context.sent_messages == []


def test_send_message__channel_user_cannot_send_in__returns_error_without_sending() -> None:
    context, message = _get_context()
    announcements = _get_guild_channel(message, 20)

    result = _invoke(send_message, context, "moo", channel_id=20)

    assert result.startswith("Error: <#20> isn't a text channel")
    announcements.send.assert_not_awaited()


def test_send_message__other_channels__count_toward_limit() -> None:
    context, message = _get_context()
    for index in range(AGENT_SEND_MESSAGE_LIMIT):
        _invoke(send_message, context, f"moo {index}", channel_id=10)

    result = _invoke(send_message, context, "one more")

    assert result.startswith("Error: you already sent 10 messages this turn")
    message.reply.assert_not_awaited()
