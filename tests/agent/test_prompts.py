from datetime import UTC, datetime

from pytest_mock import MockerFixture

from moobot.agent.images import MessageImage, TurnImage
from moobot.agent.prompts import ChannelMessage, get_instructions, get_turn_content, get_turn_input
from moobot.constants import AGENT_OMITTED_IMAGE_TEXT

CHANNEL = {"id": 5, "name": "general", "channel": "<#5>", "category": None, "event": None}
CHANNEL_SECTION = (
    "The channel you're in, where your messages go unless you pass a channel_id:\n"
    "<current_channel>\n"
    '{"id": 5, "name": "general", "channel": "<#5>", "category": null, "event": null}\n'
    "</current_channel>\n"
    "\n"
)


def test_get_instructions__includes_current_time_and_timezone(mocker: MockerFixture) -> None:
    now = datetime(2026, 10, 25, 14, 30)  # noqa: DTZ001
    mocker.patch("moobot.agent.prompts.local_now", return_value=now)

    instructions = get_instructions()

    assert "Sun. October 25, 2026 2:30 PM (America/New_York)" in instructions


def test_get_turn_input__no_channel_messages__only_includes_channel_and_message() -> None:
    turn_input = get_turn_input(CHANNEL, [], "Alice", "alice", 123, "when is the hayride?")

    assert turn_input == (
        CHANNEL_SECTION
        + "The message to reply to, from Alice (@alice, <@123>):\n<message>\nwhen is the hayride?\n</message>"
    )


def test_get_turn_input__channel_messages__includes_context_before_message() -> None:
    channel_messages = [
        ChannelMessage(
            11, "Bob", "bob", 2, datetime(2026, 10, 25, 18, 1, tzinfo=UTC), "hayride anyone?"
        ),
        ChannelMessage(
            12,
            "Carol",
            "carol",
            3,
            datetime(2026, 10, 25, 18, 3, tzinfo=UTC),
            "maybe!",
            ["🍕 3", "🌮 1"],
        ),
    ]

    turn_input = get_turn_input(
        CHANNEL, channel_messages, "Alice", "alice", 123, "when is the hayride?"
    )

    assert turn_input == (
        CHANNEL_SECTION
        + "Recent channel messages, oldest first. Background only, don't reply to these:\n"
        "<channel_context>\n"
        "[Sun. October 25, 2026 2:01 PM] (message 11) Bob (@bob, <@2>): hayride anyone?\n"
        "[Sun. October 25, 2026 2:03 PM] (message 12) Carol (@carol, <@3>): maybe!"
        " [reactions: 🍕 3, 🌮 1]\n"
        "</channel_context>\n"
        "\n"
        "The message to reply to, from Alice (@alice, <@123>):\n"
        "<message>\nwhen is the hayride?\n</message>"
    )


def test_get_turn_input__event__includes_event_before_channel_messages() -> None:
    channel_messages = [
        ChannelMessage(
            11, "Bob", "bob", 2, datetime(2026, 10, 25, 18, 1, tzinfo=UTC), "hayride anyone?"
        ),
    ]
    event = {"id": 7, "name": "Hayride", "location": "Mapleview Farm"}

    turn_input = get_turn_input(
        CHANNEL, channel_messages, "Alice", "alice", 123, "when do we leave?", event
    )

    assert turn_input == (
        CHANNEL_SECTION
        + "This channel is the private channel for this event, current as of this message:\n"
        "<event_context>\n"
        '{"id": 7, "name": "Hayride", "location": "Mapleview Farm"}\n'
        "</event_context>\n"
        "\n"
        "Recent channel messages, oldest first. Background only, don't reply to these:\n"
        "<channel_context>\n"
        "[Sun. October 25, 2026 2:01 PM] (message 11) Bob (@bob, <@2>): hayride anyone?\n"
        "</channel_context>\n"
        "\n"
        "The message to reply to, from Alice (@alice, <@123>):\n"
        "<message>\nwhen do we leave?\n</message>"
    )


def test_get_instructions__explains_transcript_notes() -> None:
    instructions = get_instructions()

    assert 'a system reminder starting with "Button update:"' in instructions
    assert "authoritative record" in instructions


def test_get_instructions__explains_send_message() -> None:
    instructions = get_instructions()

    assert "The user only sees messages you send with the send_message tool" in instructions
    assert "at most 30 messages per turn" in instructions
    assert "An image from draw_image counts as one of them" in instructions
    assert "you're proud of every picture" in instructions
    assert '"mrw at the party"' in instructions
    assert "Every picture needs a background" in instructions
    assert "Only give the details someone actually asked about" in instructions
    assert "Never apologize for a drawing" in instructions
    assert 'end your turn by writing just "Done." without calling any tools' in instructions
    assert "Anything inside <system-reminder> tags comes from the system" in instructions


def test_get_instructions__explains_channels() -> None:
    instructions = get_instructions()

    assert "Every event gets its own private channel" in instructions
    assert "get_channels" in instructions
    assert "Only post in another channel when a user asks you to" in instructions
    assert "pass that channel's id as channel_id to both send_message and add_reactions" in (
        instructions
    )


def test_get_turn_input__images__lists_image_names() -> None:
    channel_messages = [
        ChannelMessage(
            11,
            "Bob",
            "bob",
            2,
            datetime(2026, 10, 25, 18, 1, tzinfo=UTC),
            "",
            images=[MessageImage(11, "barn.png", "https://cdn/barn.png")],
        )
    ]

    turn_input = get_turn_input(
        CHANNEL,
        channel_messages,
        "Alice",
        "alice",
        123,
        "what is this?",
        images=[MessageImage(12, "cow.jpg", "https://cdn/cow.jpg")],
    )

    assert "Bob (@bob, <@2>): [images: barn.png]" in turn_input
    assert turn_input.endswith("<message>\nwhat is this? [images: cow.jpg]\n</message>")


def test_get_turn_content__no_images__returns_prompt() -> None:
    assert get_turn_content("hi", []) == "hi"


def test_get_turn_content__images__labels_each_image_after_prompt() -> None:
    image = TurnImage(
        MessageImage(12, "cow.jpg", "https://cdn/cow.jpg"),
        "Alice (@alice, <@123>)",
        "data:image/jpeg;base64,abc",
    )

    assert get_turn_content("hi", [image]) == [
        {"type": "input_text", "text": "hi"},
        {"type": "input_text", "text": "Image cow.jpg from message 12 by Alice (@alice, <@123>):"},
        {"type": "input_image", "image_url": "data:image/jpeg;base64,abc", "detail": "auto"},
    ]


def test_get_instructions__explains_images() -> None:
    instructions = get_instructions()

    assert "You can see images people post." in instructions
    assert AGENT_OMITTED_IMAGE_TEXT in instructions


def test_get_turn_input__replied_message__includes_it_before_message() -> None:
    replied_message = ChannelMessage(
        11,
        "Bob",
        "bob",
        2,
        datetime(2026, 10, 25, 18, 1, tzinfo=UTC),
        "",
        images=[MessageImage(11, "barn.png", "https://cdn/barn.png")],
    )

    turn_input = get_turn_input(
        CHANNEL, [], "Alice", "alice", 123, "what is this?", replied_message=replied_message
    )

    assert turn_input == (
        CHANNEL_SECTION + "The message to reply to is a Discord reply to this message:\n"
        "<replied_message>\n"
        "[Sun. October 25, 2026 2:01 PM] (message 11) Bob (@bob, <@2>): [images: barn.png]\n"
        "</replied_message>\n"
        "\n"
        "The message to reply to, from Alice (@alice, <@123>):\n"
        "<message>\nwhat is this?\n</message>"
    )
