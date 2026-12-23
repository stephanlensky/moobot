from collections.abc import Sequence
from typing import Annotated

from agents import RunContextWrapper, function_tool
from discord import File, Message

from moobot.agent.context import AgentContext, SentMessage
from moobot.agent.messages import send_text
from moobot.agent.tools.channels import get_channel_error, get_sendable_channel
from moobot.constants import AGENT_SEND_MESSAGE_LIMIT


async def send_channel_text(
    context: AgentContext, text: str, channel_id: int, files: Sequence[File] = ()
) -> list[Message] | None:
    if channel_id == context.channel_id:
        await context.stop_typing()
        return await send_text(
            context.message.channel,
            text,
            context.get_reply_to(),
            context.get_unsent_views(),
            files,
        )
    channel = get_sendable_channel(context, channel_id)
    if channel is None:
        return None
    return await send_text(channel, text, None, files=files)


def get_send_error(context: AgentContext, channel_id: int) -> str | None:
    if len(context.sent_messages) >= AGENT_SEND_MESSAGE_LIMIT:
        return (
            f"Error: you already sent {AGENT_SEND_MESSAGE_LIMIT} messages this turn, which is"
            ' the limit. Nothing was sent. Say "Done." now.'
        )
    if channel_id != context.channel_id and get_sendable_channel(context, channel_id) is None:
        return f"{get_channel_error(channel_id)} Nothing was sent."
    return None


async def send_message_text(
    context: AgentContext,
    text: str,
    channel_id: int | None = None,
    files: Sequence[File] = (),
    sent_text: str | None = None,
) -> str:
    if channel_id is None:
        channel_id = context.channel_id
    async with context.send_lock:
        if error := get_send_error(context, channel_id):
            return error
        if not text.strip() and not files:
            return "Error: the message is empty. Nothing was sent."
        response_messages = await send_channel_text(context, text, channel_id, files)
        if response_messages is None:
            return f"{get_channel_error(channel_id)} Nothing was sent."
        message_id = response_messages[-1].id
        context.sent_messages.append(
            SentMessage(id=message_id, channel_id=channel_id, text=sent_text or text)
        )
        return f"Sent as message {message_id}"


@function_tool(
    description_override=(
        "Send a message. This is the only way the user sees anything you say. It goes to the"
        " current channel unless you pass channel_id. The first message of your turn in the"
        f" current channel replies to the user's message. At most {AGENT_SEND_MESSAGE_LIMIT}"
        " messages per turn across all channels. Buttons from create_event, update_event,"
        " delete_event, start_calendar_sync and stop_calendar_sync are attached to the next"
        " message you send in the current channel."
    )
)
async def send_message(
    context: RunContextWrapper[AgentContext],
    text: Annotated[str, "The message text, in Discord markdown."],
    channel_id: Annotated[
        int | None,
        "The id of another channel to post in, from get_channels. Only pass it when a user asks"
        " you to post somewhere else. Leave it out to send in the current channel.",
    ] = None,
) -> str:
    return await send_message_text(context.context, text, channel_id)
