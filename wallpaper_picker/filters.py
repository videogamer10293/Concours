"""The white-background check. It looks at the site's own thumbnail and needs no AI."""

from __future__ import annotations

from PIL import Image, ImageChops

NEAR_WHITE = 225     # a pixel counts as white when every colour channel is brighter than this...
COLOURLESS = 18      # ...and the channels are within this much of each other
BORDER_LIMIT = 0.55  # share of the outer border that may be white
WHOLE_LIMIT = 0.30   # share of the whole picture that may be white


def is_very_white(picture: Image.Image) -> bool:
    red, green, blue = picture.convert("RGB").split()
    darkest = ImageChops.darker(ImageChops.darker(red, green), blue)
    brightest = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    white = ImageChops.multiply(
        darkest.point([255 * (v > NEAR_WHITE) for v in range(256)]),
        ImageChops.subtract(brightest, darkest).point([255 * (v < COLOURLESS) for v in range(256)]),
    )
    width, height = white.size
    side, top = max(1, width // 10), max(1, height // 8)
    middle = white.crop((side, top, width - side, height - top))

    all_white = white.histogram()[255]
    border_white = all_white - middle.histogram()[255]
    border_area = width * height - middle.width * middle.height
    return all_white / (width * height) >= WHOLE_LIMIT or border_white / border_area >= BORDER_LIMIT
