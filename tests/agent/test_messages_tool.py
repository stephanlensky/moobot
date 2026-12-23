import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

from agents import FunctionTool
from agents.tool_context import ToolContext

from moobot.agent.context import AgentContext, SentMessage
from moobot.agent.tools import TOOLS
from moobot.agent.tools.messages import send_message
from moobot.constants import AGENT_REPLY_ALLOWED_MENTIONS, AGENT_SEND_MESSAGE_LIMIT


def _get_context() -> tuple[AgentContext, MagicMock]:
    message = MagicMock(id=1)
    message.reply = AsyncMock(side_effect=lambda *args, **kwargs: MagicMock(id=1001))
    send_ids = iter(range(2001, 2100))
    message.channel.send = AsyncMock(
        side_effect=lambda *args, **kwargs: MagicMock(id=next(send_ids))
    )
    context = AgentContext(
        bot=MagicMock(), channel_id=1, author_id=42, author_name="Alice", message=message
    )
    return context, message


def _get_view(label: str) -> MagicMock:
    view = MagicMock(label=label)
    view.message = None
    return view


async def _invoke_async(tool: FunctionTool, context: AgentContext, text: str) -> str:
    tool_arguments = json.dumps({"text": text})
    tool_context = ToolContext(
        context, tool_name=tool.name, tool_call_id="call_1", tool_arguments=tool_arguments
    )
    return str(await tool.on_invoke_tool(tool_context, tool_arguments))


def _invoke(tool: FunctionTool, context: AgentContext, text: str) -> str:
    return asyncio.run(_invoke_async(tool, context, text))


def test_tools__includes_send_message() -> None:
    assert send_message in TOOLS


def test_send_message__first_message__replies_and_returns_message_id() -> None:
    context, message = _get_context()

    result = _invoke(send_message, context, "mooo hi")

    assert result == "Sent as message 1001"
    message.reply.assert_awaited_once_with("mooo hi", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS)
    message.channel.send.assert_not_awaited()
    assert context.sent_messages == [SentMessage(id=1001, text="mooo hi")]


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

    assert result.startswith("Error: you already sent 3 messages this turn")
    assert "Nothing was sent" in result
    assert message.reply.await_count + message.channel.send.await_count == 3
    assert len(context.sent_messages) == AGENT_SEND_MESSAGE_LIMIT


def test_send_message__parallel_calls__never_exceed_limit() -> None:
    context, message = _get_context()

    async def invoke_all() -> list[str]:
        return await asyncio.gather(
            *(_invoke_async(send_message, context, f"moo {index}") for index in range(5))
        )

    results = asyncio.run(invoke_all())

    assert sum(result.startswith("Sent as message ") for result in results) == 3
    assert sum(result.startswith("Error:") for result in results) == 2
    message.reply.assert_awaited_once()
    assert message.channel.send.await_count == 2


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
