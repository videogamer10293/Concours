import json
import math
import tempfile
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import requests

from tests.fake_site import DARK, FakeSession, car, photo
from wallpaper_picker.picker import Picker
from wallpaper_picker.render_check import ModelError, RenderCheck
from wallpaper_picker.server import Server
from wallpaper_picker.wsupercars import Site


class TheLocalServer(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.server = Server(0)
        self.server.picker = Picker(temp / "data", Site(FakeSession([car(1, "2026-01-01T00:00:00")]), pause=0),
                                    RenderCheck(temp / "model", temp / "model.log", port=1), temp / "saved")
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
        self.assertIn("Car wallpaper picker", self.get("/").text)
        for path in ("/app.js", "/style.css"):
            self.assertEqual(self.get(path).status_code, 200)
        cards = self.get("/api/cards?view=review&limit=24").json()
        self.assertEqual(len(cards), 1)
        self.assertEqual(self.get(f"/thumb/{cards[0]['id']}").content, photo(1, 0))
        self.assertEqual(self.get("/api/state").json()["counts"]["review"], 1)

    def test_records_decisions(self):
        cards = self.get("/api/cards?view=review&limit=24").json()
        self.assertEqual(self.post("/api/decide", {"decisions": {cards[0]["id"]: "rejected"}}).json(), {"messages": []})
        self.work()
        self.assertEqual(len(self.get("/api/cards?view=review&limit=24").json()), 2)

    def test_opens_the_folder_of_approved_wallpapers(self):
        with mock.patch("wallpaper_picker.server.open_folder") as opened:
            self.assertEqual(self.post("/api/open-folder", {}).status_code, 200)
        folder = opened.call_args[0][0]
        self.assertEqual((folder.name, folder.is_dir()), ("saved", True))

    def test_full_screen_is_only_there_with_a_window(self):
        self.assertFalse(self.get("/api/state").json()["window"])
        self.assertEqual(self.post("/api/full-screen", {}).status_code, 404)
        self.server.full_screen = mock.Mock()
        self.assertTrue(self.get("/api/state").json()["window"])
        self.assertEqual(self.post("/api/full-screen", {}).status_code, 200)
        self.server.full_screen.assert_called_once_with()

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
        for body in ({"folder": "relative/path"}, {"screen": [0, 1]}, {"hide_white": "yes"}, {"brand": 999}, {"other": 1}):
            self.assertEqual(self.post("/api/settings", body).status_code, 400, body)


class AskingTheModel(unittest.TestCase):
    def ask(self, words):
        """Score a picture with a stand-in model that answers with these words and chances."""
        class Model(BaseHTTPRequestHandler):
            def do_GET(self):
                self.reply({"status": "ok"})

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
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

        server = HTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))
        check = RenderCheck(Path("nowhere"), Path("unused.log"), port=server.server_port)
        check.start()
        self.assertEqual(check.state, "on", "a model that is already running is used as it is")
        return check, check.score(DARK)

    def test_turns_yes_and_no_into_a_chance(self):
        self.assertAlmostEqual(self.ask({"Yes": 0.5, " yes": 0.1, "no": 0.2, "maybe": 0.2})[1], 0.75)

    def test_rejects_a_model_that_does_not_answer_the_question(self):
        with self.assertRaisesRegex(ModelError, "does not answer yes or no"):
            self.ask({"The": 0.9, "yes": 0.1})

    def test_reports_when_no_model_is_set_up(self):
        check = RenderCheck(Path("nowhere"), Path("unused.log"), port=1)
        check._command = lambda: None
        check.start()
        self.assertEqual(check.state, "missing")
