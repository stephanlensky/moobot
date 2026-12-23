import asyncio
import base64
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

import discord
from PIL import Image

from moobot.agent.images import (
    MessageImage,
    TurnImage,
    get_image_data_url,
    get_message_images,
    get_turn_images,
)
from moobot.constants import AGENT_IMAGE_MAX_BYTES, AGENT_IMAGE_MAX_SIZE, AGENT_TURN_IMAGE_LIMIT


def _get_image_bytes(width: int, height: int, image_format: str = "PNG") -> bytes:
    output = BytesIO()
    Image.new("RGBA", (width, height), (255, 0, 0, 128)).save(output, format=image_format)
    return output.getvalue()


def _get_data_url_image(data_url: str) -> Image.Image:
    prefix = "data:image/jpeg;base64,"
    assert data_url.startswith(prefix)
    return Image.open(BytesIO(base64.b64decode(data_url.removeprefix(prefix))))


def _get_attachment(filename: str, content_type: str | None, size: int = 100) -> MagicMock:
    attachment = MagicMock(content_type=content_type, size=size, url=f"https://cdn/{filename}")
    attachment.filename = filename
    return attachment


def _get_embed(image_url: str | None = None, thumbnail_url: str | None = None) -> MagicMock:
    embed = MagicMock()
    embed.image.proxy_url = image_url
    embed.image.url = None
    embed.thumbnail.proxy_url = thumbnail_url
    embed.thumbnail.url = None
    return embed


def test_get_message_images__returns_image_attachments_and_embed_images() -> None:
    message = MagicMock(
        id=10,
        attachments=[
            _get_attachment("cow.png", "image/png"),
            _get_attachment("notes.txt", "text/plain"),
            _get_attachment("unknown", None),
            _get_attachment("huge.png", "image/png", AGENT_IMAGE_MAX_BYTES + 1),
        ],
        embeds=[
            _get_embed(image_url="https://media/party.gif?width=100"),
            _get_embed(thumbnail_url="https://media/thumb.jpg"),
            _get_embed(),
        ],
    )

    assert get_message_images(message) == [
        MessageImage(10, "cow.png", "https://cdn/cow.png"),
        MessageImage(10, "party.gif", "https://media/party.gif?width=100"),
        MessageImage(10, "thumb.jpg", "https://media/thumb.jpg"),
    ]


def test_get_image_data_url__large_image__is_resized_to_jpeg() -> None:
    data_url = get_image_data_url(_get_image_bytes(AGENT_IMAGE_MAX_SIZE * 2, AGENT_IMAGE_MAX_SIZE))

    image = _get_data_url_image(data_url)
    assert image.format == "JPEG"
    assert image.size == (AGENT_IMAGE_MAX_SIZE, AGENT_IMAGE_MAX_SIZE // 2)


def test_get_image_data_url__gif__uses_first_frame() -> None:
    image = _get_data_url_image(get_image_data_url(_get_image_bytes(40, 30, "GIF")))

    assert image.size == (40, 30)


def test_get_turn_images__skips_failed_downloads_and_invalid_images() -> None:
    good = MessageImage(1, "good.png", "https://cdn/good.png")
    missing = MessageImage(2, "missing.png", "https://cdn/missing.png")
    invalid = MessageImage(3, "invalid.png", "https://cdn/invalid.png")
    responses = {
        good.url: _get_image_bytes(10, 10),
        invalid.url: b"not an image",
    }

    async def get_from_cdn(url: str) -> bytes:
        if url not in responses:
            raise discord.NotFound(MagicMock(status=404, reason="Not Found"), "Not Found")
        return responses[url]

    http = MagicMock(get_from_cdn=AsyncMock(side_effect=get_from_cdn))

    turn_images = asyncio.run(
        get_turn_images(http, [(good, "Alice"), (missing, "Bob"), (invalid, "Carol")])
    )

    assert [(turn_image.image, turn_image.author) for turn_image in turn_images] == [
        (good, "Alice")
    ]
    assert isinstance(turn_images[0], TurnImage)


def test_get_turn_images__over_limit__keeps_newest_images() -> None:
    images = [
        (MessageImage(index, f"{index}.png", f"https://cdn/{index}.png"), "Alice")
        for index in range(AGENT_TURN_IMAGE_LIMIT + 2)
    ]
    http = MagicMock(get_from_cdn=AsyncMock(return_value=_get_image_bytes(10, 10)))

    turn_images = asyncio.run(get_turn_images(http, images))

    assert [turn_image.image.message_id for turn_image in turn_images] == list(
        range(2, AGENT_TURN_IMAGE_LIMIT + 2)
    )
