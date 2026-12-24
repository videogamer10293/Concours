"""Recognises the same photo when it turns up again, also in another size or crop, or from another website.

Two steps. A fingerprint finds the few pictures that could be the same. Those are then compared
part by part, because photos of one car in one studio can have nearly the same fingerprint.
"""

from __future__ import annotations

from PIL import Image, ImageChops, ImageStat

# Websites crop differently, so each picture is also tried slightly smaller around its middle
CROPS = (1.0, 0.97, 0.94, 0.91, 0.885, 0.86, 0.833)
MAYBE = 26      # bits of 128 that may differ in the first step...
LIGHT = 45      # ...and how much (of 255) the brightness of any twelfth of the picture may differ
DIFFERENT = 28  # how much (of 255) the most different part may differ in the second step...
CONTRAST = 0.8  # ...and at most this share of the picture's own contrast, because dark pictures differ less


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
    """Compare the pictures themselves, in the crops that fit each other best according to their fingerprints."""
    one, other = one.convert("RGB"), other.convert("RGB")
    contrast = min(ImageStat.Stat(_small(picture, 1.0).convert("L")).stddev[0] for picture in (one, other))
    limit = min(DIFFERENT, CONTRAST * contrast)
    fits = [(_differ(look[0], bits), 1.0, crop) for bits, crop in zip(look_other, CROPS)]
    fits += [(_differ(bits, look_other[0]), crop, 1.0) for bits, crop in zip(look[1:], CROPS[1:])]
    for _, crop, crop_other in sorted(fits)[:3]:
        worst = _worst_part(_small(one, crop), _small(other, crop_other))
        if worst <= limit:
            return True
        if worst > 3 * DIFFERENT:  # far off, so another crop will not help
            return False
    return False


def _middle(picture: Image.Image, crop: float) -> Image.Image:
    width, height = picture.size
    wide = min(width, height * 16 / 9) * crop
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


def _differ(one: int, other: int) -> int:
    return bin((one ^ other) >> 96).count("1")


def _light_differs(one: int, other: int) -> int:
    pairs = zip(*((look & (1 << 96) - 1).to_bytes(12, "big") for look in (one, other)))
    return max(abs(a - b) for a, b in pairs)


def _small(picture: Image.Image, crop: float) -> Image.Image:
    return _middle(picture, crop).resize((48, 27), Image.BOX)


def _worst_part(one: Image.Image, other: Image.Image) -> int:
    parts = ImageChops.difference(one, _same_light(other, one)).resize((12, 7), Image.BOX)
    return max(high for _, high in parts.getextrema())


def _same_light(picture: Image.Image, like: Image.Image) -> Image.Image:
    """The picture with the brightness and contrast of the other one, which websites also change."""
    now, wanted = ImageStat.Stat(picture.convert("L")), ImageStat.Stat(like.convert("L"))
    gain = min(max(wanted.stddev[0] / max(now.stddev[0], 1), 0.75), 1.33)
    shift = min(max(wanted.mean[0] - now.mean[0] * gain, -40), 40)
    return picture.point([min(max(round(v * gain + shift), 0), 255) for v in range(256)] * 3)
