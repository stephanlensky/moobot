import re

from agents import TResponseInputItem

from moobot.constants import (
    AGENT_OMITTED_IMAGE_TEXT,
    AGENT_SYSTEM_REMINDER_TAG,
    AGENT_TRANSCRIPT_IMAGE_TURN_LIMIT,
    AGENT_TRANSCRIPT_TURN_LIMIT,
)

SENT_MESSAGE_PATTERN = re.compile(r"Sent as message (\d+)")


def get_system_reminder(text: str) -> str:
    return f"<{AGENT_SYSTEM_REMINDER_TAG}>\n{text}\n</{AGENT_SYSTEM_REMINDER_TAG}>"


def is_user_message(item: TResponseInputItem) -> bool:
    return item.get("role") == "user" and item.get("type", "message") == "message"


def is_transcript_note(item: TResponseInputItem) -> bool:
    content = item.get("content")
    return isinstance(content, str) and content.startswith(f"<{AGENT_SYSTEM_REMINDER_TAG}>")


def get_transcript_start_index(
    transcript: list[TResponseInputItem], turn_limit: int = AGENT_TRANSCRIPT_TURN_LIMIT
) -> int:
    user_message_indexes = [
        index
        for index, item in enumerate(transcript)
        if is_user_message(item) and not is_transcript_note(item)
    ]
    if len(user_message_indexes) <= turn_limit:
        return 0
    return user_message_indexes[-turn_limit]


def get_sent_message_ids(transcript: list[TResponseInputItem]) -> set[int]:
    message_ids = set()
    for item in transcript:
        output = item.get("output")
        if item.get("type") != "function_call_output" or not isinstance(output, str):
            continue
        if match := SENT_MESSAGE_PATTERN.fullmatch(output):
            message_ids.add(int(match.group(1)))
    return message_ids


def remove_image_content(item: TResponseInputItem) -> TResponseInputItem:
    content = item.get("content")
    if not isinstance(content, list):
        return item
    return {
        **item,
        "content": [
            {"type": "input_text", "text": AGENT_OMITTED_IMAGE_TEXT}
            if part.get("type") == "input_image"
            else part
            for part in content
        ],
    }  # type: ignore[return-value]


def remove_old_images(
    transcript: list[TResponseInputItem], turn_limit: int = AGENT_TRANSCRIPT_IMAGE_TURN_LIMIT
) -> list[TResponseInputItem]:
    start_index = get_transcript_start_index(transcript, turn_limit)
    return [remove_image_content(item) for item in transcript[:start_index]] + transcript[
        start_index:
    ]
