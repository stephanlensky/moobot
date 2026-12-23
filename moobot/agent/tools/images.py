import base64
from io import BytesIO
from typing import Annotated

import openai
from agents import RunContextWrapper, function_tool
from discord import File

from moobot.agent.context import AgentContext
from moobot.agent.model import get_client
from moobot.agent.tools.messages import get_send_error, send_message_text
from moobot.constants import AGENT_IMAGE_NAME, AGENT_SEND_MESSAGE_LIMIT
from moobot.settings import get_settings

settings = get_settings()


def get_image_filename(image: bytes) -> str:
    if image.startswith(b"\xff\xd8\xff"):
        return f"{AGENT_IMAGE_NAME}.jpg"
    if image[8:12] == b"WEBP":
        return f"{AGENT_IMAGE_NAME}.webp"
    return f"{AGENT_IMAGE_NAME}.png"


async def get_image(prompt: str) -> bytes:
    response = await get_client().images.generate(
        model=settings.agent_image_model, prompt=prompt, n=1
    )
    if not response.data or not response.data[0].b64_json:
        raise ValueError("the image model didn't return an image")
    return base64.b64decode(response.data[0].b64_json)


async def send_generated_image(
    context: AgentContext, prompt: str, text: str | None = None, channel_id: int | None = None
) -> str:
    if channel_id is None:
        channel_id = context.channel_id
    if not prompt.strip():
        return "Error: the prompt is empty. Nothing was sent."
    if error := get_send_error(context, channel_id):
        return error
    try:
        image = await get_image(prompt)
    except (openai.APIError, ValueError) as error:
        return f"Error: couldn't generate the image: {error}. Nothing was sent."
    return await send_message_text(
        context,
        text or "",
        channel_id,
        files=[File(BytesIO(image), filename=get_image_filename(image))],
        sent_text=f"{text or ''}\n[image: {prompt}]".strip(),
    )


@function_tool(
    description_override=(
        "Generate an image from a prompt and send it as a message, with optional text. It goes to"
        " the current channel unless you pass channel_id. It counts as one of your"
        f" {AGENT_SEND_MESSAGE_LIMIT} send_message messages for the turn, and the image message"
        " is a reply to the user just like send_message, so you don't need a separate"
        " send_message for it. Only use it when a user asks for an image."
    )
)
async def generate_image(
    context: RunContextWrapper[AgentContext],
    prompt: Annotated[
        str,
        "A detailed description of the image to generate: subject, setting, style and mood.",
    ],
    text: Annotated[
        str | None,
        "Text to send with the image, in Discord markdown and your usual voice.",
    ] = None,
    channel_id: Annotated[
        int | None,
        "The id of another channel to post in, from get_channels. Only pass it when a user asks"
        " you to post somewhere else. Leave it out to send in the current channel.",
    ] = None,
) -> str:
    return await send_generated_image(context.context, prompt, text, channel_id)
