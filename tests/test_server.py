import base64
import io
import json
import math
import re
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import requests
from PIL import Image

from tests.fake_site import DARK, FakeSession, car, photo
from wallpaper_picker import slideshow
from wallpaper_picker.model import RENDER, Model, ModelError
from wallpaper_picker.picker import Picker
from wallpaper_picker.server import Server
from wallpaper_picker.wsupercars import WSupercars


class TheLocalServer(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.server = Server(0)
        self.server.picker = Picker(temp / "data", [WSupercars(FakeSession([car(1, "2026-01-01T00:00:00")]), pause=0)],
                                    Model(temp / "model", temp / "model.log", port=1), temp / "saved")
        self.work()
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), self.server.picker.stop()))

    def work(self):
        while self.server.picker.step():
            pass

    def get(self, path, **headers):
        return requests.get(self.server.address + path, headers=headers, timeout=5)

    def post(self, path, body, **headers):
        return requests.post(self.server.address + path, json=body, headers=headers, timeout=5)

    def test_serves_the_page_and_the_lists(self):
        self.assertIn("Concours", self.get("/").text)
        for path in ("/app.js", "/style.css"):
            self.assertEqual(self.get(path).status_code, 200)
        cards = self.get("/api/cards?view=review&limit=24").json()
        self.assertEqual(len(cards), 1)
        self.assertEqual(self.get(f"/thumb/{cards[0]['id']}").content, photo(1, 0))
        self.assertEqual(self.get("/api/state").json()["counts"]["review"], 1)

    def test_refuses_what_other_websites_ask(self):
        for where, status in (("cross-site", 400), ("same-site", 400), ("same-origin", 200), ("none", 200)):
            self.assertEqual(self.get("/api/state", **{"Sec-Fetch-Site": where}).status_code, status, where)
        self.assertEqual(self.get("/api/backup", **{"Sec-Fetch-Site": "cross-site"}).status_code, 400)

    def test_shows_the_error_log(self):
        self.assertRegex(self.get("/api/log").json()["text"], r"^Concours \d+\.\d+\.\d+ on ")

    def test_records_decisions(self):
        cards = self.get("/api/cards?view=review&limit=24").json()
        self.assertEqual(self.post("/api/decide", {"decisions": {cards[0]["id"]: "rejected"}}).json(), {"messages": []})
        self.work()
        self.assertEqual(len(self.get("/api/cards?view=review&limit=24").json()), 2)

    def test_a_backup_can_be_saved_and_restored(self):
        picker = self.server.picker
        card = self.get("/api/cards?view=review&limit=24").json()[0]["id"]
        self.post("/api/decide", {"decisions": {card: "rejected"}})
        picker.library.change_settings({"alphacoders_key": "secret-key-1", "hide_white": False})
        saved = self.get("/api/backup")
        self.assertIn("concours-backup-", saved.headers["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(saved.content)) as backup:
            self.assertNotIn(b"secret-key-1", backup.read("library.db"))
            self.assertIn(f"thumbs/{card}.jpg", backup.namelist())
        for _ in range(100):  # the last part arrives a moment before the app deletes its file
            if not list(picker.data.glob("backup-*")):
                break
            time.sleep(0.05)
        self.assertEqual([path.name for path in picker.data.glob("backup-*")], [])
        self.post("/api/decide", {"decisions": {card: "new"}})

        def send(content):
            return requests.post(self.server.address + "/api/restore", data=content, headers={"Content-Type": "application/zip"}, timeout=5)
        for wrong in (b"not a zip", saved.content[:-500]):
            self.assertIn("not a backup", send(wrong).json()["error"])
        self.assertEqual(self.post("/api/restore-now", {}).status_code, 400, "nothing was chosen")
        found = send(saved.content).json()
        self.assertEqual((found["decided"], found["approved"], found["here"]), (1, 0, 0))
        self.assertEqual(self.post("/api/restore-now", {}).status_code, 200)
        self.assertTrue(self.get("/api/state").json()["restoring"])
        self.assertEqual(len(self.get("/api/cards?view=rejected&limit=24").json()), 0, "not before the next start")

    def test_waits_until_windows_has_started_the_slideshow(self):
        with mock.patch("wallpaper_picker.slideshow.status", side_effect=[{"running": False}, {"running": True}]) as status:
            slideshow._wait_until_it_runs()
            self.assertEqual(status.call_count, 2)
        with mock.patch("wallpaper_picker.slideshow.status", return_value={"running": False}), \
                self.assertRaisesRegex(slideshow.SlideshowError, "did not start"):
            slideshow._wait_until_it_runs(patience=0)

    def test_only_shows_what_the_slideshow_of_windows_does(self):
        with mock.patch("wallpaper_picker.slideshow.status", return_value={"running": True, "folder": "elsewhere", "minutes": 60, "shuffle": True}), \
                mock.patch("wallpaper_picker.slideshow.start") as start:
            self.assertEqual(self.get("/api/slideshow").json()["ours"], False)
            self.assertIn("Approve one first", self.post("/api/slideshow", {"minutes": 60}).json()["error"])
            self.server.picker.folder.mkdir()
            (self.server.picker.folder / "car.jpg").touch()
            self.assertEqual(self.post("/api/slideshow", {"minutes": 7}).status_code, 400)
            start.assert_not_called()
            self.assertEqual(self.post("/api/slideshow", {"minutes": 10}).status_code, 200)
            start.assert_called_once_with(self.server.picker.folder, 10)

    def test_the_page_tells_which_screen_it_is_on(self):
        self.assertIsNone(self.get("/api/state").json()["screen"]["page"])
        state = self.post("/api/screen", {"size": [2560, 1440]}).json()
        self.assertEqual((state["settings"]["screen"], state["screen"]), ([2560, 1440], {"chosen": False, "largest": [2560, 1440], "page": [2560, 1440]}))
        self.assertEqual(self.post("/api/screen", {}).status_code, 400)

    def test_opens_the_folder_of_approved_wallpapers(self):
        with mock.patch("wallpaper_picker.server.open_folder") as opened:
            self.assertEqual(self.post("/api/open-folder", {}).status_code, 200)
        folder = opened.call_args[0][0]
        self.assertEqual((folder.name, folder.is_dir()), ("saved", True))

    def test_serves_the_picture_that_would_be_downloaded(self):
        (card,) = self.get("/api/cards?view=review&limit=5").json()
        self.assertEqual(self.post("/api/full", {"id": card["id"]}).json(), {"size": card["size"], "centered": None})
        reply = self.get(f"/full/{card['id']}")
        self.assertEqual((reply.status_code, reply.headers["Content-Type"]), (200, "image/jpeg"))
        for wrong in (999, "1", None, True):
            self.assertEqual(self.post("/api/full", {"id": wrong}).status_code, 400, wrong)
        self.server.picker.sites["wsupercars"].recent.clear()
        self.server.picker.sites["wsupercars"].session.broken["/wallpapers-regular/"] = 503
        reply = self.post("/api/full", {"id": card["id"]})
        self.assertEqual((reply.status_code, "asked for a break" in reply.json()["error"]), (400, True))

    def test_full_screen_is_only_there_with_a_window(self):
        self.assertFalse(self.get("/api/state").json()["window"])
        self.assertEqual(self.post("/api/full-screen", {}).status_code, 404)
        self.server.full_screen = mock.Mock()
        self.assertTrue(self.get("/api/state").json()["window"])
        self.assertEqual(self.post("/api/full-screen", {}).status_code, 200)
        self.server.full_screen.assert_called_once_with()

    def test_the_window_asks_where_to_save_a_backup(self):
        self.assertEqual(self.post("/api/save-backup", {}).status_code, 404)  # a browser downloads it
        data = self.server.picker.data
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder, "mine.zip")
            self.server.save_as = mock.Mock(return_value=place)
            self.assertEqual(self.post("/api/save-backup", {}).json(), {"saved": "mine.zip"})
            self.assertRegex(self.server.save_as.call_args[0][0], r"^concours-backup-[\d-]+\.zip$")
            self.assertTrue(zipfile.is_zipfile(place))
            self.server.save_as.return_value = Path(folder, "missing", "mine.zip")
            self.assertIn("could not be saved", self.post("/api/save-backup", {}).json()["error"])
        self.server.save_as.return_value = None  # cancelled
        self.assertEqual(self.post("/api/save-backup", {}).json(), {"saved": None})
        self.assertEqual(list(data.glob("backup-*")), [])

    def test_the_update_button_starts_the_update(self):
        self.assertEqual(self.post("/api/update", {}).status_code, 404)
        self.server.picker.updater = mock.Mock(**{"state.return_value": {}})
        self.assertEqual(self.post("/api/update", {}).status_code, 200)
        self.server.picker.updater.start.assert_called_once_with()

    def test_a_last_question_after_the_app_has_stopped_is_no_error(self):
        errors = io.StringIO()
        with mock.patch("sys.stderr", errors), mock.patch.object(self.server.picker, "state", side_effect=RuntimeError("Closed")):
            with self.assertRaises(requests.ConnectionError):
                self.get("/api/state")
            self.assertIn("Closed", errors.getvalue())
            errors.truncate(0)
            self.server.picker.stopping = True
            with self.assertRaises(requests.ConnectionError):
                self.get("/api/state")
        self.assertNotIn("Closed", errors.getvalue())

    def test_gives_the_photos_of_one_car(self):
        card, = self.get("/api/cards?view=review&limit=24").json()
        found = self.get(f"/api/gallery?view=review&car={card['car']}").json()
        self.assertEqual(([one["id"] for one in found["cards"]], found["coming"]), ([card["id"]], 2))
        for wrong in ("view=approved&car=1", "view=review&car=x", "view=review", "view=review&car=1&next=x"):
            self.assertEqual(self.get(f"/api/gallery?{wrong}").status_code, 400, wrong)

    def test_other_websites_cannot_use_it(self):
        self.assertEqual(self.get("/api/state", Host="evil.example").status_code, 400)
        self.assertEqual(self.post("/api/retry", {}, Origin="https://evil.example").status_code, 400)
        form = requests.post(self.server.address + "/api/decide", data={"decisions": "{}"}, timeout=5)
        self.assertEqual(form.status_code, 400)

    def test_answers_nonsense_with_an_error(self):
        for path in ("/thumb/999", "/preview/999", "/../library.db", "/data/library.db", "/thumb/../../x", "/nothing"):
            self.assertEqual(self.get(path).status_code, 404, path)
        self.assertEqual(self.get("/api/cards?view=secrets&limit=1").status_code, 400)
        for body in ([], {"decisions": {"1": "maybe"}}, {"decisions": {"x": "new"}}):
            self.assertEqual(self.post("/api/decide", body).status_code, 400, body)
        for body in ({"folder": "relative/path"}, {"screen": [0, 1]}, {"hide_white": "yes"}, {"brands": [999]}, {"brands": 11}, {"hidden_brands": [True]}, {"existing": "relative"}, {"other": 1},
                     {"without": {"review": ["elsewhere"]}}, {"without": {"settings": []}}, {"alphacoders_key": "two words"}):
            self.assertEqual(self.post("/api/settings", body).status_code, 400, body)


class ThePage(unittest.TestCase):
    def test_no_two_functions_have_the_same_name(self):
        """The browser would silently use the last one for both."""
        script = (Path(__file__).parent.parent / "wallpaper_picker" / "page" / "app.js").read_text(encoding="utf-8")
        names = re.findall(r"^(?:async )?function (\w+)", script, re.M)
        self.assertGreater(len(names), 50)
        self.assertEqual({name for name in names if names.count(name) > 1}, set())


class AskingTheModel(unittest.TestCase):
    def ask(self, words, picture=DARK):
        """Score a picture with a stand-in model that answers with these words and chances."""
        sent = self.sent = []

        class StandIn(BaseHTTPRequestHandler):
            def do_GET(self):
                self.reply({"status": "ok"})

            def do_POST(self):
                question = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                sent.append(question["messages"][0]["content"][0]["image_url"]["url"].partition("base64,")[2])
                top = [{"token": word, "logprob": math.log(chance)} for word, chance in words.items()]
                self.reply({"choices": [{"logprobs": {"content": [{"top_logprobs": top}]}}]})

            def reply(self, value):
                body = json.dumps(value).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StandIn)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))
        check = Model(Path("nowhere"), Path("unused.log"), port=server.server_port)
        check.start()
        self.assertEqual(check.state, "on", "a model that is already running is used as it is")
        return check, check.ask(RENDER, picture)

    def test_turns_yes_and_no_into_a_chance(self):
        self.assertAlmostEqual(self.ask({"Yes": 0.5, " yes": 0.1, "no": 0.2, "maybe": 0.2})[1], 0.75)

    def test_makes_a_picture_fit_the_model(self):
        for kind, size, expected in (("JPEG", (2560, 1440), ("PNG", (1024, 576))), ("WEBP", (350, 219), ("PNG", (350, 219))),
                                     ("JPEG", (432, 243), ("JPEG", (432, 243)))):
            file = io.BytesIO()
            Image.new("RGB", size).save(file, kind)
            self.ask({"yes": 0.9}, file.getvalue())
            image = Image.open(io.BytesIO(base64.b64decode(self.sent[0])))
            self.assertEqual((image.format, image.size), expected)

    def test_rejects_a_model_that_does_not_answer_the_question(self):
        with self.assertRaisesRegex(ModelError, "does not answer yes or no"):
            self.ask({"The": 0.9, "yes": 0.1})

    def test_a_question_that_unloading_cuts_short_is_not_a_problem(self):
        check, _ = self.ask({"yes": 0.9})
        for after, expected in ((lambda: None, "off"), (check.start, "on")):  # also if it was loaded again meanwhile
            check.start()

            def cut_short(*args, **kwargs):
                check.stop()
                after()
                raise requests.ConnectionError
            with mock.patch("wallpaper_picker.model.requests.post", cut_short), self.assertRaises(ModelError):
                check.ask(RENDER, DARK)
            self.assertEqual((check.state, check.detail), (expected, ""))
        check.stop()
        with self.assertRaisesRegex(ModelError, "not loaded"):
            check.ask(RENDER, DARK)
        self.assertEqual(check.state, "off")

    def test_reports_when_no_model_is_set_up(self):
        check = Model(Path("nowhere"), Path("unused.log"), port=1)
        check._command = lambda: None
        check.start()
        self.assertEqual(check.state, "missing")
