import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import discord

from moobot.agent.history import (
    get_channel_context,
    get_context_message_content,
    get_message_content,
    get_replied_message,
)
from moobot.agent.images import MessageImage
from moobot.agent.prompts import ChannelMessage
from moobot.constants import AGENT_CONTEXT_MESSAGE_LIMIT

BOT_USER_ID = 999
CREATED_AT = datetime(2026, 10, 25, 12, 0, tzinfo=UTC)


def _get_user(user_id: int, display_name: str) -> MagicMock:
    user = MagicMock(id=user_id, display_name=display_name)
    user.name = display_name.lower()
    return user


BOT_USER = _get_user(BOT_USER_ID, "Moobot")
ALICE = _get_user(1, "Alice")
BOB = _get_user(2, "Bob")


def _get_message(
    message_id: int,
    author: MagicMock,
    content: str,
    mentions: list[MagicMock] | None = None,
    created_at: datetime = CREATED_AT,
    reactions: list[MagicMock] | None = None,
) -> MagicMock:
    return MagicMock(
        spec=discord.Message,
        id=message_id,
        author=author,
        content=content,
        mentions=mentions or [],
        created_at=created_at,
        reactions=reactions or [],
    )


async def _iterate(messages: list[MagicMock]) -> AsyncIterator[MagicMock]:
    for message in messages:
        yield message


async def _raise_forbidden() -> AsyncIterator[MagicMock]:
    raise discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "Missing Access")
    yield


def _get_channel(messages: list[MagicMock]) -> MagicMock:
    channel = MagicMock()
    channel.history = MagicMock(return_value=_iterate(messages))
    return channel


def test_get_message_content__strips_bot_mention_and_formats_user_mentions() -> None:
    message = _get_message(
        1, ALICE, "<@999> ask <@!2> about   the hayride <@999>", mentions=[BOT_USER, BOB]
    )

    assert get_message_content(message, BOT_USER) == "ask @Bob (<@2>) about   the hayride"


def test_get_message_content__strips_bot_role_mention() -> None:
    bot_role = MagicMock(id=555)
    bot_role.tags.bot_id = BOT_USER_ID
    message = _get_message(1, ALICE, "<@&555> hi", mentions=[])
    message.role_mentions = [bot_role]

    assert get_message_content(message, BOT_USER) == "hi"


def test_get_context_message_content__names_bot_mention() -> None:
    message = _get_message(1, ALICE, "<@999> ask <@2> about it", mentions=[BOT_USER, BOB])

    assert get_context_message_content(message, BOT_USER) == "@Moobot ask @Bob (<@2>) about it"


def test_get_channel_context__filters_and_orders_oldest_first() -> None:
    before = _get_message(20, ALICE, "<@999> what do you think?", mentions=[BOT_USER])
    channel = _get_channel(
        [
            _get_message(15, BOB, "see you there"),
            _get_message(14, BOT_USER, "moo!"),
            _get_message(13, ALICE, ""),
            _get_message(12, ALICE, "<@999> moo?", mentions=[BOT_USER]),
            _get_message(11, ALICE, "hayride at 6?"),
            _get_message(10, BOB, "already seen"),
            _get_message(9, BOB, "also already seen"),
        ]
    )

    channel_messages = asyncio.run(get_channel_context(channel, before, 10, {14}, BOT_USER))

    assert channel_messages == [
        ChannelMessage(
            id=11,
            author_name="Alice",
            author_username="alice",
            author_id=1,
            created_at=CREATED_AT,
            content="hayride at 6?",
        ),
        ChannelMessage(
            id=12,
            author_name="Alice",
            author_username="alice",
            author_id=1,
            created_at=CREATED_AT,
            content="@Moobot moo?",
        ),
        ChannelMessage(
            id=15,
            author_name="Bob",
            author_username="bob",
            author_id=2,
            created_at=CREATED_AT,
            content="see you there",
        ),
    ]
    channel.history.assert_called_once_with(limit=AGENT_CONTEXT_MESSAGE_LIMIT, before=before)


def test_get_channel_context__bot_message_not_in_transcript__is_included() -> None:
    before = _get_message(20, ALICE, "<@999> who's winning?", mentions=[BOT_USER])
    channel = _get_channel(
        [
            _get_message(12, BOT_USER, "already in the transcript"),
            _get_message(11, BOT_USER, "poll: pizza or tacos?"),
        ]
    )

    channel_messages = asyncio.run(get_channel_context(channel, before, None, {12}, BOT_USER))

    assert channel_messages == [
        ChannelMessage(
            id=11,
            author_name="Moobot",
            author_username="moobot",
            author_id=BOT_USER_ID,
            created_at=CREATED_AT,
            content="poll: pizza or tacos?",
        )
    ]


def test_get_channel_context__no_last_seen__returns_all_messages() -> None:
    before = _get_message(20, ALICE, "<@999> hi", mentions=[BOT_USER])
    channel = _get_channel([_get_message(2, BOB, "second"), _get_message(1, ALICE, "first")])

    channel_messages = asyncio.run(get_channel_context(channel, before, None, set(), BOT_USER))

    assert [m.content for m in channel_messages] == ["first", "second"]


def test_get_channel_context__old_messages__are_included() -> None:
    before = _get_message(20, ALICE, "<@999> hi", mentions=[BOT_USER])
    channel = _get_channel(
        [
            _get_message(2, BOB, "recent", created_at=CREATED_AT - timedelta(hours=1)),
            _get_message(1, ALICE, "old", created_at=CREATED_AT - timedelta(days=3)),
        ]
    )

    channel_messages = asyncio.run(get_channel_context(channel, before, None, set(), BOT_USER))

    assert [m.content for m in channel_messages] == ["old", "recent"]


def test_get_channel_context__forbidden__returns_no_messages() -> None:
    before = _get_message(20, ALICE, "<@999> hi", mentions=[BOT_USER])
    channel = MagicMock()
    channel.history = MagicMock(return_value=_raise_forbidden())

    assert asyncio.run(get_channel_context(channel, before, None, set(), BOT_USER)) == []


def test_get_channel_context__reactions__includes_emoji_counts() -> None:
    before = _get_message(20, ALICE, "<@999> who's winning?", mentions=[BOT_USER])
    reactions = [MagicMock(emoji="🍕", count=3), MagicMock(emoji="🌮", count=1)]
    channel = _get_channel([_get_message(11, BOB, "pizza or tacos?", reactions=reactions)])

    [channel_message] = asyncio.run(get_channel_context(channel, before, None, set(), BOT_USER))

    assert channel_message.id == 11
    assert channel_message.reactions == ["🍕 3", "🌮 1"]


def test_get_channel_context__image_only_message__is_included_with_images() -> None:
    before = _get_message(20, ALICE, "<@999> what is this?", mentions=[BOT_USER])
    image_message = _get_message(11, BOB, "")
    attachment = MagicMock(content_type="image/png", size=100, url="https://cdn/cow.png")
    attachment.filename = "cow.png"
    image_message.attachments = [attachment]
    channel = _get_channel([image_message])

    [channel_message] = asyncio.run(get_channel_context(channel, before, None, set(), BOT_USER))

    assert channel_message.content == ""
    assert channel_message.images == [MessageImage(11, "cow.png", "https://cdn/cow.png")]


def _get_reply(replied_message_id: int, resolved: MagicMock | None) -> MagicMock:
    message = _get_message(30, ALICE, "<@999> what is this?", mentions=[BOT_USER])
    message.channel.id = 5
    message.reference = MagicMock(
        type=discord.MessageReferenceType.reply,
        message_id=replied_message_id,
        channel_id=5,
        resolved=resolved,
    )
    return message


def test_get_replied_message__resolved_reply__returns_replied_message() -> None:
    message = _get_reply(11, _get_message(11, BOB, "look <@999>", mentions=[BOT_USER]))

    replied_message = asyncio.run(get_replied_message(message, BOT_USER))

    assert replied_message == ChannelMessage(
        id=11,
        author_name="Bob",
        author_username="bob",
        author_id=2,
        created_at=CREATED_AT,
        content="look @Moobot",
    )
    message.channel.fetch_message.assert_not_called()


def test_get_replied_message__unresolved_reply__fetches_replied_message() -> None:
    message = _get_reply(11, None)
    message.channel.fetch_message = AsyncMock(return_value=_get_message(11, BOB, "old news"))

    replied_message = asyncio.run(get_replied_message(message, BOT_USER))

    assert replied_message is not None
    assert replied_message.content == "old news"
    message.channel.fetch_message.assert_awaited_once_with(11)


def test_get_replied_message__fetch_fails__returns_none() -> None:
    message = _get_reply(11, None)
    message.channel.fetch_message = AsyncMock(
        side_effect=discord.NotFound(MagicMock(status=404, reason="Not Found"), "Unknown Message")
    )

    assert asyncio.run(get_replied_message(message, BOT_USER)) is None


def test_get_replied_message__not_a_reply__returns_none() -> None:
    message = _get_reply(11, _get_message(11, BOB, "forwarded"))
    message.reference.type = discord.MessageReferenceType.forward
    no_reference = _get_message(31, ALICE, "<@999> hi", mentions=[BOT_USER])
    no_reference.reference = None

    assert asyncio.run(get_replied_message(message, BOT_USER)) is None
    assert asyncio.run(get_replied_message(no_reference, BOT_USER)) is None
