import math
import random
from io import BytesIO

from PIL import Image, ImageDraw

from moobot.constants import (
    AGENT_DRAWING_BRUSH_LIMIT,
    AGENT_DRAWING_COLORS,
    AGENT_DRAWING_COMMAND_LIMIT,
    AGENT_DRAWING_COORDINATE_LIMIT,
    AGENT_DRAWING_DISPLAY_SIZE,
    AGENT_DRAWING_MAX_SIZE,
    AGENT_DRAWING_MAX_WHITE_FRACTION,
    AGENT_DRAWING_MIN_SIZE,
)

Point = tuple[float, float]

COMMAND_ARGUMENT_COUNTS = {
    "color": 1,
    "brush": 1,
    "line": 4,
    "curve": 6,
    "rectangle": 4,
    "ellipse": 4,
    "dot": 2,
    "spray": 2,
    "fill": 2,
}


class DrawingError(ValueError):
    pass


def get_commands(program: str) -> list[str]:
    lines = [line.strip() for line in program.splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def get_number(argument: str) -> float:
    try:
        number = float(argument)
    except ValueError:
        raise DrawingError(f"{argument!r} isn't a number")
    if not math.isfinite(number) or abs(number) > AGENT_DRAWING_COORDINATE_LIMIT:
        raise DrawingError(
            f"{argument!r} must be between -{AGENT_DRAWING_COORDINATE_LIMIT} and"
            f" {AGENT_DRAWING_COORDINATE_LIMIT}"
        )
    return number


def get_box(numbers: list[float]) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = numbers
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


def get_curve_points(start: Point, control: Point, end: Point) -> list[Point]:
    length = math.dist(start, control) + math.dist(control, end)
    steps = min(max(round(length / 4), 8), 200)
    points = []
    for step in range(steps + 1):
        t = step / steps
        points.append(
            (
                (1 - t) ** 2 * start[0] + 2 * (1 - t) * t * control[0] + t**2 * end[0],
                (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * control[1] + t**2 * end[1],
            )
        )
    return points


class Drawing:
    def __init__(self, width: int, height: int, seed: str) -> None:
        self.image = Image.new("RGB", (width, height), AGENT_DRAWING_COLORS["white"])
        self.draw = ImageDraw.Draw(self.image)
        self.random = random.Random(seed)
        self.color = AGENT_DRAWING_COLORS["black"]
        self.brush = 3

    def draw_dot(self, point: Point) -> None:
        radius = self.brush / 2
        x, y = point
        if self.brush <= 2:
            self.draw.rectangle((x, y, x + self.brush - 1, y + self.brush - 1), fill=self.color)
        else:
            self.draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=self.color)

    def draw_stroke(self, points: list[Point]) -> None:
        self.draw.line(points, fill=self.color, width=self.brush)
        if self.brush > 2:
            for point in points:
                self.draw_dot(point)

    def draw_spray(self, point: Point) -> None:
        radius = self.brush * 4 + 6
        for _ in range(self.brush * 6 + 20):
            angle = self.random.uniform(0, 2 * math.pi)
            distance = radius * math.sqrt(self.random.random())
            self.draw.point(
                (point[0] + math.cos(angle) * distance, point[1] + math.sin(angle) * distance),
                fill=self.color,
            )

    def fill_area(self, point: Point) -> None:
        x, y = round(point[0]), round(point[1])
        if not (0 <= x < self.image.width and 0 <= y < self.image.height):
            raise DrawingError("that point is off the canvas")
        ImageDraw.floodfill(self.image, (x, y), self.color)

    def run_command(self, command: str) -> None:
        name, *arguments = command.lower().split()
        if name not in COMMAND_ARGUMENT_COUNTS:
            raise DrawingError(
                f"unknown command {name!r}. The only commands are"
                f" {', '.join(COMMAND_ARGUMENT_COUNTS)}"
            )
        if len(arguments) != COMMAND_ARGUMENT_COUNTS[name]:
            raise DrawingError(f"{name} takes {COMMAND_ARGUMENT_COUNTS[name]} argument(s)")
        if name == "color":
            if arguments[0] not in AGENT_DRAWING_COLORS:
                raise DrawingError(
                    f"unknown color {arguments[0]!r}. The only colors are"
                    f" {', '.join(AGENT_DRAWING_COLORS)}"
                )
            self.color = AGENT_DRAWING_COLORS[arguments[0]]
            return
        numbers = [get_number(argument) for argument in arguments]
        match name:
            case "brush":
                if not 1 <= numbers[0] <= AGENT_DRAWING_BRUSH_LIMIT:
                    raise DrawingError(f"brush size must be 1 to {AGENT_DRAWING_BRUSH_LIMIT}")
                self.brush = round(numbers[0])
            case "line":
                self.draw_stroke([(numbers[0], numbers[1]), (numbers[2], numbers[3])])
            case "curve":
                start, control, end = zip(numbers[::2], numbers[1::2])
                self.draw_stroke(get_curve_points(start, control, end))
            case "rectangle":
                self.draw.rectangle(get_box(numbers), outline=self.color, width=self.brush)
            case "ellipse":
                self.draw.ellipse(get_box(numbers), outline=self.color, width=self.brush)
            case "dot":
                self.draw_dot((numbers[0], numbers[1]))
            case "spray":
                self.draw_spray((numbers[0], numbers[1]))
            case "fill":
                self.fill_area((numbers[0], numbers[1]))

    def get_white_fraction(self) -> float:
        pixel_count = self.image.width * self.image.height
        colors = self.image.getcolors(maxcolors=pixel_count) or []
        white = AGENT_DRAWING_COLORS["white"]
        return sum(count for count, color in colors if color == white) / pixel_count

    def get_png(self) -> bytes:
        image = self.image
        scale = AGENT_DRAWING_DISPLAY_SIZE // max(image.width, image.height)
        if scale > 1:
            image = image.resize(
                (image.width * scale, image.height * scale), Image.Resampling.NEAREST
            )
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()


def get_drawing(width: int, height: int, program: str) -> bytes:
    for name, size in (("width", width), ("height", height)):
        if not AGENT_DRAWING_MIN_SIZE <= size <= AGENT_DRAWING_MAX_SIZE:
            raise DrawingError(
                f"the {name} must be {AGENT_DRAWING_MIN_SIZE} to {AGENT_DRAWING_MAX_SIZE} pixels"
            )
    commands = get_commands(program)
    if not commands:
        raise DrawingError("the program has no commands")
    if len(commands) > AGENT_DRAWING_COMMAND_LIMIT:
        raise DrawingError(
            f"the program has {len(commands)} commands, the limit is {AGENT_DRAWING_COMMAND_LIMIT}"
        )
    drawing = Drawing(width, height, program)
    for number, command in enumerate(commands, 1):
        try:
            drawing.run_command(command)
        except DrawingError as error:
            raise DrawingError(f"command {number} ({command!r}): {error}")
    if (white_fraction := drawing.get_white_fraction()) > AGENT_DRAWING_MAX_WHITE_FRACTION:
        raise DrawingError(
            f"{white_fraction:.0%} of the canvas is still plain white. Give the picture a"
            " background (sky, grass, a room, whatever fits) and send the whole program again"
        )
    return drawing.get_png()
