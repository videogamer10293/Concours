"""What happens when a website changes, or sends something that no wallpaper website should. And the first start."""

import io
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import requests
from PIL import Image

from tests.fake_site import FakeAnswers, FakeSession, FakeWallhaven, car, photo
from tests.test_picker import FakeModel, PickerTest, dates
from wallpaper_picker import report, site as site_module
from wallpaper_picker.picker import MISSING, Picker
from wallpaper_picker.pictures import open_picture
from wallpaper_picker.site import NotFound, SiteError
from wallpaper_picker.supercars_net import SupercarsNet
from wallpaper_picker.wallhaven import Wallhaven
from wallpaper_picker.wsupercars import WSupercars


class AWebsiteThatChanged(PickerTest):
    def both(self, cars=12):
        self.make(*(car(n, date) for n, date in enumerate(dates(cars), 1)))
        self.other = FakeWallhaven([(f"abc{n}", date) for n, date in enumerate(dates(10))])
        self.picker.stop()
        self.picker = Picker(self.temp / "both", [WSupercars(self.session, pause=0), Wallhaven(self.other, pause=0)], self.model, self.folder)
        self.addCleanup(self.picker.stop)
        self.site = self.picker.sites["wsupercars"]
        self.quiet = self.enterContext(mock.patch("traceback.print_exc"))

    def shown(self):
        return {card["site"] for card in self.review()}

    def test_other_values_are_noticed_and_the_other_websites_go_on(self):
        self.both()
        self.session._post = lambda c: {"id": c["id"], "when": c["date"]}
        self.work()
        self.assertEqual(self.shown(), {"Wallhaven"})
        self.assertRegex(self.picker.state()["trouble"], "wsupercars seems to have changed.*report it")
        self.assertEqual(self.session.count("/wp/v2/wallpapers"), 1, "it is not asked again and again")
        self.assertTrue(self.quiet.called, "the reason is in the error log")

    def test_pages_without_any_picture_are_not_taken_as_read(self):
        self.both()
        right = self.session._post
        self.session._post = lambda c: right(c) | {"content": {"rendered": "<p>All new!</p>"}}
        self.work()
        self.assertEqual(self.shown(), {"Wallhaven"})
        self.assertIsNone(self.picker.library.progress("wsupercars", 0))
        self.session._post = right  # a later version of the app can read it, or the website changed back
        self.site.changed_until = 0
        self.work()
        self.assertEqual(self.shown(), {"Wallhaven", "wsupercars"})
        self.assertIsNone(self.picker.state()["trouble"])

    def test_previews_that_moved_are_not_given_up(self):
        self.both()
        self.session.broken["/thumbnails/"] = 404
        self.work()
        self.assertEqual(self.session.count("/thumbnails/"), MISSING)
        self.assertRegex(self.picker.state()["trouble"], "previews of wsupercars are not where they were")
        states = {row["thumb"] for row in self.picker.library._all("SELECT thumb FROM wallpapers WHERE photo LIKE 'wsupercars%'")}
        self.assertEqual(states, {0, -2}, "tried again after the next start")

    def test_one_missing_preview_is_nothing_special(self):
        self.both()
        self.session.broken["/1-0.jpg"] = 404
        self.work()
        self.assertIsNone(self.picker.state()["trouble"])

    def test_what_is_known_already_can_still_be_reviewed_and_saved(self):
        self.both()
        self.work()
        self.site.changed_until = time.monotonic() + 1000
        first = next(card for card in self.review() if card["site"] == "wsupercars")
        self.picker.decide({first["id"]: "approved"})
        self.work()
        self.assertTrue(next(card for card in self.picker.cards("approved", 10))["saved"])

    def test_lists_that_are_gone(self):
        self.both()
        self.session.broken["/wp/v2/wallpapers"] = 404
        self.work()
        self.assertRegex(self.picker.state()["trouble"], "wsupercars seems to have changed")

    def test_answers_that_are_not_data(self):
        self.both()
        self.session._post = None
        with mock.patch.object(FakeSession, "_search", side_effect=lambda params: []), mock.patch("tests.fake_site.json.dumps", return_value="<html>"):
            for attempt in range(3):
                self.assertFalse(self.site.changed_left())
                self.site.rest_until = 0
                with self.assertRaises(SiteError):
                    self.site.read(self.site.older, None, None, [])
        self.assertTrue(self.site.changed_left())


class PostsWithoutPhotos(unittest.TestCase):
    def test_a_few_are_normal_and_many_in_a_row_are_not(self):
        site = SupercarsNet(FakeAnswers(), pause=0)
        post = {"id": 1, "date": "2026-01-01T00:00:00", "title": {"rendered": "News"}, "link": "", "categories": [], "content": {"rendered": "<p>Text"}}
        for _ in range(site.most_empty - 1):
            site._gallery(post)
        with self.assertRaises(ValueError):
            site._gallery(post)
        with self.assertRaises(ValueError):  # and still after a pause
            site._gallery(post)
        small = '<img width="300" height="200" src="https://www.supercars.net/blog/wp-content/uploads/2012/01/a.jpg">'
        site._gallery(post | {"content": {"rendered": small}})
        self.assertEqual(site.empty, 0, "a picture that is too small is still a picture")


class ThingsThatNoWebsiteShouldSend(PickerTest):
    def test_only_a_page_of_the_website_can_be_opened(self):
        self.make()
        good = "https://www.wsupercars.com/wallpapers/x/"
        self.assertEqual(self.site.page_of(good), good)
        for bad in ("file:///C:/Windows/System32/calc.exe", "ms-settings:", "http://www.wsupercars.com/", "https://example.com/", "javascript:alert(1)",
                    "\\\\server\\program.exe", "https://example.com\\@www.wsupercars.com/", "https://a@www.wsupercars.com/", "https://[", ""):
            self.assertEqual(self.site.page_of(bad), "https://wsupercars.com/", bad)

    def test_the_page_never_gets_another_address(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        self.picker.library.db.execute("UPDATE cars SET link = 'file:///C:/program.exe'")
        self.assertEqual(self.review()[0]["link"], "https://wsupercars.com/")

    def test_only_the_usual_formats_are_opened(self):
        for kind, fine in (("JPEG", True), ("PNG", True), ("WEBP", True), ("BMP", False), ("GIF", False), ("TIFF", False), ("PCX", False), ("TGA", False)):
            file = io.BytesIO()
            Image.new("RGB", (20, 10)).save(file, kind)
            if fine:
                self.assertEqual(open_picture(file.getvalue()).format, kind)
            else:
                with self.assertRaises(OSError, msg=kind):
                    open_picture(file.getvalue())

    def test_a_file_that_is_far_too_large_is_not_read_to_its_end(self):
        self.make()
        address = "https://www.wsupercars.com/thumbnails/Brand/1-0.jpg"
        read = []

        class Endless(requests.Response):
            def iter_content(self, size, decode_unicode=False):
                while True:
                    read.append(size)
                    yield b"x" * size

        def get(url, **_):
            reply = Endless()
            reply.status_code, reply.url, reply._content_consumed = 200, url, True
            return reply
        with mock.patch.object(self.session, "get", get), mock.patch.object(site_module, "LARGEST_PREVIEW", 1_000_000):
            with self.assertRaisesRegex(NotFound, "far too large"):
                self.site.thumbnail(address)
        self.assertLess(sum(read), 2_000_000)


class TheFirstStart(PickerTest):
    def start(self):
        picker = Picker(self.temp / "new", [WSupercars(self.session, pause=0)], FakeModel(), self.folder, welcome=True)
        self.addCleanup(picker.stop)
        return picker

    def test_no_website_is_asked_before_the_user_has_chosen(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        picker = self.picker = self.start()
        self.work()
        self.assertEqual((self.session.asked, picker.state()["welcome"]), ([], True))
        with self.assertRaises(ValueError):
            picker.change_settings({"folder": "not a full path", "welcomed": True})
        self.assertTrue(picker.state()["welcome"])
        picker.change_settings({"without": {"review": [], "hidden": []}, "welcomed": True})
        self.work()
        self.assertEqual((picker.state()["welcome"], len(self.review())), (False, 1))
        picker.stop()
        self.assertFalse(self.start().welcome, "only once")

    def test_someone_who_used_an_earlier_version_is_not_welcomed(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        self.picker.stop()
        (self.temp / "data").rename(self.temp / "new")
        self.assertFalse(self.start().welcome)


class TheErrorLog(unittest.TestCase):
    def test_leaves_out_the_name_of_the_user(self):
        data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertIn("No errors", report.text(data))
        report.begin(data)
        with open(data / report.LOG, "a", encoding="utf-8") as log, mock.patch("pathlib.Path.home", return_value=Path("C:/Users/Some One")):
            log.write("File \"C:\\Users\\Some One\\Desktop\\a.py\"\n'c:\\\\Users\\\\some one\\\\b.jpg' of SOME ONE, not of awesome onerous\n")
            log.flush()
            text = report.text(data)
        self.assertIn('File "~\\Desktop\\a.py"', text)
        self.assertIn("'~\\\\b.jpg' of (user), not of awesome onerous", text)

    def test_stays_small(self):
        data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (data / report.LOG).write_text("x" * (report.LARGEST + 1))
        report.begin(data)
        self.assertLess((data / report.LOG).stat().st_size, report.LARGEST / 4)
        self.assertLess(len(report.text(data)), report.SHOWN + 200)


if __name__ == "__main__":
    unittest.main()
