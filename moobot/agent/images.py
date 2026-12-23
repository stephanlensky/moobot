import asyncio
import base64
import logging
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import urlparse

import discord
from discord import Message
from PIL import Image, UnidentifiedImageError

from moobot.constants import (
    AGENT_IMAGE_MAX_BYTES,
    AGENT_IMAGE_MAX_SIZE,
    AGENT_IMAGE_QUALITY,
    AGENT_TURN_IMAGE_LIMIT,
)

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MessageImage:
    message_id: int
    name: str
    url: str


@dataclass(frozen=True)
class TurnImage:
    image: MessageImage
    author: str
    data_url: str


def get_url_name(url: str) -> str:
    return PurePosixPath(urlparse(url).path).name or "image"


def get_message_images(message: Message) -> list[MessageImage]:
    images = [
        MessageImage(message.id, attachment.filename, attachment.url)
        for attachment in message.attachments
        if (attachment.content_type or "").startswith("image/")
        and attachment.size <= AGENT_IMAGE_MAX_BYTES
    ]
    for embed in message.embeds:
        url = (
            embed.image.proxy_url
            or embed.image.url
            or embed.thumbnail.proxy_url
            or embed.thumbnail.url
        )
        if url:
            images.append(MessageImage(message.id, get_url_name(url), url))
    return images


def get_image_data_url(data: bytes) -> str:
    with Image.open(BytesIO(data)) as image:
        image.seek(0)
        converted = image.convert("RGB")
    converted.thumbnail((AGENT_IMAGE_MAX_SIZE, AGENT_IMAGE_MAX_SIZE))
    output = BytesIO()
    converted.save(output, format="JPEG", quality=AGENT_IMAGE_QUALITY)
    return f"data:image/jpeg;base64,{base64.b64encode(output.getvalue()).decode()}"


async def get_turn_image(
    http: discord.http.HTTPClient, image: MessageImage, author: str
) -> TurnImage | None:
    try:
        data = await http.get_from_cdn(image.url)
        if len(data) > AGENT_IMAGE_MAX_BYTES:
            _logger.warning(f"Skipping image {image.url}: {len(data)} bytes is too large")
            return None
        data_url = await asyncio.to_thread(get_image_data_url, data)
    except (discord.HTTPException, UnidentifiedImageError, OSError) as error:
        _logger.warning(f"Skipping image {image.url}: {error}")
        return None
    return TurnImage(image, author, data_url)


async def get_turn_images(
    http: discord.http.HTTPClient, images: list[tuple[MessageImage, str]]
) -> list[TurnImage]:
    turn_images = await asyncio.gather(
        *(get_turn_image(http, image, author) for image, author in images[-AGENT_TURN_IMAGE_LIMIT:])
    )
    return [turn_image for turn_image in turn_images if turn_image is not None]
