"""A small web server for this computer only: the page, and the few things it can ask for."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import report
from .backup import CHOSEN, BackupError
from .picker import DECISIONS, VIEWS, Picker
from .site import SiteError
from .slideshow import SlideshowError
from .updates import UpdateError

NAME = "concours"
EARLIER_NAME = "wallpaper-picker"  # until version 0.11
LARGEST_BACKUP = 8_000_000_000  # bytes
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
    # What the app's own window can do, if there is one:
    full_screen = None  # switch to the full screen and back
    close_window = None
    save_as = None  # ask the user where to save a file with this name. Returns the path, or None

    def __init__(self, port: int):
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def handle_error(self, request, client_address):
        # The browser closing a connection is normal, and so is a last question of the page after the app has stopped
        if not isinstance(sys.exc_info()[1], ConnectionError) and not (self.picker and self.picker.stopping):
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
        elif picture := re.fullmatch(r"/whole/(\d{1,12})", url.path):
            self._picture(self._full(int(picture[1]), framing=True)[1])
        elif url.path == "/api/state":
            self._json(self._state())
        elif url.path == "/api/log":
            self._json({"text": report.text(picker.data)})
        elif url.path == "/api/statistics":
            self._json(picker.statistics())
        elif url.path == "/api/slideshow":
            try:
                self._json(picker.slideshow())
            except SlideshowError as error:
                raise BadRequest(str(error)) from error
        elif url.path == "/api/backup":
            self._send_backup(picker.make_backup())
        elif url.path == "/api/cards":
            query = parse_qs(url.query)
            view, limit = query.get("view", [""])[0], query.get("limit", [""])[0]
            if view not in VIEWS or not re.fullmatch(r"\d{1,5}", limit):
                raise BadRequest("Unknown list.")
            self._json(picker.cards(view, int(limit)))
        elif url.path == "/api/gallery":
            query = parse_qs(url.query)
            view, car = query.get("view", [""])[0], query.get("car", [""])[0]
            upcoming = query.get("next", [])
            if view not in ("review", "hidden") or len(upcoming) > 10 or not all(re.fullmatch(r"\d{1,12}", one) for one in (car, *upcoming)):
                raise BadRequest("Unknown list.")
            self._json(picker.gallery(view, int(car), [int(one) for one in upcoming]))
        else:
            raise FileNotFoundError

    def _post(self):
        picker = self.server.picker
        if self.path == "/api/restore":
            return self._json(self._take_backup())
        body = self._body()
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
        elif self.path == "/api/cut":
            try:
                if type(body.get("id")) is not int:
                    raise ValueError("Unknown wallpaper.")
                picker.set_cut(body["id"], body.get("cut"))
            except ValueError as error:
                raise BadRequest(str(error)) from error
            self._json({})
        elif self.path == "/api/slideshow":
            try:
                picker.start_slideshow(body.get("minutes"))
                self._json(picker.slideshow())
            except (ValueError, SlideshowError) as error:
                raise BadRequest(str(error)) from error
        elif self.path == "/api/restore-now":
            if not self._backup.exists():
                raise BadRequest("Choose the backup again.")
            picker.restore(self._backup)
            self._json({})
        elif self.path == "/api/save-backup" and self.server.save_as:  # a browser downloads it instead
            self._json({"saved": self._save_backup()})
        elif self.path == "/api/update" and picker.updater:
            try:
                picker.updater.start()
            except UpdateError as error:
                raise BadRequest(str(error)) from error
            self._json(self._state())
        elif self.path == "/api/close" and self.server.close_window:
            self._json({})
            self.server.close_window()
        elif self.path == "/api/full":  # get it from the website, so that the page can show it at once or say what is wrong
            if type(body.get("id")) is not int:
                raise BadRequest("Unknown wallpaper.")
            framing = body.get("framing") is True  # then it is about all of a picture of which a part was saved
            size, data = self._full(body["id"], framing)
            self._json({"size": size, "centered": picker.center(body["id"], data, framing)})
        elif self.path == "/api/frame":
            frames, back = body.get("frames", {}), body.get("back", [])
            if not (isinstance(frames, dict) and all(re.fullmatch(r"\d{1,12}", key) for key in frames)
                    and isinstance(back, list) and all(type(one) is int for one in back)):
                raise BadRequest("Unknown wallpaper.")
            picker.unframe(back)
            try:
                self._json(picker.frame({int(key): cut for key, cut in frames.items()}))
            except ValueError as error:
                raise BadRequest(str(error)) from error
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

    @property
    def _backup(self) -> Path:
        """Where a backup is kept until the user confirms that it should replace everything."""
        return self.server.picker.data / CHOSEN

    def _take_backup(self) -> dict:
        length = self.headers.get("Content-Length", "")
        if self.headers.get_content_type() != "application/zip" or not length.isdigit() or int(length) > LARGEST_BACKUP:
            self.close_connection = True
            raise BadRequest("Choose the zip file of a backup.")
        left = int(length)
        with open(self._backup, "wb") as file:
            while left and (part := self.rfile.read(min(left, 1 << 20))):
                file.write(part)
                left -= len(part)
        try:
            return self.server.picker.check_backup(self._backup)
        except BackupError as error:
            self._backup.unlink(missing_ok=True)
            raise BadRequest(str(error)) from error

    def _save_backup(self) -> str | None:
        """Ask the user for a place and write the backup there. Returns its file name, or None if the user cancelled."""
        place = self.server.save_as(_backup_name())
        if not place:
            return None
        backup = self.server.picker.make_backup()
        try:
            shutil.copyfile(backup, place)
        except OSError as error:
            raise BadRequest(f"The backup could not be saved there: {error.strerror or error}") from error
        finally:
            backup.unlink(missing_ok=True)
        return place.name

    def _send_backup(self, file: Path) -> None:
        try:
            with open(file, "rb") as source:
                self._head(200, "application/zip", file.stat().st_size,
                           {"Content-Disposition": f'attachment; filename="{_backup_name()}"'})
                shutil.copyfileobj(source, self.wfile)
        finally:
            file.unlink(missing_ok=True)

    def _full(self, wallpaper: int, framing: bool = False) -> tuple[str, bytes]:
        picker = self.server.picker
        try:
            return picker.whole_picture(wallpaper) if framing else picker.full_picture(wallpaper)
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
        # Browsers say where a request comes from. "none" is the user, who opened the address
        elsewhere = self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")
        if elsewhere or self.headers.get("Host") not in ours or (origin and origin not in {f"http://{host}" for host in ours}):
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
        self._head(status, kind, len(body))
        self.wfile.write(body)

    def _head(self, status: int, kind: str, length: int, more: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CONTENT_POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (more or {}).items():
            self.send_header(name, value)
        self.end_headers()

    def log_message(self, *args):
        pass


def _backup_name() -> str:
    return f"concours-backup-{date.today()}.zip"


def open_folder(folder: Path) -> None:
    if sys.platform == "win32":
        os.startfile(folder)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])
