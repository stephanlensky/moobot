import asyncio
import base64
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import openai
import pytest
from agents.tool_context import ToolContext
from pytest_mock import MockerFixture

from moobot.agent.context import AgentContext, SentMessage
from moobot.agent.tools import TOOLS
from moobot.agent.tools.images import generate_image, get_image_filename
from moobot.constants import AGENT_SEND_MESSAGE_LIMIT
from tests.agent.test_channels_tool import BOT_MEMBER, _get_guild, _get_text_channel

IMAGE = b"\x89PNG fake image"


def _get_context() -> tuple[AgentContext, MagicMock]:
    message = MagicMock(id=1)
    message.reply = AsyncMock(side_effect=lambda *args, **kwargs: MagicMock(id=1001))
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


@pytest.fixture
def images(mocker: MockerFixture) -> AsyncMock:
    client = MagicMock()
    client.images.generate = AsyncMock(
        return_value=MagicMock(data=[MagicMock(b64_json=base64.b64encode(IMAGE).decode())])
    )
    mocker.patch("moobot.agent.tools.images.get_client", return_value=client)
    return client.images.generate


def _invoke(context: AgentContext, **arguments: Any) -> str:
    tool_arguments = json.dumps(arguments)
    tool_context = ToolContext(
        context, tool_name=generate_image.name, tool_call_id="call_1", tool_arguments=tool_arguments
    )
    return str(asyncio.run(generate_image.on_invoke_tool(tool_context, tool_arguments)))


def test_tools__includes_generate_image() -> None:
    assert generate_image in TOOLS


def test_generate_image__replies_with_image_and_text(images: AsyncMock) -> None:
    context, message = _get_context()

    result = _invoke(context, prompt="a cow in a field", text="look moo")

    assert result == "Sent as message 1001"
    images.assert_awaited_once_with(
        model="openrouter/meta/muse-image-2", prompt="a cow in a field", n=1
    )
    args, kwargs = message.reply.await_args
    assert args == ("look moo",)
    [file] = kwargs["files"]
    assert file.filename == "moobot.png"
    assert file.fp.read() == IMAGE
    assert context.sent_messages == [
        SentMessage(id=1001, channel_id=1, text="look moo\n[image: a cow in a field]")
    ]


def test_generate_image__no_text__sends_image_only(images: AsyncMock) -> None:
    context, message = _get_context()

    _invoke(context, prompt="a cow")

    args, kwargs = message.reply.await_args
    assert args == (None,)
    assert len(kwargs["files"]) == 1
    assert context.sent_messages[0].text == "[image: a cow]"


def test_generate_image__other_channel__posts_there(images: AsyncMock) -> None:
    context, message = _get_context()
    channel = context.message.guild.text_channels[0]

    result = _invoke(context, prompt="a cow", channel_id=10)

    assert result == "Sent as message 100"
    message.reply.assert_not_awaited()
    assert len(channel.send.await_args.kwargs["files"]) == 1


def test_generate_image__unsendable_channel__returns_error_without_generating(
    images: AsyncMock,
) -> None:
    context, _ = _get_context()

    result = _invoke(context, prompt="a cow", channel_id=20)

    assert result.startswith("Error: <#20> isn't a text channel")
    images.assert_not_awaited()


def test_generate_image__over_limit__returns_error_without_generating(images: AsyncMock) -> None:
    context, _ = _get_context()
    context.sent_messages = [
        SentMessage(id=index, channel_id=1, text="moo") for index in range(AGENT_SEND_MESSAGE_LIMIT)
    ]

    result = _invoke(context, prompt="a cow")

    assert result.startswith("Error: you already sent 3 messages this turn")
    images.assert_not_awaited()


def test_generate_image__model_error__returns_error_without_sending(images: AsyncMock) -> None:
    context, message = _get_context()
    images.side_effect = openai.APIError(
        "content policy", httpx.Request("POST", "http://litellm"), body=None
    )

    result = _invoke(context, prompt="a cow")

    assert result == "Error: couldn't generate the image: content policy. Nothing was sent."
    message.reply.assert_not_awaited()
    assert context.sent_messages == []


def test_generate_image__no_image_returned__returns_error(images: AsyncMock) -> None:
    context, message = _get_context()
    images.return_value = MagicMock(data=[])

    result = _invoke(context, prompt="a cow")

    assert result == (
        "Error: couldn't generate the image: the image model didn't return an image. Nothing was"
        " sent."
    )
    message.reply.assert_not_awaited()


@pytest.mark.parametrize(
    ("image", "filename"),
    [
        (b"\x89PNG\r\n\x1a\n", "moobot.png"),
        (b"RIFF\x84\xbd\x0b\x00WEBPVP8 ", "moobot.webp"),
        (b"\xff\xd8\xff\xe0", "moobot.jpg"),
        (b"unknown", "moobot.png"),
    ],
)
def test_get_image_filename__uses_extension_for_image_format(image: bytes, filename: str) -> None:
    assert get_image_filename(image) == filename
