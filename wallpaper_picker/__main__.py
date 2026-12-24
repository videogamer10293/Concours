"""Start the app: python -m wallpaper_picker"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

import requests

from . import window
from .picker import Picker
from .render_check import RenderCheck
from .server import NAME, Server
from .wsupercars import Site

PACKAGED = getattr(sys, "frozen", False)  # the version that needs no Python, see package.py
CLOSING = 20  # seconds that a copy which was just closed may need to finish


def _home() -> Path:
    """Where the data and model folders are. The package keeps them apart, so that a new version finds them again."""
    if not PACKAGED:
        return Path(__file__).resolve().parent.parent
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / window.TITLE


HOME = _home()


def main() -> None:
    options = argparse.ArgumentParser(prog="python -m wallpaper_picker", description=__doc__)
    options.add_argument("--browser", action="store_true", help="use your browser instead of the app's own window")
    options.add_argument("--no-browser", action="store_true", help="only serve the page: no window and no browser")
    options.add_argument("--port", type=int, default=8765, help="where the page is served (default: 8765)")
    options.add_argument("--data", type=Path, default=HOME / "data", help="where the app keeps its own files")
    options.add_argument("--close", action="store_true", help=argparse.SUPPRESS)  # for the installer: close the app
    chosen = options.parse_args()
    if chosen.close:
        return window.close_running(sys.executable) if PACKAGED else None  # else this would be every Python program
    own_window = not (chosen.browser or chosen.no_browser)
    data = chosen.data.resolve()
    data.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None:  # started without a terminal, so keep messages and errors in a file
        sys.stdout = sys.stderr = open(data / "app.log", "a", encoding="utf-8", buffering=1)
    try:
        run(chosen.port, data, own_window, open_browser=chosen.browser)
    except Exception:
        traceback.print_exc()
        if not own_window:
            raise
        window.tell(f"The app stopped because something went wrong.\n\n{traceback.format_exc(limit=-1)}")


def run(port: int, data: Path, own_window: bool, open_browser: bool) -> None:
    server = _server(port, own_window, open_browser)
    if not server:
        return
    server.picker = Picker(data, Site(), RenderCheck(HOME / "model", data / "model.log"),
                           default_folder=_pictures() / "Car Wallpapers")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        server.picker.start()
        if own_window:
            try:
                return window.show(server, data / "window")
            except window.NoWindow as problem:
                if sys.platform == "win32":
                    if not PACKAGED:
                        problem = (f"{problem}\n\nTo use your browser instead, open a terminal in {HOME} "
                                   "and enter: .\\start.bat --browser")
                    return window.tell(str(problem))
                print(f"{problem}\nUsing your browser instead.")
                open_browser = True
        print(f"Car wallpaper picker is running at {server.address}\nPress Ctrl+C to stop it.", flush=True)
        if open_browser:
            webbrowser.open(server.address)
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Stopping...")
    finally:
        server.picker.stop()


def _server(port: int, own_window: bool, open_browser: bool) -> Server | None:
    """The server, or None if the app is already running. Then this shows the running one."""
    address = f"http://127.0.0.1:{port}"
    patience = time.monotonic() + CLOSING
    strange = 0
    while True:
        try:
            return Server(port)
        except OSError:
            if not _is_this_app(address):
                strange += 1
                if strange < 3:  # it may be a copy of the app in the middle of closing
                    time.sleep(0.3)
                    continue
                message = f"Port {port} is used by another program. Try adding: --port {port + 1}"
                if not own_window:
                    sys.exit(message)
                window.tell(message)
                return None
        if own_window and window.bring_to_front():
            return None
        if not own_window or time.monotonic() > patience:  # it has no window, so it uses the browser
            print(f"Already running at {address}")
            if own_window or open_browser:
                webbrowser.open(address)
            return None
        time.sleep(0.3)  # its window is still opening, or was just closed


def _is_this_app(address: str) -> bool:
    try:
        return requests.get(address + "/style.css", timeout=3).headers.get("Server", "").startswith(NAME)
    except requests.RequestException:
        return False


def _pictures() -> Path:
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                return Path(os.path.expandvars(winreg.QueryValueEx(key, "My Pictures")[0]))
        except OSError:
            pass
    return Path.home() / "Pictures"


if __name__ == "__main__":
    main()
