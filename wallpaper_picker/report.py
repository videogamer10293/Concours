"""The error log, for the user to look at and to put in a report. Nothing is sent by the app."""

from __future__ import annotations

import os
import platform
import re
from datetime import datetime
from pathlib import Path

from . import __version__

LOG = "app.log"
SHOWN = 30_000      # characters at the end of the log
LARGEST = 1_000_000  # bytes, before the start of it is dropped


def begin(data: Path) -> None:
    """At the start of the app: note when that was, which dates the errors after it, and keep the file small."""
    file = data / LOG
    if file.exists() and file.stat().st_size > LARGEST:
        file.write_bytes(file.read_bytes()[-LARGEST // 5:])
    with open(file, "a", encoding="utf-8") as log:
        log.write(f"--- {datetime.now():%Y-%m-%d %H:%M} Concours {__version__}\n")


def text(data: Path) -> str:
    """The end of the log, without the name of the user, which is in the paths of files."""
    try:
        log = (data / LOG).read_text(encoding="utf-8", errors="replace")[-SHOWN:]
    except OSError:
        log = "No errors have been written down."
    return f"Concours {__version__} on {platform.platform()}\n\n{_without_user(log).strip()}\n"


def _without_user(log: str) -> str:
    home = Path.home()
    for private in (str(home), home.as_posix(), str(home).replace("\\", "\\\\")):  # the last is how Python shows it in errors
        log = re.sub(re.escape(private), "~", log, flags=re.IGNORECASE)
    for name in {home.name, os.environ.get("USERNAME", ""), os.environ.get("USER", "")}:
        if len(name) > 1:
            log = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "(user)", log, flags=re.IGNORECASE)
    return log
