"""Recognises the same photo when it turns up again, also in another size or crop, or from another website.

Two steps. A fingerprint finds the few pictures that could be the same. Those are then laid over each
other as exactly as possible, because websites cut off different edges, and compared part by part,
because photos of one car in one studio can have nearly the same fingerprint.
"""

from __future__ import annotations

from typing import Iterator

from PIL import Image, ImageChops, ImageStat

# Websites crop differently, so each picture is also tried slightly smaller around its middle
CROPS = (1.0, 0.97, 0.94, 0.91, 0.885, 0.86, 0.833)
MAYBE = 34      # bits of 128 that may differ in the first step...
LIGHT = 45      # ...and how much (of 255) the brightness of any twelfth of the picture may differ
SMALL = 240     # the width at which two pictures are laid over each other
PARTS = 24, 14  # what they are divided into, across and down, to find the part that differs most
OVERLAP = 0.8   # at least this share of the smaller one's width and height must be on the other one
STEPS = (0.03, 0.015, 0.0075, 0.00375)  # how far to move or zoom while looking for the best fit, as a share of the width
HOPELESS = 40   # if the average difference (of 255) is still more than this after the first step, it is another photo
DIFFERENT = 35  # how much (of 255) the most different part may differ in the second step...
CONTRAST = 1.3  # ...and at most this many times the picture's own contrast, because dark pictures differ less
CLEAR = 0.6     # with at most this share of what may differ, there is no doubt


class Album:
    """The fingerprints of many pictures, to find the few that could be the same as a new one."""

    def __init__(self, looks: dict[int, list[int]] | None = None):
        self.looks: dict[int, list[int]] = {}
        self.shapes: dict[int, list[int]] = {}  # only their first part, which rules out nearly all
        for number, look in (looks or {}).items():
            self.add(number, look)

    def add(self, number: int, look: list[int]) -> None:
        self.looks[number] = look
        self.shapes[number] = [bits >> 96 for bits in look]

    def remove(self, number: int) -> None:
        self.looks.pop(number, None)
        self.shapes.pop(number, None)

    def like(self, look: list[int]) -> Iterator[int]:
        """The pictures that could be the same, in the order in which they were added."""
        if not look:
            return
        new = [bits >> 96 for bits in look]
        whole = new[0]
        found = []
        for number, shapes in self.shapes.items():  # a plain loop, because this runs for every new picture
            if not shapes:
                continue
            for bits in shapes:
                if _ones(whole ^ bits) <= MAYBE:
                    found.append(number)
                    break
            else:
                other = shapes[0]
                for bits in new:
                    if _ones(bits ^ other) <= MAYBE:
                        found.append(number)
                        break
        yield from (number for number in found if could_match(look, self.looks[number]))


def fingerprint(picture: Image.Image) -> list[int]:
    """One number for each crop: 128 bits that say which of two neighbouring areas is brighter, and 12 bytes of brightness."""
    grey = picture.convert("L")
    return [_bits(_middle(grey, crop)) for crop in CROPS]


def to_text(looks: list[int]) -> str:
    return " ".join(f"{bits:056x}" for bits in looks)


def from_text(text: str) -> list[int]:
    return [int(bits, 16) for bits in text.split()]


def could_match(one: list[int], other: list[int]) -> bool:
    return (any(_differ(one[0], bits) <= MAYBE and _light_differs(one[0], bits) <= LIGHT for bits in other)
            or any(_differ(bits, other[0]) <= MAYBE and _light_differs(bits, other[0]) <= LIGHT for bits in one))


def is_same(one: Image.Image, look: list[int], other: Image.Image, look_other: list[int]) -> bool:
    return difference(one, look, other, look_other) <= 1


def difference(one: Image.Image, look: list[int], other: Image.Image, look_other: list[int]) -> float:
    """Compare the pictures themselves, laid over each other. Up to CLEAR it is clearly the same photo, and up to 1 most likely.

    The crops that fit best according to the fingerprints are the start.
    """
    one, other = _reduced(one), _reduced(other)
    limit = CONTRAST * min(ImageStat.Stat(_middle(picture, 1.0).convert("L")).stddev[0] for picture in (one, other))
    fits = [(_differ(look[0], bits), 1.0, crop) for bits, crop in zip(look_other, CROPS)]
    fits += [(_differ(bits, look_other[0]), crop, 1.0) for bits, crop in zip(look[1:], CROPS[1:])]
    starts = [(_wide(one) * crop / one.width) / (_wide(other) * crop_other / other.width) for _, crop, crop_other in sorted(fits)[:2]]
    place = _best_place(one, other, starts)
    return _worst_part(one, other, place) / max(min(DIFFERENT, limit), 1) if place else float("inf")


def _wide(picture: Image.Image) -> float:
    """The width of the largest part in 16:9."""
    return min(picture.width, picture.height * 16 / 9)


def _middle(picture: Image.Image, crop: float) -> Image.Image:
    width, height = picture.size
    wide = _wide(picture) * crop
    high = wide * 9 / 16
    return picture.crop((round((width - wide) / 2), round((height - high) / 2),
                         round((width + wide) / 2), round((height + high) / 2)))


def _bits(grey: Image.Image) -> int:
    across, down = grey.resize((9, 8), Image.BOX).tobytes(), grey.resize((8, 9), Image.BOX).tobytes()
    bits = 0
    for i in range(64):
        x, y = i % 8, i // 8
        bits = bits << 2 | (across[y * 9 + x] < across[y * 9 + x + 1]) << 1 | (down[i] < down[i + 8])
    return bits << 96 | int.from_bytes(grey.resize((4, 3), Image.BOX).tobytes(), "big")


_ones = getattr(int, "bit_count", lambda bits: bin(bits).count("1"))  # Python 3.9 does not have it


def _differ(one: int, other: int) -> int:
    return _ones((one ^ other) >> 96)


def _light_differs(one: int, other: int) -> int:
    pairs = zip(*((look & (1 << 96) - 1).to_bytes(12, "big") for look in (one, other)))
    return max(abs(a - b) for a, b in pairs)


def _reduced(picture: Image.Image) -> Image.Image:
    return picture.convert("RGB").resize((SMALL, max(round(picture.height * SMALL / picture.width), 1)), Image.BOX)


def _best_place(one: Image.Image, other: Image.Image, starts: list[float]) -> tuple[float, float, float] | None:
    """Where the other picture fits best on this one: its width, and how far its middle is from the middle of this one.

    All are shares of the width of this one. From each start it moves and zooms in ever smaller steps, as long as that helps.
    """
    grey, grey_other = one.convert("L"), other.convert("L")
    best, least = None, HOPELESS
    for start in starts:
        place = (start, 0.0, 0.0)
        now = _average(grey, grey_other, place)
        for step in STEPS:
            helped = True
            while helped:
                helped = False
                for zoom, right, down in ((step, 0, 0), (-step, 0, 0), (0, step / 2, 0), (0, -step / 2, 0), (0, 0, step / 2), (0, 0, -step / 2)):
                    there = place[0] + zoom, place[1] + right, place[2] + down
                    average = _average(grey, grey_other, there)
                    if average < now:
                        place, now, helped = there, average, True
            if now >= HOPELESS:
                break
        if now < least:
            best, least = place, now
    return best


def _common(one: Image.Image, other: Image.Image, place: tuple[float, float, float]) -> tuple[tuple, tuple] | None:
    """The part that both pictures show, if the other one lies there: a box in each of them."""
    share, right, down = place
    if share <= 0:
        return None
    zoom = share * one.width / other.width
    left, top = one.width * (0.5 + right) - other.width * zoom / 2, one.height / 2 + one.width * down - other.height * zoom / 2
    box = (max(left, 0), max(top, 0), min(left + other.width * zoom, one.width), min(top + other.height * zoom, one.height))
    wide, high = box[2] - box[0], box[3] - box[1]
    if wide < OVERLAP * min(one.width, other.width * zoom) or high < OVERLAP * min(one.height, other.height * zoom):
        return None
    return box, (max((box[0] - left) / zoom, 0), max((box[1] - top) / zoom, 0),
                 min((box[2] - left) / zoom, other.width), min((box[3] - top) / zoom, other.height))


def _difference(one: Image.Image, other: Image.Image, place: tuple[float, float, float], size: tuple[int, int]) -> Image.Image | None:
    boxes = _common(one, other, place)
    if not boxes:
        return None
    one, other = (picture.resize(size, Image.BILINEAR, box) for picture, box in zip((one, other), boxes))
    return ImageChops.difference(one, _same_light(other, one))


def _average(one: Image.Image, other: Image.Image, place: tuple[float, float, float]) -> float:
    difference = _difference(one, other, place, (48, 27))
    return ImageStat.Stat(difference).mean[0] if difference else 255


def _worst_part(one: Image.Image, other: Image.Image, place: tuple[float, float, float]) -> int:
    difference = _difference(one, other, place, (PARTS[0] * 4, PARTS[1] * 4))
    return max(high for _, high in difference.resize(PARTS, Image.BOX).getextrema())


def _same_light(picture: Image.Image, like: Image.Image) -> Image.Image:
    """The picture with the brightness and contrast of the other one, which websites also change."""
    now, wanted = ImageStat.Stat(picture.convert("L")), ImageStat.Stat(like.convert("L"))
    gain = min(max(wanted.stddev[0] / max(now.stddev[0], 1), 0.75), 1.33)
    shift = min(max(wanted.mean[0] - now.mean[0] * gain, -40), 40)
    return picture.point([min(max(round(v * gain + shift), 0), 255) for v in range(256)] * len(picture.getbands()))
