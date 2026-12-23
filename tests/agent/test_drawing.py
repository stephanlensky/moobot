import re
from io import BytesIO

import pytest
from PIL import Image

from moobot.agent.drawing import DrawingError, get_commands, get_drawing
from moobot.constants import AGENT_DRAWING_COLORS

BACKGROUND = AGENT_DRAWING_COLORS["sky"]
BLACK = AGENT_DRAWING_COLORS["black"]
RED = AGENT_DRAWING_COLORS["red"]
BACKGROUND_PROGRAM = "color sky\nfill 0 0\ncolor black\n"


def _draw(program: str, width: int = 600, height: int = 600) -> Image.Image:
    drawing = get_drawing(width, height, BACKGROUND_PROGRAM + program)
    return Image.open(BytesIO(drawing)).convert("RGB")


def _count(image: Image.Image, color: tuple[int, int, int]) -> int:
    return image.get_flattened_data().count(color)


def test_get_commands__skips_blank_and_comment_lines() -> None:
    assert get_commands("line 0 0 1 1\n\n  # a cow\n fill 3 3 \n") == ["line 0 0 1 1", "fill 3 3"]


def test_get_drawing__keeps_large_canvas_size() -> None:
    assert _draw("dot 0 0", width=600, height=400).size == (600, 400)


def test_get_drawing__scales_small_canvas_up_with_hard_pixels() -> None:
    image = _draw("brush 1\ndot 0 0", width=64, height=32)

    assert image.size == (512, 256)
    assert image.getpixel((7, 7)) == BLACK
    assert image.getpixel((8, 8)) == BACKGROUND


def test_line__draws_with_brush_size() -> None:
    image = _draw("brush 5\nline 100 300 500 300")

    assert image.getpixel((300, 298)) == BLACK
    assert image.getpixel((300, 302)) == BLACK
    assert image.getpixel((300, 305)) == BACKGROUND


def test_curve__bends_toward_control_point() -> None:
    image = _draw("curve 100 300 300 100 500 300")

    assert image.getpixel((300, 200)) == BLACK
    assert image.getpixel((300, 300)) == BACKGROUND


def test_fill__fills_closed_shape_only() -> None:
    image = _draw("color red\nrectangle 100 100 199 199\nfill 150 150")

    assert image.getpixel((150, 150)) == RED
    assert image.getpixel((300, 300)) == BACKGROUND
    assert _count(image, RED) == 100 * 100


def test_fill__open_shape__fills_whole_canvas() -> None:
    image = _draw("line 100 100 100 200\ncolor red\nfill 150 150")

    assert image.getpixel((5, 5)) == RED
    assert image.getpixel((100, 150)) == BLACK


def test_ellipse__draws_outline() -> None:
    image = _draw("ellipse 100 100 300 300")

    assert image.getpixel((200, 101)) == BLACK
    assert image.getpixel((200, 200)) == BACKGROUND


def test_spray__is_the_same_for_the_same_program() -> None:
    program = "color red\nspray 300 300"

    sprayed = _count(_draw(program), RED)

    assert sprayed > 0
    assert _count(_draw(program), RED) == sprayed


@pytest.mark.parametrize(
    ("program", "message"),
    [
        ("", "the program has no commands"),
        ("dot 1 1\nspin 1", "command 2 ('spin 1'): unknown command 'spin'"),
        ("line 1 2 3", "command 1 ('line 1 2 3'): line takes 4 argument(s)"),
        ("dot far 1", "command 1 ('dot far 1'): 'far' isn't a number"),
        ("dot 99999 1", "'99999' must be between -10000 and 10000"),
        ("dot nan 1", "'nan' must be between"),
        ("color mauve", "unknown color 'mauve'"),
        ("brush 0", "brush size must be 1 to 40"),
        ("fill 600 10", "that point is off the canvas"),
        ("dot 1 1\n" * 301, "the program has 301 commands, the limit is 300"),
    ],
)
def test_get_drawing__invalid_program__raises(program: str, message: str) -> None:
    with pytest.raises(DrawingError, match=re.escape(message)):
        get_drawing(600, 600, program)


def test_get_drawing__mostly_white_canvas__raises() -> None:
    with pytest.raises(DrawingError, match="91% of the canvas is still plain white"):
        get_drawing(100, 100, "rectangle 0 0 29 29\ncolor red\nfill 10 10")


def test_get_drawing__white_at_limit__is_allowed() -> None:
    assert get_drawing(100, 100, "rectangle 0 0 49 49\ncolor red\nfill 10 10")


@pytest.mark.parametrize(("width", "height"), [(31, 100), (100, 801)])
def test_get_drawing__canvas_size_out_of_bounds__raises(width: int, height: int) -> None:
    with pytest.raises(DrawingError, match="must be 32 to 800 pixels"):
        get_drawing(width, height, "dot 1 1")
