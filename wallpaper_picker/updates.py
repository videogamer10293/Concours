"""Is there a newer version of the app, and put it in place when the user presses Update.

It asks GitHub once a day, and only for the number of the newest version. After a press on Update it downloads that version
and compares it with the SHA-256 that GitHub gives for it. A program cannot replace its own files while it runs, so then
another one goes on: the installer, or for the portable app the new version itself, started with --finish-update.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from pathlib import Path
from typing import Callable

import requests

from . import __version__
from .site import USER_AGENT

NAME = "Concours"
PROJECT = "videogamer10293/Concours"
API = "https://api.github.com"
GITHUB = "https://github.com"
NUMBER = re.compile(r"v?(\d+\.\d+\.\d+)")
LARGEST = 300_000_000  # bytes. A package is about 25 million
CHUNK = 1 << 18
PATIENCE = 30          # seconds that a virus scanner may keep a new or old file open


class UpdateError(Exception):
    """The message is for the user."""


def newest(session: requests.Session, api: str = API) -> str | None:
    """Its number, such as 0.13.0, or None if there is no answer. Then the app just tries again later."""
    try:
        return _version(_release(session, api))
    except (requests.RequestException, ValueError):
        return None


def is_newer(version: str, than: str) -> bool:
    return _numbers(version) > _numbers(than)


def link(version: str) -> str:
    return f"{GITHUB}/{PROJECT}/releases/tag/v{version}"


class Updater:
    """`folder` is for the download, and `program` is the app that is to be replaced. Without one, there is no button."""

    def __init__(self, session: requests.Session, folder: Path, program: Path | None = None, installed: bool = False,
                 options: list[str] | None = None, github: str | None = None):
        self.session, self.folder, self.program, self.installed, self.options = session, folder, program, installed, options or []
        self.api, self.files = github or API, github or GITHUB  # another address is only for the checks of the packages
        self.lock = threading.Lock()  # held while something happens in the folder
        self.step: str | None = None  # downloading, restarting, or None
        self.share, self.problem = 0.0, None

    @property
    def possible(self) -> bool:
        return self.program is not None

    def state(self) -> dict:
        return {"possible": self.possible, "step": self.step, "share": self.share, "problem": self.problem}

    def start(self) -> None:
        if not self.possible:
            raise UpdateError("This copy of the app cannot update itself.")
        if not self.step:
            self.step, self.share, self.problem = "downloading", 0.0, None
            threading.Thread(target=self.run, daemon=True).start()

    def run(self) -> None:
        try:
            with self.lock:
                self._run()
        except (requests.RequestException, ValueError):
            self.problem = "The new version could not be downloaded. Try again later."
        except UpdateError as error:
            self.problem = str(error)
        except (OSError, zipfile.BadZipFile) as error:
            traceback.print_exc()
            self.problem = f"The update did not work: {getattr(error, 'strerror', None) or error}."
        finally:
            self.step = None

    def _run(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir(parents=True, exist_ok=True)
        release = _release(self.session, self.api)
        version = _version(release)
        if not version or not is_newer(version, __version__):
            raise UpdateError("There is no newer version now.")
        package = self._download(release, version, f"concours-{version}-{'setup.exe' if self.installed else 'portable.zip'}")
        if self.installed:  # it closes the app, shows how far it is, and opens the app again
            command = [str(package), "/SILENT", "/NORESTART", "/REOPEN=1", *([f"/OPTIONS={' '.join(self.options)}"] if self.options else [])]
        else:
            with zipfile.ZipFile(package) as file:
                file.extractall(self.folder / "new")
            program = self.folder / "new" / NAME / f"{NAME}.exe"
            if not program.is_file():
                raise UpdateError("The new version is not complete.")
            command = [str(program), "--finish-update", str(self.program.parent), *self.options]
        self.step = "restarting"
        code = _launch(command, self.folder).wait()  # it ends this app, unless something goes wrong
        raise UpdateError(f"The update did not work (code {code}).")

    def _download(self, release: dict, version: str, name: str) -> Path:
        about = next((one for one in release.get("assets") or [] if one.get("name") == name), {})
        sha256, size = re.fullmatch(r"sha256:([0-9a-f]{64})", str(about.get("digest"))), about.get("size")
        address = f"{self.files}/{PROJECT}/releases/download/v{version}/{name}"
        if not sha256 or type(size) is not int or not 0 < size <= LARGEST:
            raise UpdateError("The new version is not ready yet. Try again later.")
        target, digest, have = self.folder / name, hashlib.sha256(), 0
        with self.session.get(address, stream=True, timeout=(15, 60), headers={"User-Agent": USER_AGENT}) as reply, \
                open(target, "wb") as file:
            reply.raise_for_status()
            for data in reply.iter_content(CHUNK):
                have += len(data)
                if have > size:
                    break
                file.write(data)
                digest.update(data)
                self.share = have / size
        if have != size or digest.hexdigest() != sha256[1]:
            target.unlink()
            raise UpdateError("The download was not complete or not what was expected, so it was deleted. Try again.")
        return target

    def clean(self) -> None:
        """After an update: remove what it needed. The program that finished it may still be ending."""
        until = time.monotonic() + PATIENCE
        while self.folder.exists() and time.monotonic() < until:
            with self.lock:
                if not self.step:
                    shutil.rmtree(self.folder, ignore_errors=True)
            time.sleep(0.5)


def finish(home: Path, options: list[str], close: Callable[[str], None], tell: Callable[[str], None]) -> None:
    """The new version, started from the download folder, takes the place of the one in `home` and opens it there."""
    program = home / f"{NAME}.exe"
    close(str(program))
    try:
        replace(Path(sys.executable).parent, home, home / "data" / "update")
    except OSError as error:
        tell(f"The update did not work: {error.strerror or error}.\n\nYour choices are safe, and the version that you had opens again. "
             f"You can also get the new one yourself:\n{link(__version__)}")
    _launch([str(program), *options], home)


def replace(new: Path, home: Path, folder: Path) -> None:
    """Put everything that is in `new` in `home`, and nothing else is touched. If that fails, everything is as it was."""
    ready, old = folder / "ready", folder / "old"
    for left_over in (ready, old):
        shutil.rmtree(left_over, ignore_errors=True)
    shutil.copytree(new, ready)  # the slow part, while nothing has changed yet. `new` cannot be moved: it is running
    old.mkdir()
    moved = []
    try:
        for part in sorted(ready.iterdir()):
            here = home / part.name
            if here.exists():
                _patiently(lambda: here.rename(old / part.name))
            moved.append(here)
            _patiently(lambda: part.rename(here))
    except OSError:
        for here in reversed(moved):
            if here.exists():
                _patiently(lambda: here.rename(ready / here.name))
            if (old / here.name).exists():
                _patiently(lambda: (old / here.name).rename(here))
        raise


def _launch(command: list[str], folder: Path) -> subprocess.Popen:
    """Start a program that does not depend on this one, or on the files that this one was started from."""
    kernel32 = ctypes.WinDLL("kernel32") if sys.platform == "win32" and getattr(sys, "frozen", False) else None
    if kernel32:
        kernel32.SetDllDirectoryW(None)  # PyInstaller sets it to its own folder, and programs that are started inherit it
    try:
        return subprocess.Popen(command, cwd=folder, env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"})
    finally:
        if kernel32:
            kernel32.SetDllDirectoryW(sys._MEIPASS)


def _patiently(action: Callable[[], object]) -> None:
    until = time.monotonic() + PATIENCE
    while True:
        try:
            action()
            return
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.2)


def _release(session: requests.Session, api: str) -> dict:
    reply = session.get(f"{api}/repos/{PROJECT}/releases/latest", timeout=20,
                        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    answer = reply.json() if reply.ok else None
    if not isinstance(answer, dict):
        raise ValueError("GitHub did not answer")
    return answer


def _version(release: dict) -> str | None:
    found = NUMBER.fullmatch(str(release.get("tag_name")))
    return found and found[1]


def _numbers(version: str) -> list[int]:
    return [int(number) for number in version.split(".")]
