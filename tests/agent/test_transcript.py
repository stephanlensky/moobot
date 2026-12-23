from agents import TResponseInputItem

from moobot.agent.transcript import (
    get_sent_message_ids,
    get_system_reminder,
    get_transcript_start_index,
    is_transcript_note,
    is_user_message,
    remove_old_images,
)
from moobot.constants import AGENT_OMITTED_IMAGE_TEXT, AGENT_SEND_MESSAGE_REMINDER

NOTE = get_system_reminder("Button update: Alice created the event")
REMINDER = get_system_reminder(AGENT_SEND_MESSAGE_REMINDER)


def _get_turn_items(index: int) -> list[TResponseInputItem]:
    return [
        {"role": "user", "content": f"question {index}"},
        {
            "type": "reasoning",
            "id": f"rs_{index}",
            "summary": [{"type": "summary_text", "text": "look it up"}],
        },
        {
            "type": "function_call",
            "call_id": f"call_{index}",
            "name": "get_events",
            "arguments": "{}",
        },
        {"type": "function_call_output", "call_id": f"call_{index}", "output": "[]"},
        {
            "type": "message",
            "id": f"msg_{index}",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": f"answer {index}", "annotations": []}],
        },
    ]


def _get_transcript(turn_count: int) -> list[TResponseInputItem]:
    return [item for index in range(turn_count) for item in _get_turn_items(index)]


def test_is_user_message__detects_only_user_messages() -> None:
    items = _get_turn_items(0)

    assert [is_user_message(item) for item in items] == [True, False, False, False, False]
    assert is_user_message({"type": "message", "role": "user", "content": "hi"})


def test_get_transcript_start_index__within_limit__keeps_everything() -> None:
    assert get_transcript_start_index(_get_transcript(3), turn_limit=3) == 0
    assert get_transcript_start_index([], turn_limit=3) == 0


def test_get_transcript_start_index__over_limit__starts_at_user_message() -> None:
    transcript = _get_transcript(5)

    start_index = get_transcript_start_index(transcript, turn_limit=2)

    assert start_index == 15
    assert transcript[start_index:] == [*_get_turn_items(3), *_get_turn_items(4)]


def test_get_transcript_start_index__keeps_tool_calls_with_outputs() -> None:
    transcript = _get_transcript(4)

    trimmed = transcript[get_transcript_start_index(transcript, turn_limit=3) :]

    call_ids = [item.get("call_id") for item in trimmed if item.get("type") == "function_call"]
    output_call_ids = [
        item.get("call_id") for item in trimmed if item.get("type") == "function_call_output"
    ]
    assert call_ids == output_call_ids == ["call_1", "call_2", "call_3"]
    assert is_user_message(trimmed[0])


def test_is_transcript_note__detects_only_notes() -> None:
    assert is_transcript_note({"role": "user", "content": NOTE})
    assert is_transcript_note({"role": "user", "content": REMINDER})
    assert not is_transcript_note({"role": "user", "content": "Button update: Alice created it"})
    assert not is_transcript_note({"role": "user", "content": "question 0"})
    assert not is_transcript_note(_get_turn_items(0)[4])


def test_get_transcript_start_index__notes__do_not_count_as_turns() -> None:
    note: TResponseInputItem = {"role": "user", "content": NOTE}
    transcript = [*_get_turn_items(0), note, *_get_turn_items(1), note, *_get_turn_items(2)]

    assert get_transcript_start_index(transcript, turn_limit=3) == 0
    assert get_transcript_start_index(transcript, turn_limit=2) == 6


def test_get_transcript_start_index__reminders__do_not_count_as_turns() -> None:
    reminder: TResponseInputItem = {"role": "user", "content": REMINDER}
    transcript = [*_get_turn_items(0), reminder, *_get_turn_items(1), reminder]

    assert is_transcript_note(reminder)
    assert get_transcript_start_index(transcript, turn_limit=2) == 0
    assert get_transcript_start_index(transcript, turn_limit=1) == 6


def test_get_system_reminder__wraps_text_in_tags() -> None:
    assert get_system_reminder("moo") == "<system-reminder>\nmoo\n</system-reminder>"


def test_get_sent_message_ids__returns_ids_from_send_message_outputs() -> None:
    transcript: list[TResponseInputItem] = [
        *_get_turn_items(0),
        {"type": "function_call_output", "call_id": "call_a", "output": "Sent as message 1001"},
        {
            "type": "function_call_output",
            "call_id": "call_b",
            "output": "Error: the message is empty.",
        },
        {"role": "user", "content": "Sent as message 2002"},
        {"type": "function_call_output", "call_id": "call_c", "output": "Sent as message 3003"},
    ]

    assert get_sent_message_ids(transcript) == {1001, 3003}


def _get_image_turn(index: int) -> TResponseInputItem:
    return {
        "role": "user",
        "content": [
            {"type": "input_text", "text": f"question {index}"},
            {"type": "input_image", "image_url": f"data:{index}", "detail": "auto"},
        ],
    }


def test_remove_old_images__replaces_images_before_recent_turns() -> None:
    transcript = [_get_image_turn(0), *_get_turn_items(1), _get_image_turn(2), _get_image_turn(3)]

    assert remove_old_images(transcript, 2) == [
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "question 0"},
                {"type": "input_text", "text": AGENT_OMITTED_IMAGE_TEXT},
            ],
        },
        *_get_turn_items(1),
        _get_image_turn(2),
        _get_image_turn(3),
    ]


def test_remove_old_images__within_limit__keeps_images() -> None:
    transcript = [_get_image_turn(0), _get_image_turn(1)]

    assert remove_old_images(transcript, 2) == transcript
