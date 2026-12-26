import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from wallpaper_picker import __main__ as start, model, window
from wallpaper_picker.server import Server


class SomethingElse(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass


class StartingTheApp(unittest.TestCase):
    def setUp(self):
        self.told = self.enterContext(mock.patch.object(window, "tell"))  # a real message box would wait for a click

    def occupy(self, server):
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))
        return server.server_port

    @unittest.skipUnless(sys.platform == "win32", "only the Windows installer needs this")
    def test_the_installer_closes_only_copies_of_the_installed_app(self):
        with tempfile.TemporaryDirectory() as folder:
            installed = Path(folder, "app.exe")
            shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "ping.exe"), installed)
            copy, other = [subprocess.Popen([program, "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
                           for program in (installed, "ping.exe")]
            self.addCleanup(lambda: (other.kill(), other.wait()))
            window.close_running(str(installed), patience=0.5)  # it has no window to close, so it has to be ended
            self.assertEqual((copy.wait(5), other.poll()), (1, None))

    def test_only_the_installed_app_can_be_closed_this_way(self):
        with mock.patch("sys.argv", ["app", "--close"]), mock.patch.object(start, "run") as run, \
                mock.patch.object(window, "close_running") as closed:
            start.main()
        run.assert_not_called()
        closed.assert_not_called()

    def test_a_second_start_shows_the_window_that_is_open(self):
        port = self.occupy(Server(0))
        with mock.patch.object(window, "bring_to_front", side_effect=[False, True]) as shown, \
                mock.patch("webbrowser.open") as browser:
            self.assertIsNone(start._server(port, own_window=True, open_browser=False))
        self.assertEqual(shown.call_count, 2)  # the first time it was still opening
        browser.assert_not_called()

    def test_a_second_start_uses_the_browser_if_there_is_no_window(self):
        port = self.occupy(Server(0))
        with mock.patch.object(window, "bring_to_front", return_value=False), \
                mock.patch.object(start, "CLOSING", 0), mock.patch("webbrowser.open") as browser:
            self.assertIsNone(start._server(port, own_window=True, open_browser=False))
        browser.assert_called_once_with(f"http://127.0.0.1:{port}")

    def test_waits_for_a_copy_that_is_closing(self):
        old = Server(0)
        threading.Thread(target=old.serve_forever, args=(0.05,), daemon=True).start()
        threading.Timer(0.5, lambda: (old.shutdown(), old.server_close())).start()
        with mock.patch.object(window, "bring_to_front", return_value=False):
            new = start._server(old.server_port, own_window=True, open_browser=False)
        self.addCleanup(new.server_close)
        self.assertEqual(new.server_port, old.server_port)
        self.told.assert_not_called()

    def test_says_when_another_program_uses_the_port(self):
        port = self.occupy(HTTPServer(("127.0.0.1", 0), SomethingElse))
        self.assertIsNone(start._server(port, own_window=True, open_browser=False))
        self.assertIn("used by another program", self.told.call_args[0][0])


class WhereTheDataIs(unittest.TestCase):
    def setUp(self):
        self.app = Path(self.enterContext(tempfile.TemporaryDirectory())) / "app"
        (self.app / "_internal").mkdir(parents=True)

    def place(self):
        with mock.patch.object(start, "PACKAGED", True), mock.patch("sys.executable", str(self.app / "app.exe")), \
                mock.patch.dict(os.environ, LOCALAPPDATA=str(self.app.parent / "local")):
            return start._place()

    def test_beside_the_portable_app_but_apart_from_the_installed_one(self):
        self.assertEqual(self.place(), (self.app, True))
        (self.app / "_internal" / "installed.txt").touch()
        self.assertEqual(self.place(), (self.app.parent / "local" / window.TITLE, False))

    def test_takes_over_the_choices_from_before_the_app_was_renamed(self):
        earlier, home = self.app.parent / window.EARLIER_TITLE, self.app.parent / window.TITLE
        for folder in ("data", "model"):
            (earlier / folder).mkdir(parents=True)
            (earlier / folder / "file").write_text(folder)
        with (earlier / "data" / "file").open():  # the old app is still open
            if os.name == "nt":
                self.assertIn("Close Car wallpaper picker", start._bring_along(home, patience=0))
                self.assertTrue((earlier / "model" / "file").exists())
        self.assertIsNone(start._bring_along(home))
        self.assertEqual([(home / folder / "file").read_text() for folder in ("data", "model")], ["data", "model"])
        self.assertFalse(earlier.exists())
        self.assertIsNone(start._bring_along(home), "the next time there is nothing to do")

    def test_never_replaces_choices_with_older_ones(self):
        earlier, home = self.app.parent / window.EARLIER_TITLE, self.app.parent / window.TITLE
        for folder in (earlier / "data", earlier / "model", home / "data"):
            folder.mkdir(parents=True)
        self.assertIsNone(start._bring_along(home))
        self.assertTrue((earlier / "data").exists() and (earlier / "model").exists())
        self.assertEqual([path.name for path in home.iterdir()], ["data"])

    def test_not_in_a_temporary_folder(self):
        self.assertIn("Unpack the whole zip file", start._cannot_stay(self.app / "data"))
        self.assertFalse((self.app / "data").exists())

    def test_not_where_it_cannot_write(self):
        with mock.patch("tempfile.gettempdir", return_value=str(self.app / "elsewhere")):
            self.assertIsNone(start._cannot_stay(self.app / "data"))
            self.assertEqual(list((self.app / "data").iterdir()), [])
            (self.app / "file").touch()
            self.assertIn("cannot write there", start._cannot_stay(self.app / "file" / "data"))


@unittest.skipUnless(os.name == "nt", "other systems leave this to the page")
class TheScreens(unittest.TestCase):
    def test_are_found_with_their_real_resolution(self):
        found = window.screens()
        self.assertTrue(found)
        for width, height in found:
            self.assertTrue(300 <= width <= 20000 and 300 <= height <= 20000, found)


@unittest.skipUnless(os.name == "nt", "uses a feature of Windows")
class TheModelOnWindows(unittest.TestCase):
    def test_ends_when_the_app_is_ended_by_force(self):
        code = ("import subprocess, sys, time; from wallpaper_picker.model import _end_with_the_app; "
                "model = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                "_end_with_the_app(model); print(model.pid, flush=True); time.sleep(60)")
        app = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                               cwd=Path(model.__file__).parent.parent)
        self.addCleanup(app.stdout.close)
        process = int(app.stdout.readline())
        self.assertTrue(_runs(process))
        app.kill()
        app.wait(10)
        end = time.monotonic() + 10
        while _runs(process) and time.monotonic() < end:
            time.sleep(0.1)
        self.assertFalse(_runs(process))


def _runs(process: int) -> bool:
    found = subprocess.run(["tasklist", "/FI", f"PID eq {process}", "/NH"], capture_output=True, text=True).stdout
    return str(process) in found
