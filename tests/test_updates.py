import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import requests

from tests.fake_github import server
from wallpaper_picker import __main__ as start, updates

APP = {"Concours.exe": "new program", "_internal/library.dll": "new", "_internal/added/more.dll": "new", "licences/one.txt": "new"}


def write(folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


def read(folder):
    return {path.relative_to(folder).as_posix(): path.read_text() for path in folder.rglob("*") if path.is_file()}


class Updating(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home, self.offered = self.folder / "home", self.folder / "offered"
        self.offered.mkdir()
        self.mine = {"data/library.db": "choices", "model/big.gguf": "model", "Wallpapers/car.jpg": "car", "my notes.txt": "mine"}
        self.before = {"Concours.exe": "old program", "_internal/library.dll": "old", "_internal/gone.dll": "old"}
        write(self.home, self.mine | self.before)
        self.launched = self.enterContext(mock.patch.object(updates, "_launch"))
        self.launched.return_value.wait.return_value = 1  # in real life this ends the app

    def offer(self, version="99.0.0", files=APP):
        with zipfile.ZipFile(self.offered / f"concours-{version}-portable.zip", "w") as file:
            for name, text in files.items():
                file.writestr(f"Concours/{name}", text)
        (self.offered / f"concours-{version}-setup.exe").write_bytes(b"setup")

    def updater(self, **options):
        github = server(self.offered)
        threading.Thread(target=github.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(lambda: (github.shutdown(), github.server_close()))
        return updates.Updater(requests.Session(), self.home / "data/update", self.home / "Concours.exe",
                               github=f"http://127.0.0.1:{github.server_port}", **options)

    def test_the_portable_app_starts_the_new_version_to_finish(self):
        self.offer()
        updater = self.updater(options=["--port", "8799"])
        self.assertEqual(updates.newest(updater.session, updater.api), "99.0.0")
        updater.run()
        new = self.home / "data/update/new/Concours"
        self.assertEqual(self.launched.call_args[0][0], [str(new / "Concours.exe"), "--finish-update", str(self.home), "--port", "8799"])
        self.assertEqual(read(new), APP)
        self.assertIn("did not work", updater.state()["problem"], "it is still running")
        updater.clean()
        self.assertEqual(read(self.home), self.mine | self.before)

    def test_the_installed_app_starts_the_installer(self):
        self.offer()
        self.updater(installed=True, options=["--port", "8799"]).run()
        command = self.launched.call_args[0][0]
        self.assertEqual((Path(command[0]).name, command[1:]), ("concours-99.0.0-setup.exe", ["/SILENT", "/NORESTART", "/REOPEN=1", "/OPTIONS=--port 8799"]))

    def test_uses_nothing_that_is_not_what_github_describes(self):
        self.offer()
        for digest, size in (("sha256:" + "0" * 64, None), (None, None), ("sha256:" + "0" * 64, 5), ("", 10 ** 12)):
            updater = self.updater()
            about = updates._release(updater.session, updater.api)
            for one in about["assets"]:
                one["digest"], one["size"] = digest, size or one["size"]
            with mock.patch.object(updates, "_release", return_value=about):
                updater.run()
            self.assertTrue(updater.problem)
            self.assertIsNone(updater.step)
            self.assertEqual(list((self.home / "data/update").iterdir()), [])
        self.launched.assert_not_called()

    def test_never_goes_back_to_an_older_version(self):
        self.offer("0.1.0")
        updater = self.updater()
        updater.run()
        self.assertIn("no newer version", updater.problem)

    def test_says_so_when_there_is_no_internet(self):
        updater = updates.Updater(requests.Session(), self.home / "data/update", self.home / "Concours.exe", github="http://127.0.0.1:9")
        updater.run()
        self.assertIn("Try again later", updater.problem)

    def test_a_copy_that_runs_from_python_has_no_button(self):
        updater = updates.Updater(requests.Session(), self.folder)
        self.assertFalse(updater.state()["possible"])
        with self.assertRaises(updates.UpdateError):
            updater.start()

    def test_the_new_version_replaces_the_program_and_nothing_of_the_user(self):
        new = self.home / "data/update/new/Concours"
        write(new, APP)
        with mock.patch.object(sys, "executable", str(new / "Concours.exe")):
            closed, told = mock.Mock(), mock.Mock()
            updates.finish(self.home, ["--port", "8799"], closed, told)
        closed.assert_called_once_with(str(self.home / "Concours.exe"))
        told.assert_not_called()
        self.assertEqual(self.launched.call_args[0][0], [str(self.home / "Concours.exe"), "--port", "8799"])
        self.assertEqual({name: text for name, text in read(self.home).items() if not name.startswith("data/update/")}, self.mine | APP)

    def test_everything_is_as_it_was_if_a_part_cannot_be_replaced(self):
        new = self.home / "data/update/new/Concours"
        write(new, APP)
        rename = Path.rename

        def refuse(path, target):
            if path.parent.name == "ready" and path.name == "_internal":
                raise PermissionError(13, "Permission denied")
            return rename(path, target)
        with mock.patch.object(sys, "executable", str(new / "Concours.exe")), mock.patch.object(updates, "PATIENCE", 0.3), \
                mock.patch.object(Path, "rename", refuse):
            told = mock.Mock()
            updates.finish(self.home, [], mock.Mock(), told)
        self.assertIn("Permission denied", told.call_args[0][0])
        self.assertEqual({name: text for name, text in read(self.home).items() if not name.startswith("data/update/")}, self.mine | self.before)
        self.launched.assert_called_once()  # the one that was there opens again

    def test_only_the_packaged_app_takes_these_options(self):
        with mock.patch("sys.argv", ["app", "--finish-update", str(self.home)]), mock.patch.object(updates, "finish") as finish, \
                mock.patch.object(start, "run") as run:
            start.main()
        finish.assert_not_called()
        run.assert_not_called()
        with mock.patch("sys.argv", ["app", "--updates-from", "http://evil.example"]), mock.patch("sys.stderr"), \
                self.assertRaises(SystemExit):
            start.main()


@unittest.skipUnless(sys.platform == "win32", "Windows keeps the files of a running program")
class WhileItRuns(unittest.TestCase):
    def test_waits_for_a_program_that_is_still_closing(self):
        with tempfile.TemporaryDirectory() as folder:
            home, new = Path(folder, "home"), Path(folder, "new")
            write(home, {"_internal/open.txt": "old"})
            write(new, {"_internal/open.txt": "new"})
            holding = subprocess.Popen([sys.executable, "-c", "import sys,time; f=open(sys.argv[1]); print(1, flush=True); time.sleep(1)",
                                        str(home / "_internal/open.txt")], stdout=subprocess.PIPE)
            holding.stdout.readline()
            updates.replace(new, home, Path(folder, "update"))
            self.assertEqual(read(home), {"_internal/open.txt": "new"})
            holding.communicate()


if __name__ == "__main__":
    unittest.main()
