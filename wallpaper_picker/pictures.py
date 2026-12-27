"""Opening pictures: only in the few formats that wallpapers have, because each one more is more that can go wrong."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

FROM_WEBSITES = ("JPEG", "PNG", "WEBP")
IN_FOLDERS = (*FROM_WEBSITES, "BMP")  # the user's own


def open_picture(source: bytes | Path, formats: tuple[str, ...] = FROM_WEBSITES) -> Image.Image:
    """Raises OSError if this is something else."""
    return Image.open(io.BytesIO(source) if isinstance(source, bytes) else source, formats=formats)
