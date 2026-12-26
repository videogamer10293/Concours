"""One file with the user's choices, settings and thumbnails, to keep or to take to another computer.

A backup replaces the library the next time the app starts, before anything uses it. What was there is kept beside it.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import time
import zipfile
from pathlib import Path

from . import __version__
from .library import VERSION, Library

ABOUT, LIBRARY = "concours.json", "library.db"
THUMBNAIL = re.compile(r"thumbs/\d{1,12}\.jpg")
WAITING = "restore.zip"  # in the data folder: a backup that the next start puts in place
CHOSEN = "chosen-backup.zip"  # one that the user has not confirmed yet
UNREADABLE = "This is not a backup of Concours, or the file is damaged."


class BackupError(Exception):
    """The message is for the user."""


def make(library: Library, thumbs: Path, target: Path) -> None:
    copy = target.with_suffix(".db")
    try:
        library.copy_to(copy)
        numbers = _look_into(copy)
        with zipfile.ZipFile(target, "w") as file:
            file.writestr(ABOUT, json.dumps({"app": "concours", "version": __version__, "made": time.time()} | numbers))
            file.write(copy, LIBRARY, zipfile.ZIP_DEFLATED)
            for thumbnail in sorted(thumbs.glob("*.jpg")):  # these are compressed already
                if THUMBNAIL.fullmatch(f"thumbs/{thumbnail.name}"):
                    file.write(thumbnail, f"thumbs/{thumbnail.name}")
    finally:
        copy.unlink(missing_ok=True)


def check(file: Path) -> dict:
    """Make sure that this is a backup the app can use. Returns when it was made and what is in it."""
    copy = file.with_suffix(".db")
    try:
        with zipfile.ZipFile(file) as backup:
            about = json.loads(backup.read(ABOUT))
            if about["app"] != "concours" or backup.testzip():
                raise BackupError(UNREADABLE)
            _take_out(backup, LIBRARY, copy)
        return {"made": float(about["made"])} | _look_into(copy)
    except (zipfile.BadZipFile, KeyError, TypeError, ValueError, sqlite3.Error, NotImplementedError, RuntimeError) as error:
        raise BackupError(UNREADABLE) from error
    finally:
        copy.unlink(missing_ok=True)


def _look_into(library: Path) -> dict:
    db = sqlite3.connect(library)
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] > VERSION:
            raise BackupError("This backup is from a newer version of Concours. Update the app first.")
        # The app's own library has only tables and indexes. Anything else could do things by itself
        if db.execute("SELECT 1 FROM sqlite_master WHERE type NOT IN ('table', 'index')").fetchone() or \
                db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise BackupError(UNREADABLE)
        decided, approved = db.execute("""SELECT COUNT(CASE WHEN decision != 'new' THEN 1 END),
                                                 COUNT(CASE WHEN decision = 'approved' THEN 1 END) FROM wallpapers""").fetchone()
        db.execute("SELECT 1 FROM settings").fetchone()
        return {"decided": decided, "approved": approved}
    finally:
        db.close()


def put_in_place(data: Path) -> None:
    """At the start of the app: if a backup is waiting, replace the library with it. The old one is kept."""
    for left_over in (data / CHOSEN, *data.glob("backup-*.zip"), *data.glob("backup-*.db")):
        left_over.unlink(missing_ok=True)
    waiting = data / WAITING
    if not waiting.exists():
        return
    try:
        _put_in_place(data, waiting)
    except (OSError, zipfile.BadZipFile, KeyError, sqlite3.Error) as error:  # the app must open all the same
        print(f"The backup was not restored: {error}")
        if waiting.exists():
            waiting.replace(data / "restore-failed.zip")


def _put_in_place(data: Path, waiting: Path) -> None:
    new, thumbs = data / "restored.db", data / "restored-thumbs"
    shutil.rmtree(thumbs, ignore_errors=True)
    thumbs.mkdir()
    with zipfile.ZipFile(waiting) as backup:
        _take_out(backup, LIBRARY, new)
        for name in backup.namelist():
            if THUMBNAIL.fullmatch(name):
                _take_out(backup, name, thumbs / name.rpartition("/")[2])
    now = data / LIBRARY
    key = _finish(now) if now.exists() else None
    db = sqlite3.connect(new)
    with db:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('restored', 'true')")
        if key:  # it is not in the backup
            db.execute("INSERT OR REPLACE INTO settings VALUES ('alphacoders_key', ?)", (key,))
    db.close()
    waiting.unlink()  # from here on, starting again must not repeat this, or the old library would be lost
    before = data / "thumbs-before-restore"
    shutil.rmtree(before, ignore_errors=True)
    if now.exists():
        now.replace(data / "library-before-restore.db")
    new.replace(now)
    if (data / "thumbs").exists():
        (data / "thumbs").replace(before)
    thumbs.replace(data / "thumbs")


def _finish(library: Path) -> str | None:
    """Bring everything into the one file, so that it can be renamed. Returns the user's key for Alpha Coders."""
    db = sqlite3.connect(library)
    try:
        db.execute("PRAGMA journal_mode = DELETE")
        row = db.execute("SELECT value FROM settings WHERE name = 'alphacoders_key' AND value != 'null'").fetchone()
        return row and row[0]
    finally:
        db.close()


def _take_out(backup: zipfile.ZipFile, name: str, target: Path) -> None:
    with backup.open(name) as source, open(target, "wb") as file:
        shutil.copyfileobj(source, file)
