from agents import TResponseInputItem

from moobot.constants import (
    AGENT_SYSTEM_REMINDER_TAG,
    AGENT_TRANSCRIPT_TURN_LIMIT,
)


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
