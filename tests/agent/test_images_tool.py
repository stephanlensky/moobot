import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from agents.tool_context import ToolContext

from moobot.agent.context import AgentContext, SentMessage
from moobot.agent.drawing import get_drawing
from moobot.agent.tools import TOOLS
from moobot.agent.tools.images import draw_image
from moobot.constants import AGENT_SEND_MESSAGE_LIMIT
from tests.agent.test_channels_tool import BOT_MEMBER, _get_guild, _get_text_channel

PROGRAM = "color sky\nfill 0 0\ncolor black\nline 10 10 50 50\nellipse 20 20 40 40"


GENERAL_CHANNEL_ID = 10


def _get_context() -> tuple[AgentContext, MagicMock]:
    message = MagicMock(id=1)
    message.reply = AsyncMock(side_effect=lambda *args, **kwargs: MagicMock(id=1001))
    message.guild = _get_guild(
        [
            _get_text_channel(GENERAL_CHANNEL_ID, "general"),
            _get_text_channel(20, "announcements", members=(BOT_MEMBER,)),
        ]
    )
    context = AgentContext(
        bot=MagicMock(), channel_id=1, author_id=42, author_name="Alice", message=message
    )
    return context, message


def _invoke(context: AgentContext, **arguments: Any) -> str:
    tool_arguments = json.dumps(arguments)
    tool_context = ToolContext(
        context, tool_name=draw_image.name, tool_call_id="call_1", tool_arguments=tool_arguments
    )
    return str(asyncio.run(draw_image.on_invoke_tool(tool_context, tool_arguments)))


def test_tools__includes_draw_image() -> None:
    assert draw_image in TOOLS


def test_draw_image__description_asks_for_a_background() -> None:
    assert "Give every picture a background" in draw_image.description


def test_draw_image__replies_with_image_and_text() -> None:
    context, message = _get_context()

    result = _invoke(
        context, subject="a cow", width=64, height=64, program=PROGRAM, text="look moo"
    )

    assert result == "Sent as message 1001"
    args, kwargs = message.reply.await_args
    assert args == ("look moo",)
    [file] = kwargs["files"]
    assert file.filename == "moobot.png"
    assert file.fp.read() == get_drawing(64, 64, PROGRAM)
    assert context.sent_messages == [
        SentMessage(id=1001, channel_id=1, text="look moo\n[drawing: a cow]")
    ]


def test_draw_image__no_text__sends_image_only() -> None:
    context, message = _get_context()

    _invoke(context, subject="a cow", width=64, height=64, program=PROGRAM)

    args, kwargs = message.reply.await_args
    assert args == (None,)
    assert len(kwargs["files"]) == 1
    assert context.sent_messages[0].text == "[drawing: a cow]"


def test_draw_image__other_channel__posts_there() -> None:
    context, message = _get_context()
    channel = message.guild.text_channels[0]

    result = _invoke(
        context,
        subject="a cow",
        width=64,
        height=64,
        program=PROGRAM,
        channel_id=GENERAL_CHANNEL_ID,
    )

    assert result == "Sent as message 100"
    message.reply.assert_not_awaited()
    assert len(channel.send.await_args_list[0].kwargs["files"]) == 1


def test_draw_image__unsendable_channel__returns_error() -> None:
    context, message = _get_context()

    result = _invoke(context, subject="a cow", width=64, height=64, program=PROGRAM, channel_id=20)

    assert result.startswith("Error: <#20> isn't a text channel")
    message.reply.assert_not_awaited()


def test_draw_image__over_limit__returns_error() -> None:
    context, message = _get_context()
    context.sent_messages = [
        SentMessage(id=index, channel_id=1, text="moo") for index in range(AGENT_SEND_MESSAGE_LIMIT)
    ]

    result = _invoke(context, subject="a cow", width=64, height=64, program=PROGRAM)

    assert result.startswith("Error: you already sent 10 messages this turn")
    message.reply.assert_not_awaited()


def test_draw_image__invalid_program__returns_error_without_sending() -> None:
    context, message = _get_context()

    result = _invoke(context, subject="a cow", width=64, height=64, program="dot 1 1\nmoo")

    assert result.startswith("Error: couldn't draw the image: command 2 ('moo'): unknown command")
    assert result.endswith("Nothing was sent.")
    message.reply.assert_not_awaited()
    assert context.sent_messages == []
