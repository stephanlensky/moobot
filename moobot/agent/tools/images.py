import asyncio
from io import BytesIO
from typing import Annotated

from agents import RunContextWrapper, function_tool
from discord import File

from moobot.agent.context import AgentContext
from moobot.agent.drawing import DrawingError, get_drawing
from moobot.agent.tools.messages import get_send_error, send_message_text
from moobot.constants import (
    AGENT_DRAWING_BRUSH_LIMIT,
    AGENT_DRAWING_COLORS,
    AGENT_DRAWING_COMMAND_LIMIT,
    AGENT_DRAWING_MAX_SIZE,
    AGENT_DRAWING_MAX_WHITE_FRACTION,
    AGENT_DRAWING_MIN_SIZE,
    AGENT_IMAGE_FILENAME,
    AGENT_SEND_MESSAGE_LIMIT,
)


async def send_drawing(
    context: AgentContext,
    subject: str,
    width: int,
    height: int,
    program: str,
    text: str | None = None,
    channel_id: int | None = None,
) -> str:
    if channel_id is None:
        channel_id = context.channel_id
    if error := get_send_error(context, channel_id):
        return error
    try:
        image = await asyncio.to_thread(get_drawing, width, height, program)
    except DrawingError as error:
        return f"Error: couldn't draw the image: {error}. Nothing was sent."
    return await send_message_text(
        context,
        text or "",
        channel_id,
        files=[File(BytesIO(image), filename=AGENT_IMAGE_FILENAME)],
        sent_text=f"{text or ''}\n[drawing: {subject}]".strip(),
    )


@function_tool(
    description_override=(
        "Draw a picture in a tiny paint program and send it as a message, with optional text. It"
        " goes to the current channel unless you pass channel_id. It counts as one of your"
        f" {AGENT_SEND_MESSAGE_LIMIT} send_message messages for the turn, and the image message"
        " is a reply to the user just like send_message, so you don't need a separate"
        " send_message for it. Only use it when a user asks for an image.\n\n"
        "The canvas starts white. Coordinates are pixels, with 0 0 at the top left corner, x"
        " going right and y going down. The brush starts black with size 3. Write one command"
        f" per line, at most {AGENT_DRAWING_COMMAND_LIMIT} commands. Lines starting with # are"
        " ignored. These are the only commands:\n"
        f"- color <name>: one of {', '.join(AGENT_DRAWING_COLORS)}\n"
        f"- brush <size>: brush size, 1 to {AGENT_DRAWING_BRUSH_LIMIT} pixels\n"
        "- line <x1> <y1> <x2> <y2>: a straight stroke\n"
        "- curve <x1> <y1> <cx> <cy> <x2> <y2>: a stroke from x1 y1 to x2 y2 that bends toward"
        " the control point cx cy\n"
        "- rectangle <x1> <y1> <x2> <y2>: a rectangle outline between two corners\n"
        "- ellipse <x1> <y1> <x2> <y2>: an ellipse outline inside that box\n"
        "- dot <x> <y>: a single dab of the brush\n"
        "- spray <x> <y>: a puff of spray paint\n"
        "- fill <x> <y>: paint bucket, fills the area of the same color around x y\n"
        "There is no text command: any words have to be drawn letter by letter with strokes.\n\n"
        "Give every picture a background instead of leaving the subject floating on white: sky"
        " and grass, a room, a starry night, a party, whatever fits the scene. A drawing that"
        f" leaves more than {AGENT_DRAWING_MAX_WHITE_FRACTION:.0%} of the canvas plain white is"
        " rejected."
    )
)
async def draw_image(
    context: RunContextWrapper[AgentContext],
    subject: Annotated[str, "What you're drawing, in a few words."],
    width: Annotated[
        int, f"Canvas width in pixels, {AGENT_DRAWING_MIN_SIZE} to {AGENT_DRAWING_MAX_SIZE}."
    ],
    height: Annotated[
        int, f"Canvas height in pixels, {AGENT_DRAWING_MIN_SIZE} to {AGENT_DRAWING_MAX_SIZE}."
    ],
    program: Annotated[str, "The drawing commands, one per line."],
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
    return await send_drawing(context.context, subject, width, height, program, text, channel_id)
