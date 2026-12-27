"""Optional: ask a vision model running on this computer what a picture shows.

Nothing here runs unless the user has a model and wants one of its checks, and the rest of the app does not
need it. It uses a ready-made model as is: some of the websites ask that their content is not used
to train AI, so the app must never train on these pictures or on the user's choices.
"""

from __future__ import annotations

import base64
import ctypes
import io
import math
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import requests
from PIL import Image

from .pictures import open_picture

PORT = 8089
THRESHOLD = 0.5       # how sure the model must be of its answer before a wallpaper is set aside
START_TIMEOUT = 900   # seconds. Without a strong graphics card it can take many minutes. If the program ends, that shows at once
ANSWER_TIMEOUT = 300
NO_TERMINAL = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows would open one for the model
LARGEST = 1024        # pixels. Some websites have no small version of a picture, and a large one does not fit in the model
IDLE_SECONDS = 300    # the model leaves the graphics card's memory after this long without work
RENDER = (
    "How was this car wallpaper made? Real photographs of real cars often have studio lighting, retouching, "
    "motion blur or a replaced background, and still count as photographs. "
    "Is the car itself a computer-generated 3D render (CGI) rather than a photographed real car? "
    "Answer with one word, yes or no."
)
CAR = (
    "Is a real, full-size car, or a part of one such as its interior, engine or a detail, the main subject of this picture? "
    "Toy cars, scale models and remote-controlled cars do not count. Answer with one word, yes or no."
)
ART = (
    "Is this picture a drawing, painting, illustration, digital artwork or video game screenshot, rather than a photograph? "
    "Real photographs of cars often have studio lighting, retouching, motion blur or strong colours, and still count as "
    "photographs. Answer with one word, yes or no."
)
OWN = "Does this picture show {}? Answer with one word, yes or no."  # for the user's own filters


class ModelError(Exception):
    pass


class Model:
    """Uses llama-server: one that is already running, or one started from the model folder."""

    def __init__(self, folder: Path, log: Path, port: int = PORT):
        self.folder = folder
        self.log = log
        self.url = f"http://127.0.0.1:{port}"
        self.lock = threading.RLock()
        self.process: subprocess.Popen | None = None
        self.started = 0.0
        self.stops = 0  # how often it was stopped, so a question that this cut short is not taken for a problem
        self.state = "off"  # off, missing, starting, on, error
        self.detail = ""

    @property
    def installed(self) -> bool:
        return self._command() is not None

    @property
    def server(self) -> str | None:
        """The program that runs the model: in the model folder, or installed on this computer."""
        name = "llama-server.exe" if os.name == "nt" else "llama-server"
        return next((str(path) for path in sorted(self.folder.rglob(name)) if "program.part" not in path.parts), None) or shutil.which("llama-server")

    @property
    def borrowed(self) -> bool:
        """Whether another program runs it. Then only that program can take it out of the memory."""
        return self.state == "on" and self.process is None

    def start(self) -> None:
        with self.lock:
            if self.state in ("starting", "on"):
                return
            self.detail = ""
            if not self._nobody_there() and self._answers():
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
            self.stops += 1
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

    def ask(self, question: str, picture: bytes) -> float:
        """How likely the answer is yes, from 0 to 1."""
        with self.lock:
            stops = self.stops
            if self.state != "on":
                raise ModelError("The model is not loaded.")
        image = open_picture(picture)
        if image.format not in ("JPEG", "PNG") or max(image.size) > LARGEST:  # llama.cpp cannot read WebP
            image = image.convert("RGB")
            image.thumbnail((LARGEST, LARGEST))
            png = io.BytesIO()
            image.save(png, "PNG")
            picture = png.getvalue()
        kind = "png" if picture.startswith(b"\x89PNG") else "jpeg"
        address = f"data:image/{kind};base64," + base64.b64encode(picture).decode()
        try:
            reply = requests.post(self.url + "/v1/chat/completions", timeout=ANSWER_TIMEOUT, json={
                "messages": [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": address}},
                    {"type": "text", "text": question},
                ]}],
                "max_tokens": 1, "temperature": 0, "logprobs": True, "top_logprobs": 20,
                "chat_template_kwargs": {"enable_thinking": False},
            })
            reply.raise_for_status()
            words = reply.json()["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
        except (requests.RequestException, ValueError, LookupError, TypeError) as error:
            raise self._fail("The model stopped answering.", stops) from error

        chance = {"yes": 0.0, "no": 0.0}
        for word in words:
            answer = word["token"].strip().lower()
            if answer in chance:
                chance[answer] += math.exp(word["logprob"])
        if sum(chance.values()) < 0.5:
            raise self._fail("This model does not answer yes or no, so it cannot be used here.", stops)
        return chance["yes"] / sum(chance.values())

    def _nobody_there(self) -> bool:
        """Whether the model's port is free. Windows says so at once, while asking there would take a second."""
        try:
            with socket.socket() as trial:
                trial.bind(("127.0.0.1", int(self.url.rsplit(":", 1)[1])))
            return True
        except OSError:
            return False

    def _answers(self) -> bool:
        try:
            return requests.get(self.url + "/health", timeout=1).status_code == 200
        except requests.RequestException:
            return False

    def _command(self) -> list[str] | None:
        server = self.server
        files = sorted(self.folder.rglob("*.gguf"))
        eyes = next((str(p) for p in files if "mmproj" in p.name.lower()), None)
        brain = next((str(p) for p in files if "mmproj" not in p.name.lower()), None)
        if not (server and eyes and brain):
            return None
        return [
            server, "-m", brain, "--mmproj", eyes, "-c", "2048", "-np", "1", "--no-webui",
            "--host", "127.0.0.1", "--port", self.url.rsplit(":", 1)[1], "--sleep-idle-seconds", str(IDLE_SECONDS),
        ]

    def _fail(self, message: str, stops: int | None = None) -> ModelError:
        """`stops`: as it was when the question was asked. If the model was stopped since then, nothing is wrong."""
        with self.lock:
            if stops in (None, self.stops):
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
