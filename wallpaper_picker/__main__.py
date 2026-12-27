"""Start the app: python -m wallpaper_picker"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from pathlib import Path

import requests

from . import backup, report, updates, window
from .alphacoders import AlphaCoders
from .cars import Cars
from .model import Model
from .picker import Picker
from .pictures import open_picture
from .server import EARLIER_NAME, NAME, Server
from .supercars_net import SupercarsNet
from .wallhaven import Wallhaven
from .wsupercars import WSupercars

PACKAGED = getattr(sys, "frozen", False)  # the version that needs no Python, see package.py
CLOSING = 20  # seconds that a copy which was just closed may need to finish


def _place() -> tuple[Path, bool]:
    """Where the data and model folders are, and whether they move along with the app.

    That is the app's own folder, except for an installed app: Windows removes that folder with the app.
    """
    if not PACKAGED:
        return Path(__file__).resolve().parent.parent, True
    folder = Path(sys.executable).parent
    if (folder / "_internal/installed.txt").exists():  # only the installer adds this file
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / window.TITLE, False
    return folder, True


HOME, PORTABLE = _place()


def main() -> None:
    options = argparse.ArgumentParser(prog="python -m wallpaper_picker", description=__doc__)
    options.add_argument("--browser", action="store_true", help="use your browser instead of the app's own window")
    options.add_argument("--no-browser", action="store_true", help="only serve the page: no window and no browser")
    options.add_argument("--port", type=int, default=8765, help="where the page is served (default: 8765)")
    options.add_argument("--data", type=Path, default=HOME / "data", help="where the app keeps its own files")
    options.add_argument("--close", action="store_true", help=argparse.SUPPRESS)  # for the installer: close the app
    # A version that updates itself starts the next one with this, so it must stay as it is. See updates.py
    options.add_argument("--finish-update", type=Path, help=argparse.SUPPRESS)
    options.add_argument("--updates-from", help=argparse.SUPPRESS)  # for the checks of the packages: something on this computer
    options.add_argument("--find-car", type=Path, nargs=2, help=argparse.SUPPRESS)  # for those too: in this picture. The answer goes in this file
    chosen = options.parse_args()
    if chosen.find_car:
        cars = Cars()
        with open_picture(chosen.find_car[0]) as picture:
            answer = {"car": cars.find(picture), "works": not cars.broken}
        chosen.find_car[1].write_text(json.dumps(answer), encoding="utf-8")
        return None
    if chosen.finish_update:
        if PACKAGED and (chosen.finish_update / Path(sys.executable).name).is_file():
            updates.finish(chosen.finish_update, sys.argv[3:], window.close_running, window.tell)
        return None
    if chosen.updates_from and not chosen.updates_from.startswith("http://127.0.0.1:"):
        options.error("--updates-from only takes an address on this computer")
    if chosen.close:
        return window.close_running(sys.executable) if PACKAGED else None  # else this would be every Python program
    own_window = not (chosen.browser or chosen.no_browser)
    data = chosen.data.resolve()
    problem = _bring_along(HOME) or _cannot_stay(data) if PACKAGED and chosen.data == HOME / "data" else None
    if problem:
        return window.tell(problem)
    data.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None:  # started without a terminal, so keep messages and errors in a file
        report.begin(data)
        sys.stdout = sys.stderr = open(data / report.LOG, "a", encoding="utf-8", buffering=1)
    try:
        run(chosen.port, data, own_window, open_browser=chosen.browser, updates_from=chosen.updates_from)
    except Exception:
        traceback.print_exc()
        if not own_window:
            raise
        window.tell(f"The app stopped because something went wrong.\n\n{traceback.format_exc(limit=-1)}")


def _bring_along(home: Path, patience: float = 5) -> str | None:
    """Until version 0.11 the app had another name, and so did its folder. Take the user's things over from there.

    For the portable app that works if the new folder is beside the old one. Returns why it did not work, if so.
    """
    earlier = home.with_name(window.EARLIER_TITLE)
    if (home / "data").exists() and (earlier / "data").exists():
        return None  # this one has choices of its own already
    until = time.monotonic() + patience
    for name in ("data", "model", "Wallpapers"):  # the choices first: they cannot be moved while the old app is open
        while (earlier / name).exists() and not (home / name).exists():
            try:
                home.mkdir(exist_ok=True)
                (earlier / name).rename(home / name)
            except OSError as error:
                if time.monotonic() > until:
                    return (f"The app is now called {window.TITLE}. It could not take over the folder \"{name}\" from its earlier version: "
                            f"{error.strerror}.\n\nClose {window.EARLIER_TITLE} if it is still open, and open {window.TITLE} again. "
                            f"Nothing is lost. The folder is still in:\n{earlier}")
                time.sleep(0.3)
    try:
        earlier.rmdir()  # only works if nothing is left in it
    except OSError:
        pass
    return None


def _cannot_stay(data: Path) -> str | None:
    """Why this folder cannot hold the user's choices, if so. Without this check they would be lost without a word."""
    place, temporary = (os.path.normcase(os.path.realpath(path)) for path in (data, tempfile.gettempdir()))
    if place.startswith(os.path.join(temporary, "")):  # some programs open a zip file's contents there, and delete them later
        return (f"The app is in a temporary folder, where your choices would be lost.\n\nUnpack the whole zip file first, "
                f"for example into Documents, and open the app there.\n\nIt is now in:\n{HOME}")
    try:
        data.mkdir(parents=True, exist_ok=True)
        trial = data / "trial.tmp"  # not with tempfile, which tries for ever where Windows forbids writing
        trial.write_bytes(b"")
        trial.unlink()
        return None
    except OSError as error:
        return (f"The app keeps your choices in its own folder, but it cannot write there: {error.strerror}.\n\n"
                f"Move the whole folder to another place, such as Documents, and open the app there.\n\nIt is now in:\n{HOME}")


def run(port: int, data: Path, own_window: bool, open_browser: bool, updates_from: str | None = None) -> None:
    if PACKAGED and own_window and window.webview2_is_missing() and not window.add_webview2():
        return
    server = _server(port, own_window, open_browser)
    if not server:
        return
    backup.put_in_place(data)
    updater = updates.Updater(requests.Session(), HOME / "data" / "update", Path(sys.executable) if PACKAGED else None,
                              installed=not PORTABLE, options=sys.argv[1:], github=updates_from)
    threading.Thread(target=updater.clean, daemon=True).start()
    server.picker = Picker(data, [WSupercars(), Wallhaven(), AlphaCoders(), SupercarsNet()], Model(HOME / "model", data / "model.log"),
                           default_folder=_pictures() / "Car Wallpapers", home=HOME if PORTABLE else None,
                           runtime=Path(sys._MEIPASS) / "runtime" if PACKAGED else None, screens=window.screens,
                           updater=updater, cars=Cars(), welcome=True)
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
        print(f"{window.TITLE} is running at {server.address}\nPress Ctrl+C to stop it.", flush=True)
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
        return requests.get(address + "/style.css", timeout=3).headers.get("Server", "").startswith((NAME, EARLIER_NAME))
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


def end() -> None:
    """End the packaged app at once. Everything is stored and stopped by now, except for threads that may still answer the
    page. If one of those writes to the log while Python tidies up, Python crashes."""
    if sys.stdout:
        sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
