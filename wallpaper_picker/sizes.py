"""Choosing between the sizes in which a website has a wallpaper."""

from __future__ import annotations


def best_first(sizes, screen: tuple[int, int], highest: bool = False) -> list[str]:
    """Sizes in order of preference: sharp enough for the screen, then least cropped, then biggest.

    With `highest`, the one with the most pixels always comes first.
    """
    def score(size: str):
        width, height = _pixels(size)
        shape = (width / height) / (screen[0] / screen[1])
        fit = min(sharpness(size, screen), 1), min(shape, 1 / shape), width * height
        return (width * height, *fit) if highest else fit
    return sorted(sizes, key=score, reverse=True)


def sharpness(size: str, screen: tuple[int, int]) -> float:
    """1 or more means the picture fills the screen without being enlarged."""
    width, height = _pixels(size)
    return min(width / screen[0], height / screen[1])


def _pixels(size: str) -> tuple[int, int]:
    width, height = size.split("x")
    return int(width), int(height)
