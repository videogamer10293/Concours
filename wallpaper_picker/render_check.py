"""Optional: ask a vision model running on this computer whether a car is a 3D render.

Nothing here runs unless the user switches the check on, and the rest of the app does not
need it. It uses a ready-made model as is: wsupercars.com asks that its content is not used
to train AI, so the app must never train on these pictures or on the user's choices.
"""

from __future__ import annotations

import base64
import ctypes
import math
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import requests

PORT = 8089
THRESHOLD = 0.5       # how sure the model must be before a wallpaper is set aside
START_TIMEOUT = 180   # seconds
NO_TERMINAL = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows would open one for the model
IDLE_SECONDS = 300    # the model leaves the graphics card's memory after this long without work
QUESTION = (
    "How was this car wallpaper made? Real photographs of real cars often have studio lighting, retouching, "
    "motion blur or a replaced background, and still count as photographs. "
    "Is the car itself a computer-generated 3D render (CGI) rather than a photographed real car? "
    "Answer with one word, yes or no."
)


class ModelError(Exception):
    pass


class RenderCheck:
    """Uses llama-server: one that is already running, or one started from the model folder."""

    def __init__(self, folder: Path, log: Path, port: int = PORT):
        self.folder = folder
        self.log = log
        self.url = f"http://127.0.0.1:{port}"
        self.lock = threading.RLock()
        self.process: subprocess.Popen | None = None
        self.started = 0.0
        self.state = "off"  # off, missing, starting, on, error
        self.detail = ""

    def start(self) -> None:
        with self.lock:
            if self.state in ("starting", "on"):
                return
            self.detail = ""
            if self._answers():
                self.state = "on"
                return
            command = self._command()
            if not command:
                self.state = "missing"
                return
            with open(self.log, "wb") as log:
                self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                                creationflags=NO_TERMINAL)
            _end_with_the_app(self.process)
            self.started = time.monotonic()
            self.state = "starting"

    def stop(self) -> None:
        with self.lock:
            self._end_process()
            self.state, self.detail = "off", ""

    def refresh(self) -> str:
        """The current state, after checking on a model that is still starting."""
        with self.lock:
            if self.state == "starting":
                if self._answers():
                    self.state = "on"
                elif self.process.poll() is not None:
                    self._fail(f"The model could not start. Details are in {self.log}.")
                elif time.monotonic() - self.started > START_TIMEOUT:
                    self._fail(f"The model took too long to start. Details are in {self.log}.")
            return self.state

    def score(self, jpeg: bytes) -> float:
        """How likely the car is a render, from 0 to 1."""
        picture = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        try:
            reply = requests.post(self.url + "/v1/chat/completions", timeout=120, json={
                "messages": [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": picture}},
                    {"type": "text", "text": QUESTION},
                ]}],
                "max_tokens": 1, "temperature": 0, "logprobs": True, "top_logprobs": 20,
                "chat_template_kwargs": {"enable_thinking": False},
            })
            reply.raise_for_status()
            words = reply.json()["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
        except (requests.RequestException, ValueError, LookupError, TypeError) as error:
            raise self._fail("The model stopped answering.") from error

        chance = {"yes": 0.0, "no": 0.0}
        for word in words:
            answer = word["token"].strip().lower()
            if answer in chance:
                chance[answer] += math.exp(word["logprob"])
        if sum(chance.values()) < 0.5:
            raise self._fail("This model does not answer yes or no, so it cannot be used here.")
        return chance["yes"] / sum(chance.values())

    def _answers(self) -> bool:
        try:
            return requests.get(self.url + "/health", timeout=1).status_code == 200
        except requests.RequestException:
            return False

    def _command(self) -> list[str] | None:
        name = "llama-server.exe" if os.name == "nt" else "llama-server"
        server = next((str(p) for p in sorted(self.folder.rglob(name))), None) or shutil.which("llama-server")
        files = sorted(self.folder.rglob("*.gguf"))
        eyes = next((str(p) for p in files if "mmproj" in p.name.lower()), None)
        brain = next((str(p) for p in files if "mmproj" not in p.name.lower()), None)
        if not (server and eyes and brain):
            return None
        return [
            server, "-m", brain, "--mmproj", eyes, "-c", "2048", "-np", "1", "--no-webui",
            "--host", "127.0.0.1", "--port", self.url.rsplit(":", 1)[1], "--sleep-idle-seconds", str(IDLE_SECONDS),
        ]

    def _fail(self, message: str) -> ModelError:
        with self.lock:
            self._end_process()
            self.state, self.detail = "error", message
        return ModelError(message)

    def _end_process(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None


def _end_with_the_app(process: subprocess.Popen) -> None:
    """On Windows, have the model stop even if the app is ended by force. Otherwise nothing would show it still runs."""
    global _job
    if os.name != "nt":
        return
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    if not _job:
        _job = ctypes.c_void_p(kernel32.CreateJobObjectW(None, None))
        limits = _JobLimits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        kernel32.SetInformationJobObject(_job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    kernel32.AssignProcessToJobObject(_job, ctypes.c_void_p(int(process._handle)))


class _JobLimits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION, of which only the flags are used."""
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("sizes", ctypes.c_size_t * 2),
                ("processes", ctypes.c_uint32), ("affinity", ctypes.c_size_t), ("classes", ctypes.c_uint32 * 2),
                ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


_job = None  # Windows ends everything in it when the app is gone
