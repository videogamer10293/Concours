import hashlib
import io
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from subprocess import CompletedProcess
from unittest import mock

from tests.test_picker import FakeModel, PickerTest, car, dates
from wallpaper_picker import model_setup
from wallpaper_picker.model_setup import Download, ModelSetup

GOOD_CARD = "Available devices:\n  Vulkan0: Big Card (16211 MiB, 15377 MiB free)\n  Vulkan1: Small (512 MiB, 400 MiB free)\n"


def archive():
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as contents:
        contents.writestr("llama-server.exe", "the program")
    return file.getvalue()


class SetupModel(FakeModel):
    """Is installed as soon as its files are there, and answers the questions of the test."""

    def __init__(self, folder):
        super().__init__()
        self.folder, self.right = folder, True

    server = property(lambda self: next((str(path) for path in self.folder.rglob("llama-server.exe")), None), lambda self, value: None)
    installed = property(lambda self: bool(self.server) and len(list(self.folder.glob("*.gguf"))) == 2, lambda self, value: None)

    def ask(self, question, picture):
        self.scored += 1
        return 0.9 if self.scored == 1 and self.right else 0.1


class SettingUpTheModel(unittest.TestCase):
    def setUp(self):
        self.contents = {"program.zip": archive(), "brain.gguf": bytes(range(256)) * 12_000, "mmproj-eyes.gguf": b"eyes" * 1000}
        self.asked, self.cut, self.status, self.ranges, self.slow = [], 0, 200, True, 0
        test = self

        class Website(BaseHTTPRequestHandler):
            def do_GET(self):
                data = test.contents[self.path[1:]]
                start = int(self.headers.get("Range", "bytes=0-")[6:-1])
                test.asked.append((self.path[1:], start))
                if test.status != 200:
                    return self.send_error(test.status)
                if not test.ranges:
                    start = 0
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                if test.cut and self.path == "/brain.gguf":  # the connection breaks
                    test.cut -= 1
                    return self.wfile.write(data[start:start + 1_500_000])
                for part in range(start, len(data), 200_000):
                    self.wfile.write(data[part:part + 200_000])
                    time.sleep(test.slow)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Website)
        server.handle_error = lambda *_: None  # a paused download closes its connection
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        files = [Download(name, f"http://127.0.0.1:{server.server_port}/{name}", len(data), hashlib.sha256(data).hexdigest())
                 for name, data in self.contents.items()]
        self.answer = CompletedProcess([], 0, GOOD_CARD, "")
        for name, value in {"PROGRAM": files[0], "FILES": tuple(files[1:]), "PAUSE": 0.01, "CHUNK": 100_000}.items():
            self.enterContext(mock.patch.object(model_setup, name, value))
        self.enterContext(mock.patch.object(model_setup.sys, "platform", "win32"))
        self.enterContext(mock.patch.object(model_setup.subprocess, "run", lambda *_, **__: self.answer))
        self.runtime = self.temp / "runtime"
        self.runtime.mkdir()
        for name in model_setup.RUNTIME:
            (self.runtime / name).write_text("Microsoft's")
        self.model = SetupModel(self.temp / "model")
        self.tested = []
        self.setup = ModelSetup(self.model, self.runtime, self.tested.append)
        self.addCleanup(self.setup.close)

    def run_setup(self, action="start", **options):
        getattr(self.setup, action)(**options)
        self.setup.thread.join(20)
        return self.setup.state()

    def in_folder(self):
        return sorted(path.relative_to(self.model.folder).as_posix() for path in self.model.folder.rglob("*") if path.is_file())

    def test_sets_up_everything_on_a_new_computer(self):
        self.assertEqual((self.setup.state()["state"], self.setup.state()["there"]), ("none", 0))
        state = self.run_setup()
        self.assertEqual((state["state"], state["problem"], state["tried"]["card"], self.tested), ("ready", "", "Big Card", [True]))
        self.assertEqual(self.in_folder(), ["brain.gguf", "mmproj-eyes.gguf", "program/llama-server.exe", "program/msvcp140.dll",
                                            "program/vcruntime140.dll", "program/vcruntime140_1.dll"])
        self.assertEqual((state["there"], (self.model.folder / "brain.gguf").read_bytes()), (state["size"], self.contents["brain.gguf"]))

    def test_goes_on_where_the_connection_broke(self):
        self.cut = 1
        self.assertEqual(self.run_setup()["state"], "ready")
        self.assertEqual([start for name, start in self.asked if name == "brain.gguf"], [0, 1_500_000])
        self.assertEqual((self.model.folder / "brain.gguf").read_bytes(), self.contents["brain.gguf"])

    def test_works_with_a_server_that_sends_everything_again(self):
        self.cut, self.ranges = 1, False
        self.assertEqual(self.run_setup()["state"], "ready")
        self.assertEqual((self.model.folder / "brain.gguf").read_bytes(), self.contents["brain.gguf"])

    def test_can_be_paused_and_continued_later(self):
        self.slow = 0.05
        self.setup.start()
        for _ in range(400):
            if self.setup.step == "downloading" and any(name == "brain.gguf" for name, _ in self.asked) and self.setup.received:
                break
            time.sleep(0.01)
        self.setup.pause()
        self.setup.thread.join(5)
        state = self.setup.state()
        self.assertEqual((state["state"], state["problem"]), ("partly", ""))
        self.assertTrue(0 < state["there"] < state["size"])
        self.slow = 0
        self.setup = ModelSetup(self.model, self.runtime)  # after opening the app again
        self.assertEqual(self.run_setup()["state"], "ready")
        self.assertGreater(self.asked[-2][1], 0, "it did not start from the beginning")

    def test_never_uses_a_file_that_is_not_the_expected_one(self):
        self.contents["brain.gguf"] = b"x" * len(self.contents["brain.gguf"])
        state = self.run_setup()
        self.assertIn("not the file that was expected", state["problem"])
        self.assertEqual([name for name in self.in_folder() if "brain" in name], [])

    def test_says_why_a_download_failed_and_keeps_what_is_there(self):
        self.status = 404
        self.assertIn("error 404", self.run_setup()["problem"])
        self.assertEqual(len(self.asked), 1, "asking again does not help here")
        self.status = 503
        self.assertIn("could not be downloaded", self.run_setup()["problem"])
        self.assertEqual(len(self.asked), 1 + model_setup.TRIES)

    def test_checks_the_graphics_card_before_the_large_files(self):
        for cards, message in (("Available devices:\n  Vulkan0: Old Card (4096 MiB, 4000 MiB free)\n", "Old Card with 4 GB"),
                               ("Available devices:\n", "no graphics card")):
            self.answer = CompletedProcess([], 0, cards, "")
            state = self.run_setup()
            self.assertIn(message, state["weak"])
            self.assertEqual({name for name, _ in self.asked}, {"program.zip"})
        self.assertEqual(self.run_setup(anyway=True)["state"], "ready")

    def test_explains_what_a_computer_lacks(self):
        self.answer = CompletedProcess([], 0xC0000135, "", "")
        self.assertIn("Visual C++ Redistributable", self.run_setup()["problem"])
        self.answer = CompletedProcess([], 3, "", "")
        self.assertIn("does not start on this computer (error 3)", self.run_setup()["problem"])

    def test_needs_enough_disk_space(self):
        with mock.patch.object(model_setup.shutil, "disk_usage", return_value=mock.Mock(free=1000)):
            self.assertIn("not enough free space", self.run_setup()["problem"])
        self.assertEqual(self.asked, [])

    def test_notices_a_model_that_answers_wrongly(self):
        self.model.right = False
        state = self.run_setup()
        self.assertIn("wrong answers", state["problem"])
        self.assertEqual((self.tested, self.model.state), ([], "off"))

    def test_uses_a_program_that_the_user_already_has(self):
        own = self.model.folder / "llama.cpp" / "llama-server.exe"
        own.parent.mkdir(parents=True)
        own.write_text("their own")
        self.assertEqual(self.run_setup()["state"], "ready")
        self.assertNotIn("program.zip", {name for name, _ in self.asked})
        self.run_setup("remove")
        self.assertEqual(self.in_folder(), ["llama.cpp/llama-server.exe"], "what the app did not put there stays")

    def test_removes_the_model(self):
        self.run_setup()
        self.assertTrue(self.setup.state()["removable"])
        self.assertEqual((self.run_setup("remove")["state"], self.in_folder(), self.model.state), ("none", [], "off"))


class YourOwnFilters(PickerTest):
    def make(self, installed=True, count=30, **answers):
        """`answers`: which words the model sees in which photos (counting what it was asked about each)."""
        super().make(*[car(n, date, wallpapers=2) for n, date in enumerate(dates(count), 1)], model=FakeModel(installed))
        self.picker.change_settings({"hide_white": False})
        self.questions = []

        def ask(question, picture):
            self.questions.append(question)
            return 0.9 if any(f" {words}?" in question and len(self.questions) % often == 0 for words, often in answers.items()) else 0.1
        self.model.ask = ask
        self.work()

    def add(self, kind, text, keep=False):
        self.picker.change_filters({"add": {"kind": kind, "text": text, "keep": keep}})
        self.work()

    def titles(self, view="review"):
        return [card["title"] for card in self.picker.cards(view, 100)]

    def test_words_in_the_title_hide_wallpapers_without_a_model_or_a_download(self):
        self.make(installed=False)
        first, *others = self.titles()
        self.add("title", first.upper())
        self.assertNotIn(first, self.titles())
        self.assertIn(others[0], self.titles())
        (hidden,) = self.picker.cards("hidden", 10)
        self.assertEqual((hidden["title"], hidden["reason"]), (first, f"Title with {first.upper()}"))
        (own,) = self.picker.state()["filters"]
        self.assertEqual((own["hidden"], self.picker.state()["counts"]["unscored"]), (2, 0), "with the photo that was never loaded")
        self.assertEqual(self.picker.library._one("SELECT COUNT(*) FROM wallpapers w JOIN cars c ON c.id = w.car "
                                                  "WHERE c.title = ? AND w.thumb = 1", (first,))[0], 1)
        self.picker.change_filters({"id": own["id"], "used": False})
        self.assertEqual(self.titles()[0], first)

    def test_can_show_only_some_titles(self):
        self.make()
        third = self.titles()[2]
        self.add("title", f"nothing, {third}", keep=True)
        self.assertEqual(self.titles(), [third])

    def test_only_whole_words_count(self):
        from wallpaper_picker.library import has_words
        self.assertTrue(has_words("2026 Porsche 911 GT3 RS (992)", "suv, gt3"))
        self.assertFalse(has_words("Lamborghini Lightning", "GT, mini, ,"))
        self.assertTrue(has_words("Mercedes-AMG C++ Š", "c++"))

    def test_the_model_looks_for_what_the_user_describes(self):
        self.make(people=3)
        ready = len(self.titles())
        self.add("picture", " people? ")
        self.assertEqual(set(self.questions), {"Does this picture show people? Answer with one word, yes or no."})
        hidden = self.picker.cards("hidden", 100)
        self.assertEqual({card["reason"] for card in hidden}, {"Shows people"})
        (own,) = self.picker.state()["filters"]
        self.assertEqual((own["hidden"], self.picker.state()["found"]["review"]["own"]), (len(hidden), len(hidden)))
        self.assertGreater(len(hidden), ready // 4)
        asked = len(self.questions)
        self.picker.change_filters({"id": own["id"], "used": False})
        self.picker.change_filters({"id": own["id"], "used": True})
        self.work()
        self.assertEqual(len(self.questions), asked, "it never asks the same twice")

    def test_can_show_only_what_the_model_sees(self):
        self.make(snow=2)
        self.add("picture", "snow", keep=True)
        self.assertEqual({card["reason"] for card in self.picker.cards("hidden", 100)}, {"Does not show snow"})
        self.assertTrue(self.titles())

    def test_a_filter_for_pictures_needs_the_model(self):
        self.make(installed=False)
        with self.assertRaisesRegex(ValueError, "Set it up first"):
            self.add("picture", "people")
        self.assertEqual(self.picker.state()["filters"], [])

    def test_refuses_what_is_not_a_filter(self):
        self.make()
        for change in ({"add": {"kind": "title", "text": "x", "keep": False}}, {"add": {"kind": "title", "text": "a" * 101, "keep": True}},
                       {"add": {"kind": "sound", "text": "loud", "keep": False}}, {"add": {"kind": "title", "text": "one"}}, {"add": 1},
                       {"id": 7, "used": True}, {"remove": 7}, {}):
            with self.assertRaises(ValueError, msg=change):
                self.picker.change_filters(change)

    def test_a_removed_filter_is_forgotten(self):
        self.make(people=2)
        self.add("picture", "people")
        self.picker.change_filters({"remove": self.picker.state()["filters"][0]["id"]})
        self.assertEqual((self.picker.state()["filters"], self.picker.cards("hidden", 9)), ([], []))
        self.assertEqual(self.picker.library._one("SELECT COUNT(*) FROM answers")[0], 0)
        self.assertEqual(self.model.state, "off", "nothing needs it now")

    def test_a_new_model_is_used_at_once_and_a_removed_one_no_more(self):
        self.make()
        self.picker._tested(first=True)
        self.assertTrue(self.picker.library.settings()["hide_renders"] and self.picker.library.settings()["only_photos"])
        self.assertEqual(self.model.state, "on")
        self.picker.setup.folder = self.picker.setup.program = self.temp / "model"
        self.picker.change_model("remove")
        self.picker.setup.thread.join(5)
        self.assertFalse(self.picker.library.settings()["hide_renders"] or self.picker.library.settings()["only_photos"])
        self.assertEqual(self.model.state, "off")
        with self.assertRaises(ValueError):
            self.picker.change_model("sell")
