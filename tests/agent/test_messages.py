import asyncio
from unittest.mock import AsyncMock, MagicMock, call

from moobot.agent.messages import send_text, send_views, split_message
from moobot.constants import AGENT_REPLY_ALLOWED_MENTIONS


def _get_message() -> MagicMock:
    message = MagicMock(id=1)
    message.reply = AsyncMock(side_effect=lambda *args, **kwargs: MagicMock(id=1001))
    message.channel.send = AsyncMock(side_effect=lambda *args, **kwargs: MagicMock(id=2001))
    return message


def _get_view(label: str) -> MagicMock:
    view = MagicMock(label=label)
    view.message = None
    return view


def test_split_message__short_text__returns_one_chunk() -> None:
    assert split_message("moo") == ["moo"]


def test_split_message__long_text__splits_on_newlines_then_hard_limit() -> None:
    text = "a" * 6 + "\n" + "b" * 12

    assert split_message(text, limit=8) == ["aaaaaa", "bbbbbbbb", "bbbb"]


def test_split_message__no_trailing_empty_chunk() -> None:
    assert split_message("a" * 8 + "\n\n", limit=8) == ["a" * 8]


def test_split_message__inside_code_block__closes_and_reopens_fence() -> None:
    text = "here:\n```py\n" + "\n".join(f"line{index}" for index in range(10)) + "\n```\ndone"

    chunks = split_message(text, limit=30)

    assert all(len(chunk) <= 30 for chunk in chunks)
    assert chunks[0].startswith("here:\n```py\n")
    for chunk in chunks[:-1]:
        assert chunk.endswith("\n```")
    for chunk in chunks[1:]:
        assert chunk.startswith("```py\n")
    assert all(chunk.count("```") % 2 == 0 for chunk in chunks)
    joined_lines = [
        line for chunk in chunks for line in chunk.split("\n") if not line.startswith("```")
    ]
    assert joined_lines == ["here:", *(f"line{index}" for index in range(10)), "done"]


def test_split_message__code_block_without_language__reopens_plain_fence() -> None:
    text = "```\n" + "a" * 20 + "\n" + "b" * 20 + "\n```"

    assert split_message(text, limit=30) == [
        "```\n" + "a" * 20 + "\n```",
        "```\n" + "b" * 20 + "\n```",
    ]


def test_split_message__long_line_in_code_block__hard_splits_within_limit() -> None:
    text = "```\n" + "a" * 50 + "\n```"

    chunks = split_message(text, limit=20)

    assert all(len(chunk) <= 20 for chunk in chunks)
    assert all(chunk.startswith("```\n") and chunk.endswith("\n```") for chunk in chunks)
    assert "".join(chunk.removeprefix("```\n").removesuffix("\n```") for chunk in chunks) == (
        "a" * 50
    )


def test_split_message__split_after_opening_fence__moves_fence_to_next_chunk() -> None:
    text = "intro\n```py\n" + "a" * 20

    assert split_message(text, limit=20) == [
        "intro",
        "```py\n" + "a" * 10 + "\n```",
        "```py\n" + "a" * 10,
    ]


def test_split_message__closed_code_block__splits_normally() -> None:
    text = "```\ncode\n```\n" + "b" * 10

    assert split_message(text, limit=14) == ["```\ncode\n```", "b" * 10]


def test_split_message__inline_code_fence__does_not_open_block() -> None:
    text = "use ```x``` ok\n" + "b" * 10

    assert split_message(text, limit=14) == ["use ```x``` ok", "b" * 10]


def test_send_text__long_text__replies_then_sends_follow_ups() -> None:
    message = _get_message()
    text = "a" * 2000 + "b" * 10

    response_messages = asyncio.run(send_text(message.channel, text, message))

    message.reply.assert_awaited_once_with(
        "a" * 2000, allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS
    )
    message.channel.send.assert_awaited_once_with(
        "b" * 10, allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS
    )
    assert [response.id for response in response_messages] == [1001, 2001]


def test_send_text__not_reply__sends_every_chunk_to_channel() -> None:
    message = _get_message()

    [response_message] = asyncio.run(send_text(message.channel, "moo", None))

    message.reply.assert_not_awaited()
    message.channel.send.assert_awaited_once_with(
        "moo", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS
    )
    assert response_message.id == 2001


def test_send_text__views__attaches_first_to_last_chunk_and_sends_extras() -> None:
    message = _get_message()
    first_view, second_view = _get_view("Create event: Hayride"), _get_view("Delete event: Corn")

    response_messages = asyncio.run(
        send_text(message.channel, "a" * 2000 + "b" * 10, message, [first_view, second_view])
    )

    message.reply.assert_awaited_once_with(
        "a" * 2000, allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS
    )
    assert message.channel.send.await_args_list == [
        call("b" * 10, allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS, view=first_view),
        call("Delete event: Corn", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS, view=second_view),
    ]
    assert len(response_messages) == 2
    assert first_view.message is response_messages[1]
    assert second_view.message is not None


def test_send_text__one_chunk_with_view__attaches_view_to_reply() -> None:
    message = _get_message()
    view = _get_view("Create event")

    [response_message] = asyncio.run(send_text(message.channel, "moo", message, [view]))

    message.reply.assert_awaited_once_with(
        "moo", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS, view=view
    )
    assert view.message is response_message


def test_send_views__sends_each_view_with_its_label() -> None:
    message = _get_message()
    view = _get_view("Create event: Hayride")

    [response_message] = asyncio.run(send_views(message.channel, [view]))

    message.channel.send.assert_awaited_once_with(
        "Create event: Hayride", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS, view=view
    )
    assert view.message is response_message
