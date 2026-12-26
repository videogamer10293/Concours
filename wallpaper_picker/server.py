"""A small web server for this computer only: the page, and the few things it can ask for."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .picker import DECISIONS, VIEWS, Picker
from .site import SiteError

NAME = "concours"
EARLIER_NAME = "wallpaper-picker"  # until version 0.11
PAGE = Path(__file__).parent / "page"
FILES = {  # read once at the start, so that the page always belongs to the version that is running
    "/": ((PAGE / "index.html").read_bytes(), "text/html; charset=utf-8"),
    "/app.js": ((PAGE / "app.js").read_bytes(), "text/javascript; charset=utf-8"),
    "/style.css": ((PAGE / "style.css").read_bytes(), "text/css; charset=utf-8"),
}
CONTENT_POLICY = (
    "default-src 'none'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


class BadRequest(Exception):
    pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let a second copy of the app share the port unnoticed
    allow_reuse_address = os.name != "nt"
    picker: Picker | None = None  # set before the page is opened
    full_screen = None  # switches the app's own window to the full screen and back, if there is one

    def __init__(self, port: int):
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # the browser closing a connection is normal
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    server: Server
    protocol_version = "HTTP/1.1"
    server_version = NAME
    sys_version = ""

    def do_GET(self):
        self._answer(self._get)

    def do_POST(self):
        self._answer(self._post)

    def _get(self):
        url = urlsplit(self.path)
        picker = self.server.picker
        if url.path in FILES:
            if url.path == "/":
                picker.carry_on()  # opening the page is a sign that someone is there
            self._send(200, *FILES[url.path])
        elif picture := re.fullmatch(r"/thumb/(\d{1,12})", url.path):
            self._picture(picker.thumbnail(int(picture[1])))
        elif picture := re.fullmatch(r"/full/(\d{1,12})", url.path):
            self._picture(self._full(int(picture[1]))[1])
        elif url.path == "/api/state":
            self._json(self._state())
        elif url.path == "/api/statistics":
            self._json(picker.statistics())
        elif url.path == "/api/cards":
            query = parse_qs(url.query)
            view, limit = query.get("view", [""])[0], query.get("limit", [""])[0]
            if view not in VIEWS or not re.fullmatch(r"\d{1,5}", limit):
                raise BadRequest("Unknown list.")
            self._json(picker.cards(view, int(limit)))
        else:
            raise FileNotFoundError

    def _post(self):
        body = self._body()
        picker = self.server.picker
        if self.path == "/api/decide":
            decisions = body.get("decisions")
            if not isinstance(decisions, dict) or not all(
                    re.fullmatch(r"\d{1,12}", key) and value in DECISIONS for key, value in decisions.items()):
                raise BadRequest("Unknown decision.")
            self._json({"messages": picker.decide({int(key): value for key, value in decisions.items()})})
        elif self.path == "/api/settings":
            try:
                picker.change_settings(body)
            except ValueError as error:
                raise BadRequest(str(error)) from error
            self._json(self._state())
        elif self.path == "/api/screen":  # the page tells which screen it is on, and the app looks at all of them
            try:
                picker.look_at_screens(body.get("size") or [])
            except ValueError as error:
                raise BadRequest(str(error)) from error
            self._json(self._state())
        elif self.path in ("/api/filters", "/api/model"):
            try:
                picker.change_filters(body) if self.path == "/api/filters" else picker.change_model(body.get("action"))
            except ValueError as error:
                raise BadRequest(str(error)) from error
            self._json(self._state())
        elif self.path == "/api/full":  # get it from the website, so that the page can show it at once or say what is wrong
            if type(body.get("id")) is not int:
                raise BadRequest("Unknown wallpaper.")
            self._json({"size": self._full(body["id"])[0]})
        elif self.path == "/api/carry-on":
            picker.carry_on()
            self._json({})
        elif self.path == "/api/retry":
            picker.retry_saving()
            self._json({})
        elif self.path == "/api/full-screen" and self.server.full_screen:
            self.server.full_screen()
            self._json({})
        elif self.path == "/api/open-folder":
            picker.folder.mkdir(parents=True, exist_ok=True)
            open_folder(picker.folder)
            self._json({})
        else:
            raise FileNotFoundError

    def _full(self, wallpaper: int) -> tuple[str, bytes]:
        try:
            return self.server.picker.full_picture(wallpaper)
        except SiteError as error:
            raise BadRequest(str(error)) from error

    def _picture(self, data: bytes) -> None:
        self._send(200, data, "image/webp" if data[8:12] == b"WEBP" else "image/png" if data.startswith(b"\x89PNG") else "image/jpeg")

    def _state(self) -> dict:
        return self.server.picker.state() | {"window": self.server.full_screen is not None}

    def _answer(self, action):
        try:
            self._check_sender()
            action()
        except BadRequest as error:
            self._json({"error": str(error)}, 400)
        except FileNotFoundError:
            self._json({"error": "Not found."}, 404)

    def _check_sender(self):
        """Answer only our own page, so other websites in the same browser cannot drive the app."""
        ours = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in ours or (origin and origin not in {f"http://{host}" for host in ours}):
            self.close_connection = True
            raise BadRequest("This address only answers the app's own page.")

    def _body(self) -> dict:
        length = self.headers.get("Content-Length", "")
        if self.headers.get_content_type() != "application/json" or not length.isdigit() or int(length) > 1_000_000:
            self.close_connection = True
            raise BadRequest("Expected a short JSON message.")
        try:
            body = json.loads(self.rfile.read(int(length)))
        except ValueError as error:
            raise BadRequest("Expected a short JSON message.") from error
        if not isinstance(body, dict):
            raise BadRequest("Expected a short JSON message.")
        return body

    def _json(self, value, status: int = 200):
        self._send(status, json.dumps(value).encode(), "application/json")

    def _send(self, status: int, body: bytes, kind: str):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CONTENT_POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def open_folder(folder: Path) -> None:
    if sys.platform == "win32":
        os.startfile(folder)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])
