"""Choosing between the sizes in which a website has a wallpaper."""

from __future__ import annotations


# Where Windows cuts a picture that has another shape than the screen, as measured: 0 is all at the end, 1 all at the start.
# It centers a wide one, but of a tall one it takes twice as much from the bottom as from the top.
USUAL_CUT = {"tall": 1 / 3, "wide": 1 / 2}
NOTHING_CUT = 0.995  # a picture of which this much shows counts as one that fits the screen
NEARLY = 0.01  # a picture that is 1% wider or taller than 16:9 still counts, because of sizes such as 1366x768


def best_first(sizes, screen: tuple[int, int], highest: bool = False, only_wide: bool = False) -> list[str]:
    """Sizes in order of preference: sharp enough for the screen, then least cropped, then biggest.

    With `highest`, the one with the most pixels always comes first. `only_wide` leaves out those that are not
    16:9, unless there are no others.
    """
    if only_wide:
        sizes = [size for size in sizes if is_wide(size)] or sizes
    def score(size: str):
        width, height = _pixels(size)
        shape = (width / height) / (screen[0] / screen[1])
        fit = min(sharpness(size, screen), 1), min(shape, 1 / shape), width * height
        return (width * height, *fit) if highest else fit
    return sorted(sizes, key=score, reverse=True)


def is_wide(size: str) -> bool:
    """Whether it is 16:9."""
    width, height = _pixels(size)
    return abs(width * 9 / (height * 16) - 1) <= NEARLY


def sharpness(size: str, screen: tuple[int, int]) -> float:
    """1 or more means the picture fills the screen without being enlarged."""
    width, height = _pixels(size)
    return min(width / screen[0], height / screen[1])


def part_for(size: tuple[int, int], screen: tuple[int, int], cut: float) -> tuple[int, int, int, int]:
    """The part of a picture that fills the screen: left, top, right and bottom."""
    width, height = size
    shown = min(width, round(height * screen[0] / screen[1])), min(height, round(width * screen[1] / screen[0]))
    left, top = round((width - shown[0]) * cut), round((height - shown[1]) * cut)
    return left, top, left + shown[0], top + shown[1]


def cut_around(middle: tuple[float, float], size: tuple[int, int], screen: tuple[int, int]) -> float | None:
    """Where the part must be to have this point, given as shares of the width and height, in the middle of the screen or as
    close to it as the picture allows. None if the picture fits the screen, so there is nothing to choose."""
    left, top, right, bottom = part_for(size, screen, 0)
    where, long, shown = (middle[1], size[1], bottom) if bottom / size[1] < right / size[0] else (middle[0], size[0], right)
    if shown / long >= NOTHING_CUT:
        return None
    return min(max((where * long - shown / 2) / (long - shown), 0.0), 1.0)


def _pixels(size: str) -> tuple[int, int]:
    width, height = size.split("x")
    return int(width), int(height)
