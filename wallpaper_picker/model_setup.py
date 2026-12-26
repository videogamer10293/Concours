"""Optional: set up the model for the user. It downloads the program and the two files of the model, checks them, and tries them.

Everything comes from its makers' own pages, in the exact version that this app was tried with: a file with another
SHA-256 is not used. A download that was interrupted goes on where it stopped, also after the app was closed.
"""

from __future__ import annotations

import ctypes
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests
from PIL import Image

from .model import NO_TERMINAL, THRESHOLD, Model, ModelError
from .site import USER_AGENT

CHUNK = 1024 * 1024
TRIES = 6                  # in a row without receiving anything
PAUSE = 5                  # seconds before trying again
MEMORY = 7000              # MiB. The model needs nearly that much on the graphics card, or it becomes very slow
UNPACKED = 150_000_000     # bytes to have free besides the downloads
NO_RUNTIME = 0xC0000135    # what Windows answers when a program needs a file that is not there
RUNTIME = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")  # from Microsoft. A new Windows does not have all of these


@dataclass(frozen=True)
class Download:
    name: str
    address: str
    size: int
    sha256: str


QWEN = "https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/resolve/f982a07559d4a2f6c8744d840bf6fccab30eea96/"
FILES = (
    Download("Qwen3VL-8B-Instruct-Q4_K_M.gguf", QWEN + "Qwen3VL-8B-Instruct-Q4_K_M.gguf", 5_027_784_800,
             "67d1659bfe71b89d50b45a4ad1a9e5b997e5bb16ce5da66a6a6167abd569e9e2"),
    Download("mmproj-Qwen3VL-8B-Instruct-F16.gguf", QWEN + "mmproj-Qwen3VL-8B-Instruct-F16.gguf", 1_159_029_824,
             "ca524100ebf825c9a870db1c580d03879e0da0ab2541697e2458e64891cf9d38"),
)
# This build uses Vulkan, which the drivers of NVIDIA, AMD and Intel cards bring along
PROGRAM = Download("llama-b13679-bin-win-vulkan-x64.zip",
                   "https://github.com/ggml-org/llama.cpp/releases/download/b13679/llama-b13679-bin-win-vulkan-x64.zip", 31_161_463,
                   "4dd14e3b73abe401c0a06ad4822e75fa1cbca4ed7888517a99f896a924d68436")


class SetupError(Exception):
    """The message is shown to the user."""


class Paused(Exception):
    pass


class ModelSetup:
    def __init__(self, model: Model, runtime: Path | None = None, when_tested: Callable[[bool], None] = lambda first: None):
        """`runtime`: a folder with Microsoft's files in RUNTIME, if the app has them with it. `when_tested`
        is called when the model works, with True if it was just set up."""
        self.model = model
        self.folder = model.folder
        self.program = self.folder / "program"  # only what the app put there itself, so it may also delete it
        self.runtime = runtime
        self.when_tested = when_tested
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.step = ""                          # what it is doing: downloading, checking, unpacking, testing or removing
        self.problem = ""
        self.weak = ""                          # why this computer may be too slow. The user can go on anyway
        self.tried: dict | None = None          # how the last test went
        self.received: deque[tuple[float, int]] = deque(maxlen=20)  # (when, bytes so far), for the speed

    # ---------- What the page can ask for ----------

    def state(self) -> dict:
        busy = self.busy
        wanted, there = self._wanted(), self._there()
        installed = self.model.installed
        return {
            "state": "working" if busy else "ready" if installed else "partly" if there else "none",
            "step": self.step if busy else "",
            "size": sum(file.size for file in wanted), "there": there, "seconds_left": self._seconds_left(wanted) if busy else None,
            "free": self._free(), "problem": self.problem, "weak": self.weak, "tried": self.tried,
            "folder": str(self.folder), "needs_program": not self.model.server and sys.platform != "win32",
            "removable": installed and any((self.folder / file.name).exists() for file in FILES),
        }

    @property
    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, anyway: bool = False) -> None:
        """Download what is missing and test it. `anyway`: also if this computer seems too slow for it."""
        self._begin(lambda: self._set_up(anyway))

    def test(self) -> None:
        self._begin(self._test)

    def pause(self) -> None:
        """What was downloaded stays for later."""
        self.stopping.set()

    def remove(self) -> None:
        self._begin(self._remove)

    def close(self) -> None:
        self.stopping.set()
        if self.busy:
            self.thread.join(5)

    # ---------- The work, in a thread of its own ----------

    def _begin(self, work: Callable[[], None]) -> None:
        with self.lock:
            if self.busy:
                return
            self.stopping.clear()
            self.received.clear()
            self.problem = self.weak = self.step = ""
            self.thread = threading.Thread(target=self._run, args=(work,), daemon=True)
            self.thread.start()

    def _run(self, work: Callable[[], None]) -> None:
        try:
            work()
        except Paused:
            pass
        except (SetupError, ModelError) as error:
            self.problem = str(error)
        except OSError as error:
            too_large = any(_size(self._part(file)) >= 4 * 1024 ** 3 - 2 * CHUNK for file in FILES)  # and the disk may be full of course
            self.problem = f"This did not work in {self.folder}: {error.strerror or error}." + (
                " A USB stick or drive with the FAT32 format cannot hold files over 4 GB." if too_large else "")
        except Exception as error:  # do not hide what happened
            traceback.print_exc()
            self.problem = f"Something went wrong: {error}"

    def _set_up(self, anyway: bool) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        missing = sum(file.size for file in self._wanted()) - self._there()
        if missing and self._free() < missing + UNPACKED:
            raise SetupError(f"There is not enough free space for {self.folder}: {_gb(missing + UNPACKED)} are needed "
                             f"and {_gb(self._free())} are free.")
        if not self.model.server:
            if sys.platform != "win32":
                raise SetupError("Install llama.cpp first. It is the program that runs the model.")
            self._unpack(self._download(PROGRAM))
        cards = self._cards()  # before the large files, so that nobody downloads them for nothing
        if not anyway and not any(memory >= MEMORY for _, memory in cards):
            found = " and ".join(f"{name} with {memory / 1024:.0f} GB" for name, memory in cards)
            self.weak = (f"The model is made for graphics cards with about 7 GB of free memory, and the app found {found}." if cards else
                         "The model is made for graphics cards with about 7 GB of free memory, and the app found none that it can use.")
            return
        first = not self.model.installed
        for file in FILES:
            if not (self.folder / file.name).exists():
                self._download(file)
        self._test(first)

    def _wanted(self) -> list[Download]:
        """Everything that is part of the setup on this computer."""
        needs_program = sys.platform == "win32" and (not self.model.server or self.program.exists())
        return [*([PROGRAM] if needs_program else []), *FILES]

    def _there(self) -> int:
        """How many bytes of it are already on this computer."""
        there = 0
        for file in self._wanted():
            finished = self.program.exists() if file == PROGRAM else (self.folder / file.name).exists()
            there += file.size if finished else min(_size(self._part(file)), file.size)
        return there

    def _part(self, file: Download) -> Path:
        return self.folder / f"{file.name}.part"  # so that a half file is never taken for a whole one

    def _free(self) -> int:
        place = next(place for place in (self.folder, *self.folder.parents) if place.exists())
        return shutil.disk_usage(place).free

    def _seconds_left(self, wanted: list[Download]) -> float | None:
        if self.step != "downloading" or len(self.received) < 5:
            return None
        (start, before), (end, now) = self.received[0], self.received[-1]
        return (sum(file.size for file in wanted) - self._there()) * (end - start) / (now - before) if now > before else None

    def _download(self, file: Download) -> Path:
        """The finished file, after checking it."""
        part = self._part(file)
        digest = hashlib.sha256()
        self.step = "checking"
        have = 0
        if part.exists():  # from an earlier start
            with part.open("rb") as earlier:
                while data := earlier.read(CHUNK):
                    self._stop_if_asked()
                    digest.update(data)
                    have += len(data)
        self.step = "downloading"
        failed = 0
        while have < file.size:
            before = have
            try:
                with part.open("ab", buffering=0) as target:
                    for data in self._receive(file, have):
                        target.write(data)
                        digest.update(data)
                        have += len(data)
                        if not self.received or time.monotonic() - self.received[-1][0] >= 0.5:
                            self.received.append((time.monotonic(), have))
                        self._stop_if_asked()
            except requests.RequestException as error:
                self.received.clear()
                status = error.response.status_code if error.response is not None else 0
                failed = 1 if have > before else failed + 1
                if failed >= TRIES or 400 <= status < 500 and status != 429:
                    raise SetupError(f"{file.name} could not be downloaded{f' (error {status})' if status else ''}. "
                                     "Check the internet connection and continue. What is already here is kept.") from None
                if self.stopping.wait(PAUSE):
                    raise Paused from None
        self.received.clear()
        if digest.hexdigest() != file.sha256:
            part.unlink()
            raise SetupError(f"{file.name} is not the file that was expected, so it was deleted. Try again.")
        whole = self.folder / file.name
        _patiently(lambda: part.replace(whole))
        return whole

    def _receive(self, file: Download, start: int):
        """The bytes of the file from `start` on."""
        headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"} | ({"Range": f"bytes={start}-"} if start else {})
        with requests.get(file.address, headers=headers, stream=True, timeout=(15, 60)) as reply:
            reply.raise_for_status()
            skip = 0 if reply.status_code == 206 else start  # the server may send all of it again
            left = file.size - start
            for data in reply.iter_content(CHUNK):
                skipped, skip = data[skip:], max(0, skip - len(data))
                if skipped:
                    yield skipped[:left]
                    left -= len(skipped)
                if left <= 0:
                    return
        raise requests.ConnectionError("The connection ended too early.")

    def _unpack(self, archive: Path) -> None:
        self.step = "unpacking"
        half = self.folder / "program.part"
        shutil.rmtree(half, ignore_errors=True)
        with zipfile.ZipFile(archive) as contents:
            contents.extractall(half)
        for name in RUNTIME if self.runtime else ():
            shutil.copy(self.runtime / name, half)
        _patiently(lambda: half.rename(self.program))
        archive.unlink()

    def _cards(self) -> list[tuple[str, int]]:
        """The graphics cards that the program can use, with their memory in MiB."""
        self.step = "testing"
        if os.name == "nt":  # have Windows answer NO_RUNTIME at once, instead of waiting behind an error message of its own
            ctypes.windll.kernel32.SetErrorMode(1)  # SEM_FAILCRITICALERRORS, which the programs that the app starts inherit
        try:
            answer = subprocess.run([self.model.server, "--list-devices"], capture_output=True, text=True, errors="replace", timeout=60,
                                    stdin=subprocess.DEVNULL, creationflags=NO_TERMINAL)
        except subprocess.TimeoutExpired:
            raise SetupError("The program that runs the model does not answer.") from None
        if answer.returncode & 0xFFFFFFFF == NO_RUNTIME:
            raise SetupError("The program that runs the model needs the Microsoft Visual C++ Redistributable (x64). "
                             "Get it from Microsoft at https://aka.ms/vs/17/release/vc_redist.x64.exe and try again.")
        if answer.returncode:
            raise SetupError(f"The program that runs the model does not start on this computer (error {answer.returncode}).")
        return [(name, int(memory)) for name, memory in re.findall(r"^\s+\w+: (.+) \((\d+) MiB", answer.stdout + answer.stderr, re.M)]

    def _test(self, first: bool = False) -> None:
        cards = self._cards()
        self.tried = None
        try:
            seconds = self._try_questions()
        except (Paused, SetupError):
            self.model.stop()
            raise
        self.tried = {"seconds": round(seconds, 2), "card": max(cards, key=lambda card: card[1])[0] if cards else None}
        self.when_tested(first)

    def _try_questions(self) -> float:
        """Ask the model something with a known answer, and see how many seconds it takes."""
        self.model.start()
        while self.model.refresh() == "starting":
            if self.stopping.wait(0.3):
                raise Paused
        if self.model.state != "on":
            raise SetupError(self.model.detail or "The model could not start.")
        question = "Is this picture red? Answer with one word, yes or no."
        red, blue = (self.model.ask(question, _plain(colour)) for colour in ("red", "blue"))
        if not red >= THRESHOLD > blue:
            raise SetupError("The model runs, but gives wrong answers. The driver of the graphics card may need an update.")
        start = time.monotonic()
        self.model.ask(question, _plain("green"))
        return time.monotonic() - start

    def _remove(self) -> None:
        self.step = "removing"
        self.model.stop()
        self.tried = None
        for file in (PROGRAM, *FILES):
            for path in (self.folder / file.name, self._part(file)):
                _patiently(lambda path=path: path.unlink(missing_ok=True))
        for folder in (self.program, self.folder / "program.part"):
            if folder.exists():
                _patiently(lambda folder=folder: shutil.rmtree(folder))
        self.model.stop()  # a question that was under way has only now noticed, and called it a problem

    def _stop_if_asked(self) -> None:
        if self.stopping.is_set():
            raise Paused


def _plain(colour: str) -> bytes:
    file = io.BytesIO()
    Image.new("RGB", (390, 244), colour).save(file, "PNG")
    return file.getvalue()


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _gb(size: float) -> str:
    return f"{size / 1e9:.1f} GB"


def _patiently(action: Callable[[], object]) -> None:
    """A virus scanner may still be reading a new file, or the model may still be closing one."""
    for attempt in range(20):
        try:
            action()
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)
