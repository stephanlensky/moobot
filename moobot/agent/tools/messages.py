from typing import Annotated

from agents import RunContextWrapper, function_tool

from moobot.agent.context import AgentContext, SentMessage
from moobot.agent.messages import send_text
from moobot.constants import AGENT_SEND_MESSAGE_LIMIT


async def send_message_text(context: AgentContext, text: str) -> str:
    async with context.send_lock:
        if len(context.sent_messages) >= AGENT_SEND_MESSAGE_LIMIT:
            return (
                f"Error: you already sent {AGENT_SEND_MESSAGE_LIMIT} messages this turn, which is"
                ' the limit. Nothing was sent. Say "Done." now.'
            )
        if not text.strip():
            return "Error: the message is empty. Nothing was sent."
        response_messages = await send_text(
            context.message, text, not context.sent_messages, context.get_unsent_views()
        )
        message_id = response_messages[-1].id
        context.sent_messages.append(SentMessage(id=message_id, text=text))
        return f"Sent as message {message_id}"


@function_tool(
    description_override=(
        "Send a message to the channel. This is the only way the user sees anything you say. The"
        " first message of your turn replies to the user's message. At most"
        f" {AGENT_SEND_MESSAGE_LIMIT} messages per turn. Buttons from create_event, update_event,"
        " delete_event, start_calendar_sync and stop_calendar_sync are attached to the next"
        " message you send."
    )
)
async def send_message(
    context: RunContextWrapper[AgentContext],
    text: Annotated[str, "The message text, in Discord markdown."],
) -> str:
    return await send_message_text(context.context, text)
