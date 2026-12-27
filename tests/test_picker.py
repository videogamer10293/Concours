import math
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from PIL import Image

from tests.fake_site import FERRARI, PORSCHE, FakeSession, car, photo, picture
from wallpaper_picker import updates
from wallpaper_picker import __version__, picker as picker_module
from wallpaper_picker.filters import is_very_white
from wallpaper_picker.picker import AHEAD, BATCH, Picker
from wallpaper_picker.library import Library
from wallpaper_picker.model import ModelError
from wallpaper_picker.site import SiteError
from wallpaper_picker.sizes import part_for
from wallpaper_picker.wsupercars import WSupercars


class FakeModel:
    """Stands in for the optional model. `renders` are the thumbnails it calls renders."""

    def __init__(self, installed=True, renders=()):
        self.installed, self.renders = installed, renders
        self.folder = Path("no model")
        self.server = "llama-server" if installed else None
        self.state, self.detail, self.scored = "off", "", 0
        self.broken = self.borrowed = False

    def start(self):
        self.state = "on" if self.installed else "missing"

    def stop(self):
        self.state = "off"

    def refresh(self):
        return self.state

    def ask(self, question, picture):
        if self.broken:
            self.state, self.detail = "error", "The model stopped answering."
            raise ModelError(self.detail)
        self.scored += 1
        return 0.9 if self.scored in self.renders else 0.1


def dates(count, same=1):
    """Dates going back from 2026, with `same` cars sharing each one."""
    return [(datetime(2026, 6, 1) - timedelta(days=n // same)).isoformat() for n in range(count)]


class PickerTest(unittest.TestCase):
    def make(self, *cars, model=None):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.temp / "Pictures" / "Car Wallpapers"
        self.session = FakeSession(cars)
        self.model = model or FakeModel()
        self.picker = Picker(self.temp / "data", [WSupercars(self.session, pause=0)], self.model, self.folder)
        self.site = self.picker.sites["wsupercars"]
        self.addCleanup(self.picker.stop)
        self.picker.library.change_settings({"screen": [2560, 1440]})
        return self.picker

    def work(self):
        """Run the background loop until it has nothing left to do."""
        for _ in range(2000):
            if not self.picker.step():
                return
        self.fail("the background loop never came to rest")

    def review(self, limit=BATCH):
        return self.picker.cards("review", limit)

    def files(self):
        return sorted(p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*")) if self.folder.exists() else []


class UsingTheSiteResponsibly(PickerTest):
    def test_loads_only_a_little_ahead_and_no_large_pictures(self):
        self.make(*[car(n, date) for n, date in enumerate(dates(200), 1)])
        self.work()
        self.assertEqual(self.session.count("/thumbnails/"), BATCH)
        self.assertLessEqual(self.session.count("/wp/v2/wallpapers"), 3)
        self.assertEqual(self.session.count("/wallpapers-regular/"), 0)

    def test_filters_and_page_share_one_copy_of_each_thumbnail(self):
        self.make(*[car(n, date, white=[0]) for n, date in enumerate(dates(5), 1)])
        self.work()
        for card in self.review() + self.picker.cards("hidden", BATCH):
            self.assertTrue(self.picker.thumbnail(card["id"]).startswith(b"\xff\xd8"))
        self.picker.change_settings({"hide_white": False})
        self.work()
        self.assertEqual(self.session.count("/thumbnails/"), 10, "of each car the white one and the next one")
        self.assertEqual(self.session.repeated("/thumbnails/"), [])

    def test_stops_looking_when_everything_is_filtered_out_and_nobody_is_there(self):
        self.enterContext(mock.patch.object(picker_module, "UNATTENDED", 60))
        self.make(*[car(n, date, white=range(3)) for n, date in enumerate(dates(100), 1)])
        self.work()
        self.assertEqual(self.picker.state()["loading"], "paused")
        self.assertLessEqual(len(self.session.asked), 60 + 5)
        before = len(self.session.asked)
        self.picker.carry_on()
        self.work()
        self.assertGreater(len(self.session.asked), before)

    def test_a_thumbnail_that_keeps_failing_is_left_for_another_day(self):
        self.make(car(1, "2026-01-01T00:00:00", wallpapers=2))
        self.session.broken["thumbnails/Brand/1-0"] = 500
        for _ in range(12):
            self.work()
            self.site.rest_until = 0  # as if the pause after an error were over
        self.assertEqual(self.session.count("1-0.jpg"), picker_module.TRIES)
        self.assertEqual(len(self.review()), 1)
        self.assertEqual(self.picker.state()["loading"], "finished")


    def test_loads_further_ahead_for_someone_who_decides_quickly(self):
        self.make(*[car(n, date, wallpapers=1) for n, date in enumerate(dates(200), 1)])
        self.work()
        self.picker.decide({card["id"]: "rejected" for card in self.review(10)})
        self.work()
        self.assertEqual(len(self.review(100)), BATCH + 10)
        for _ in range(5):
            self.picker.decide({card["id"]: "rejected" for card in self.review()})
            self.work()
        self.assertEqual((len(self.review(100)), self.picker.state()["ahead"]), (AHEAD, AHEAD))
        with mock.patch.object(picker_module, "PACE", 0):
            self.assertEqual(self.picker.state()["ahead"], BATCH, "a minute later")


class OnePhotoPerCar(PickerTest):
    def names(self, cards):
        return [self.picker.library.wallpaper(card["id"])["photo"].rsplit("/", 1)[1] for card in cards]

    def decide(self, name, decision):
        row, = self.picker.library._all("SELECT id FROM wallpapers WHERE photo LIKE ?", (f"%/{name}",))
        self.picker.decide({row["id"]: decision})
        self.work()

    def three_cars(self, **settings):
        self.make(*[car(n, date, **settings) for n, date in enumerate(dates(3), 1)])
        self.work()

    def test_shows_and_loads_only_the_first_photo_of_each_car(self):
        self.three_cars()
        self.assertEqual(self.names(self.review()), ["1-0", "2-0", "3-0"])
        self.assertEqual([(card["others"], card["opened"]) for card in self.review()], [(2, False)] * 3)
        self.assertEqual(self.session.count("/thumbnails/"), 3)
        self.assertEqual(self.picker.state()["filtering"], "finished")

    def test_the_others_follow_after_approving_and_after_rejecting(self):
        self.three_cars()
        self.decide("2-0", "rejected")
        self.assertEqual(self.names(self.review()), ["2-1", "2-2", "1-0", "3-0"])
        self.decide("1-0", "approved")
        self.assertEqual(self.names(self.review()), ["2-1", "2-2", "1-1", "1-2", "3-0"])
        self.assertEqual(self.session.count("/thumbnails/"), 7)

    def car_of(self, name):
        row, = self.picker.library._all("SELECT car FROM wallpapers WHERE photo LIKE ?", (f"%/{name}",))
        return row["car"]

    def test_the_photos_of_the_car_in_the_middle_come_first_and_together(self):
        self.make(*[car(n, date, wallpapers=20) for n, date in enumerate(dates(60), 1)])
        self.work()
        number = self.car_of("5-0")
        found = self.picker.gallery("review", number)
        self.assertEqual((self.names(found["cards"]), found["coming"]), (["5-0"], 19))
        self.picker.step()
        self.assertEqual(self.session.asked[-1].rsplit("/", 1)[1][:3], "5-1", "before anything else")
        self.work()
        found = self.picker.gallery("review", number)
        self.assertEqual((self.names(found["cards"]), found["coming"]), (["5-0", "5-1", "5-2", "5-3"], 16), "only the first few")
        self.assertNotIn("5-1", self.names(self.review(100)), "the page still shows one photo of each car")
        self.decide("5-0", "rejected")
        found = self.picker.gallery("review", number)
        self.assertEqual((len(found["cards"]), found["coming"]), (picker_module.WATCHED_AHEAD, 19 - picker_module.WATCHED_AHEAD))
        self.picker.decide({found["rest"]: "skipped"})  # while its next photo is on its way
        self.assertEqual(self.picker.gallery("review", number) | {"cards": []}, {"cards": [], "coming": 0, "rest": None})

    def test_gets_the_first_few_photos_of_the_next_cars_ready(self):
        self.make(*[car(n, date, wallpapers=12) for n, date in enumerate(dates(60), 1)])
        self.work()
        asked = self.session.count("/thumbnails/")
        self.picker.gallery("review", self.car_of("5-0"), [self.car_of(f"{n}-0") for n in (7, 9, 11)])
        self.work()
        self.assertEqual([self.session.count(f"/{n}-") for n in (5, 7, 9, 11, 8)], [4, 10, 10, 4, 1])
        self.assertEqual(self.session.count("/thumbnails/"), asked + 24)
        self.picker.watched = 0, 0.0  # nobody looks any more
        self.picker.upcoming = [self.car_of("8-0")]
        self.work()
        self.assertEqual(self.session.count("/8-"), 1)

    def test_the_photos_of_the_next_car_can_show_below_the_last_one(self):
        self.three_cars()
        car, following = self.car_of("1-0"), self.car_of("2-0")
        self.assertNotIn("next", self.picker.gallery("review", car))
        self.picker.gallery("review", car, [following])
        self.work()
        found = self.picker.gallery("review", car, [following])["next"]
        self.assertEqual((found["car"], found["coming"]), (following, 0))
        self.assertEqual(self.names(found["cards"])[:2], ["2-0", "2-1"])

    def test_can_show_only_photos_in_16_9(self):
        tall, wide = ["2800x2100", "3000x2000"], ["2560x1440"]
        self.make(car(3, "2026-01-03T00:00:00", sizes=tall), car(2, "2026-01-02T00:00:00", sizes=wide + tall),
                  car(1, "2026-01-01T00:00:00", sizes=tall))
        self.work()
        self.decide("1-0", "rejected")
        self.work()
        self.assertEqual(self.names(self.review()), ["1-1", "1-2", "3-0", "2-0"])
        self.picker.change_settings({"only_wide": True})
        asked = len(self.session.asked)
        self.work()
        self.assertEqual(self.names(self.review()), ["2-0"])
        self.assertEqual(len(self.session.asked), asked, "those of another shape are not even loaded")
        self.assertEqual({(card["title"][:5], card["reason"]) for card in self.picker.cards("hidden", 10)}, {("Car 1", "Not 16:9"), ("Car 3", "Not 16:9")})
        self.assertEqual(self.picker.state()["found"]["review"]["shape"], 3)
        self.assertEqual(self.picker.gallery("review", self.car_of("3-0")), {"cards": [], "coming": 0, "rest": None})
        self.picker.change_settings({"highest": True})
        self.assertEqual(self.review()[0]["size"], "2560x1440", "it is also saved in that shape, not in the largest size")

    def test_counts_only_the_photos_of_a_car_that_are_in_16_9(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        self.picker.library._all("UPDATE wallpapers SET sizes = '{\"3000x2000\": \"\"}' WHERE position = 1")
        self.picker.change_settings({"only_wide": True})
        self.assertEqual(self.review()[0]["others"], 1)

    def test_remembers_the_zoom(self):
        self.make()
        self.assertEqual(self.picker.state()["settings"]["zoom"], 1)
        self.picker.change_settings({"zoom": 1.46})
        self.assertEqual(self.picker.state()["settings"]["zoom"], 1.46)
        for wrong in 0, 11, True, "2", None, math.nan:
            with self.assertRaises(ValueError):
                self.picker.change_settings({"zoom": wrong})

    def test_does_not_wait_for_more_of_a_car_when_the_website_rests(self):
        self.three_cars()
        self.site.rest_until = math.inf
        self.assertEqual(self.picker.gallery("review", self.car_of("1-0"))["coming"], 0)

    def test_photos_that_were_set_aside_stay_together_too(self):
        self.three_cars(white=[0, 1])
        self.assertEqual(self.names(self.picker.gallery("hidden", self.car_of("2-0"))["cards"]), ["2-0", "2-1"])

    def test_the_model_checks_the_car_in_the_middle_first(self):
        self.make(*[car(n, date) for n, date in enumerate(dates(3), 1)])
        self.work()
        number = self.car_of("3-0")
        self.picker.gallery("review", number)
        self.work()
        ask = {"hide_white": False, "hide_renders": True, "only_photos": None, "only_wide": False, "likely_first": False,
               "threshold": 0.5, "model_in_use": True, "mixed": ""}
        with mock.patch.object(self.picker.library, "_view", return_value=ask):
            self.assertEqual(self.names([self.picker.library.next_unscored(["wsupercars"], number)]), ["3-0"])
            self.assertEqual(self.picker.library.gallery(number, True)["coming"], 3)

    def test_nothing_more_is_loaded_of_a_skipped_car(self):
        self.three_cars()
        self.decide("1-0", "skipped")
        self.assertEqual(self.names(self.review()), ["2-0", "3-0"])
        self.assertEqual(self.session.count("/thumbnails/"), 3)
        self.assertEqual(self.picker.state()["counts"]["rejected"], 1)
        self.assertEqual(self.names(self.picker.cards("rejected", 9)), ["1-0"])

    def test_skipping_can_be_undone_and_changed(self):
        self.three_cars()
        self.decide("3-0", "skipped")
        self.decide("3-0", "new")
        self.assertEqual(self.names(self.review()), ["3-0", "1-0", "2-0"], "it comes back at the top")
        self.decide("3-0", "skipped")
        self.decide("3-0", "approved")
        self.assertEqual(self.names(self.review()), ["3-1", "3-2", "1-0", "2-0"])

    def test_skipping_later_keeps_what_was_approved(self):
        self.three_cars()
        self.decide("1-0", "approved")
        self.decide("1-1", "skipped")
        self.assertEqual(self.names(self.review()), ["2-0", "3-0"])
        self.decide("1-0", "skipped")
        self.assertEqual(self.names(self.picker.cards("approved", 9)), ["1-0"])
        self.assertEqual(self.files(), ["1-0-2160.jpg"])

    def test_the_next_photo_stands_in_for_one_that_is_set_aside(self):
        self.three_cars(white=[0])
        self.assertEqual(self.names(self.review()), ["1-1", "2-1", "3-1"])
        self.assertEqual(self.names(self.picker.cards("hidden", 9)), ["1-0", "2-0", "3-0"])
        self.decide("1-1", "skipped")
        self.assertEqual(self.names(self.picker.cards("hidden", 9)), ["2-0", "3-0"])

    def test_a_missing_photo_does_not_hide_its_car(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.session.broken["thumbnails/Brand/1-0"] = 404
        self.work()
        self.assertEqual(self.names(self.review()), ["1-1"])

    def test_the_model_scores_only_what_is_in_turn(self):
        self.make(*[car(n, date) for n, date in enumerate(dates(3), 1)], model=FakeModel(renders=(1,)))
        self.picker.change_settings({"hide_renders": True})
        self.work()
        self.assertEqual((self.names(self.review()), self.model.scored), (["1-1", "2-0", "3-0"], 4))

    def test_the_rest_of_a_car_is_loaded_before_more_cars(self):
        self.make(*[car(n, date) for n, date in enumerate(dates(200), 1)])
        self.work()
        self.picker.decide({self.review()[-1]["id"]: "rejected"})
        before = len(self.session.asked)
        self.work()
        self.assertTrue(all(url.endswith(("24-1.jpg", "24-2.jpg")) for url in self.session.asked[before:before + 2]))


class ReadingTheLists(PickerTest):
    def test_no_car_is_missed_when_many_share_a_date(self):
        self.make(*[car(n, date, wallpapers=1) for n, date in enumerate(dates(83, same=17), 1)])
        seen = set()
        for _ in range(20):
            self.work()
            page = self.review()
            seen.update(card["title"] for card in page)
            self.picker.decide({card["id"]: "rejected" for card in page})
        self.assertEqual(len(seen), 83)
        self.assertEqual(self.picker.state()["loading"], "finished")

    def test_newest_cars_come_first_and_brands_can_be_viewed_alone(self):
        self.make(*[car(n, date, brand=PORSCHE if n % 2 else FERRARI, wallpapers=1) for n, date in enumerate(dates(40), 1)])
        self.work()
        self.assertEqual([c["title"] for c in self.review(3)], ["Car 1 – GT", "Car 2 – GT", "Car 3 – GT"])
        self.picker.change_settings({"brands": [FERRARI]})
        self.work()
        self.assertEqual([c["title"] for c in self.review(3)], ["Car 2 – GT", "Car 4 – GT", "Car 6 – GT"])
        self.assertEqual(len(self.review(100)), 20)

    def test_several_brands_can_be_viewed_together(self):
        self.make(*[car(n, date, brand=(PORSCHE, FERRARI, 141)[n % 3], wallpapers=1) for n, date in enumerate(dates(60), 1)])
        self.picker.library.set_brands([(141, "Fiat")])
        self.work()
        self.picker.change_settings({"brands": [FERRARI, PORSCHE]})
        self.work()
        numbers = [int(card["title"].split()[1]) for card in self.review(100)]
        self.assertEqual((len(numbers), numbers), (BATCH, sorted(numbers)), "newest first")
        self.assertEqual({number % 3 for number in numbers}, {0, 1})
        self.assertEqual(self.session.repeated("/thumbnails/"), [])
        for _ in range(3):
            self.picker.decide({card["id"]: "rejected" for card in self.review(100)})
            self.work()
        self.assertEqual((self.review(), self.picker.state()["filtering"]), ([], "finished"))
        self.assertEqual(self.picker.state()["counts"]["rejected"], 40)

    def test_a_hidden_brand_is_not_shown_and_not_loaded(self):
        self.make(*[car(n, date, brand=PORSCHE if n % 2 else FERRARI, wallpapers=1) for n, date in enumerate(dates(20), 1)])
        self.picker.library.set_brands([(PORSCHE, "Porsche"), (FERRARI, "Ferrari")])
        self.picker.change_settings({"hidden_brands": [PORSCHE]})
        self.work()
        self.assertEqual({int(card["title"].split()[1]) % 2 for card in self.review(100)}, {0})
        self.assertEqual((len(self.review(100)), self.session.count("/thumbnails/")), (10, 10))
        self.picker.change_settings({"brands": [PORSCHE]})
        self.work()
        self.assertEqual(self.review(), [], "hiding a brand goes before choosing it")
        self.picker.change_settings({"brands": [], "hidden_brands": []})
        self.work()
        self.assertEqual(len(self.review(100)), 20)

    def test_new_cars_on_the_site_turn_up_at_the_top(self):
        self.make(*[car(n, date, wallpapers=1) for n, date in enumerate(dates(5), 1)])
        self.work()
        self.session.cars += [car(100 + n, f"2026-07-{n + 1:02}T10:00:00", wallpapers=1) for n in range(13)]
        self.work()
        self.assertEqual(self.review(1)[0]["title"], "Car 1 – GT", "the list was checked a moment ago")
        with self.picker.library.db:
            self.picker.library.db.execute("UPDATE progress SET checked = ?", (time.time() - 2 * 24 * 3600,))
        self.work()
        self.assertEqual(self.review(1)[0]["title"], "Car 112 – GT")
        self.assertEqual(len(self.review(100)), 18)


class Statistics(PickerTest):
    def test_shows_what_share_was_approved_but_not_of_brands_with_few_decisions(self):
        self.make(*[car(n, date, brand=PORSCHE if n <= 12 else FERRARI, wallpapers=1) for n, date in enumerate(dates(21), 1)])
        self.work()
        cards = self.review(100)
        self.picker.decide({card["id"]: "approved" if n < 3 else "skipped" if n < 5 else "rejected" for n, card in enumerate(cards)})
        self.assertEqual(self.picker.statistics(), {
            "websites": [{"name": "wsupercars", "decided": 21, "approved": 3}],
            "brands": [{"name": "Porsche & friends", "decided": 12, "approved": 3}], "too_few": 1, "least": 10})
        self.picker.decide({cards[0]["id"]: "new"})
        self.assertEqual(self.picker.statistics()["websites"][0], {"name": "wsupercars", "decided": 20, "approved": 2})


class LikeliestFirst(PickerTest):
    def decided(self, approve):
        """The user has decided about 60 cars of two brands, always the newest, and there are 90 more."""
        self.make(*[car(n, date, brand=PORSCHE if n % 2 else FERRARI, wallpapers=1) for n, date in enumerate(dates(150), 1)])
        self.picker.library.set_brands([(PORSCHE, "Porsche"), (FERRARI, "Ferrari")])
        self.picker.change_settings({"likely_first": False})
        self.work()
        for _ in range(4):
            self.picker.decide({card["id"]: "approved" if self.brand(card) in approve else "rejected" for card in self.review(15)})
            self.work()
        self.picker.change_settings({"likely_first": True})
        self.work()

    def brand(self, card):
        return PORSCHE if int(card["title"].split()[1]) % 2 else FERRARI

    def test_a_brand_that_is_approved_more_often_comes_earlier_but_not_alone(self):
        self.decided([PORSCHE])
        self.assertTrue(self.picker.state()["choosing"])
        first = [self.brand(card) for card in self.review(20)]
        self.assertGreater(first.count(PORSCHE), 12)
        self.assertIn(FERRARI, first)
        self.assertEqual(first, [self.brand(card) for card in self.review(20)], "the order stays the same")
        self.picker.change_settings({"likely_first": False})
        self.assertEqual([self.brand(card) for card in self.review(6)], [PORSCHE, FERRARI] * 3)
        self.assertEqual(self.session.repeated("/thumbnails/"), [])

    def test_the_newest_come_first_until_there_is_enough_to_go_by(self):
        self.decided([])
        self.assertFalse(self.picker.state()["choosing"], "nothing was approved")
        self.assertEqual([self.brand(card) for card in self.review(6)], [PORSCHE, FERRARI] * 3)


class NewVersions(PickerTest):
    class GitHub:
        def __init__(self, tag, ok=True):
            self.tag, self.ok, self.asked = tag, ok, 0

        def get(self, *_, **__):
            self.asked += 1
            return mock.Mock(ok=self.ok, json=lambda: {"tag_name": self.tag})

    def ask(self, tag, ok=True):
        self.make()
        github = self.GitHub(tag, ok)
        self.picker.updater = updates.Updater(github, self.picker.data / "update")
        for _ in range(3):
            self.picker.look_for_update()
        self.assertEqual(github.asked, 1, "not again and again, with or without an answer")
        return self.picker.state()["update"]

    def test_tells_about_a_newer_one_until_the_user_skips_it(self):
        found = self.ask("v99.0.10")
        self.assertEqual(found["version"], "99.0.10")
        self.assertTrue(found["link"].endswith("/releases/tag/v99.0.10"))
        self.picker.change_settings({"skipped_update": "99.0.10"})
        self.assertIsNone(self.picker.state()["update"])

    def test_says_nothing_about_older_ones_or_without_a_clear_answer(self):
        for tag, ok in (("v0.9.0", True), (f"v{__version__}", True), ("v99.0.0", False), ("newest <b>", True), (None, True)):
            with self.subTest(tag):
                self.assertIsNone(self.ask(tag, ok))

    def test_looks_again_after_a_while_and_at_every_start(self):
        self.ask(f"v{__version__}")
        github = self.GitHub("v99.0.0")
        self.picker.updater = updates.Updater(github, self.picker.data / "update")
        self.picker.look_for_update()
        self.assertEqual(github.asked, 0)
        with mock.patch.object(picker_module.time, "monotonic", return_value=time.monotonic() + picker_module.UPDATES_AFTER):
            self.picker.look_for_update()
        self.assertEqual(self.picker.state()["update"]["version"], "99.0.0")
        self.picker.stop()
        newer = self.GitHub("v99.0.1")  # it came out just after the last look
        self.picker = Picker(self.temp / "data", [], FakeModel(), self.folder, updater=updates.Updater(newer, self.temp / "update"))
        self.addCleanup(self.picker.stop)
        self.picker.look_for_update()
        self.assertEqual(self.picker.state()["update"]["version"], "99.0.1")

    def test_does_not_ask_if_the_user_does_not_want_it(self):
        self.make()
        github = self.GitHub("v99.0.0")
        self.picker.updater = updates.Updater(github, self.picker.data / "update")
        self.picker.change_settings({"updates": False})
        self.picker.look_for_update()
        self.assertEqual((github.asked, self.picker.state()["update"]), (0, None))


class SavingWallpapers(PickerTest):
    def approve_first(self):
        card = self.review(1)[0]
        self.picker.decide({card["id"]: "approved"})
        return card["id"]

    def test_approving_downloads_one_file_into_one_flat_folder(self):
        self.make(car(1, "2026-01-01T00:00:00"), car(2, "2026-01-02T00:00:00"))
        self.work()
        for _ in range(2):
            self.picker.decide({card["id"]: "approved" for card in self.review(2)})
            self.work()
        self.assertEqual(self.files(), ["1-0-2160.jpg", "2-0-2160.jpg", "2-1-2160.jpg", "2-2-2160.jpg"])
        self.assertEqual(self.session.count("/wallpapers-regular/"), 4)
        self.assertTrue(all(card["saved"] for card in self.picker.cards("approved", 10)))

    def test_rejecting_downloads_nothing(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        self.picker.decide({card["id"]: "rejected" for card in self.review()})
        self.work()
        self.assertEqual((self.files(), self.session.count("/wallpapers-regular/")), ([], 0))

    def test_removing_an_approved_wallpaper_deletes_its_file_and_undo_brings_it_back(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        wallpaper = self.approve_first()
        self.work()
        self.picker.decide({wallpaper: "rejected"})
        self.assertEqual(self.files(), [])
        self.picker.decide({wallpaper: "approved"})
        self.work()
        self.assertEqual(self.files(), ["1-0-2160.jpg"])

    def test_changing_your_mind_during_the_download_leaves_no_file(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        wallpaper = self.approve_first()
        download = self.site.picture

        def slow(address):
            self.picker.decide({wallpaper: "rejected"})
            return download(address)

        self.site.picture = slow
        self.work()
        self.assertEqual(self.files(), [])

    def test_never_overwrites_a_file_that_was_already_there(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.folder.mkdir(parents=True)
        (self.folder / "1-0-2160.jpg").write_bytes(b"the user's own picture")
        self.work()
        wallpaper = self.approve_first()
        self.work()
        self.assertEqual(self.files(), ["1-0-2160-2.jpg", "1-0-2160.jpg"])
        self.picker.decide({wallpaper: "rejected"})
        self.assertEqual((self.folder / "1-0-2160.jpg").read_bytes(), b"the user's own picture")

    def test_a_wallpaper_the_user_already_had_is_neither_doubled_nor_deleted(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.folder.mkdir(parents=True)
        (self.folder / "1-0-2160.jpg").write_bytes(photo(1, 0))
        self.work()
        wallpaper = self.approve_first()
        self.work()
        self.assertEqual(self.files(), ["1-0-2160.jpg"])
        self.assertTrue(self.picker.cards("approved", 1)[0]["saved"])
        self.assertIn("already in the folder", self.picker.decide({wallpaper: "new"})[0])
        self.assertEqual(self.files(), ["1-0-2160.jpg"])

    def test_uses_the_next_best_size_when_a_file_is_missing(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.session.broken["1-0-2160"] = 404
        self.work()
        self.approve_first()
        self.work()
        self.assertEqual(self.files(), ["1-0-1600.jpg"])

    def test_says_when_a_wallpaper_is_gone_and_can_try_again(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        self.session.broken["wallpapers-regular"] = 404
        self.approve_first()
        self.work()
        self.assertIn("no longer has", self.picker.cards("approved", 1)[0]["problem"])
        self.assertEqual(self.picker.state()["counts"]["failed"], 1)
        self.session.broken.clear()
        self.picker.retry_saving()
        self.work()
        self.assertEqual(self.files(), ["1-0-2160.jpg"])

    def test_fetches_a_full_size_file_only_for_an_approved_wallpaper_and_only_once(self):
        self.make(car(1, "2026-01-02T00:00:00"), car(2, "2026-01-01T00:00:00"))
        self.work()
        first, second = self.review(2)
        self.picker.thumbnail(first["id"])
        self.picker.decide({second["id"]: "rejected"})
        self.work()
        self.assertEqual(self.session.count("/wallpapers-regular/"), 0)
        for decision in ("approved", "new", "approved"):
            self.picker.decide({first["id"]: decision})
            self.work()
        self.assertEqual(self.files(), ["1-0-2160.jpg"])
        self.assertEqual(self.session.count("/wallpapers-regular/"), 1)

    def test_the_full_picture_is_the_one_that_is_saved_and_is_downloaded_once(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        (card,) = self.review()
        size, data = self.picker.full_picture(card["id"])
        self.assertEqual((size, self.files()), (card["size"], []), "looking at it saves nothing")
        self.picker.decide({card["id"]: "approved"})
        self.work()
        self.assertEqual([file.read_bytes() for file in self.folder.iterdir()], [data])
        self.assertEqual(self.session.count("/wallpapers-regular/"), 1)
        self.site.recent.clear()
        self.assertEqual(self.picker.full_picture(card["id"]), (size, data), "from now on it comes from the folder")
        self.assertEqual(self.session.count("/wallpapers-regular/"), 1)

    def test_the_full_picture_is_the_next_best_one_if_the_best_is_missing(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        (card,) = self.review()
        self.session.broken[f"-{card['size'].split('x')[1]}.jpg"] = 404
        self.assertNotEqual(self.picker.full_picture(card["id"])[0], card["size"])
        self.session.broken["/wallpapers-regular/"] = 404
        self.site.recent.clear()
        with self.assertRaisesRegex(SiteError, "no longer has this wallpaper"):
            self.picker.full_picture(card["id"])

    def test_can_always_take_the_highest_resolution(self):
        self.make(car(1, "2026-01-01T00:00:00", sizes=["1920x1080", "2560x1600", "3000x2000"]))
        self.work()
        first, = self.review()
        self.assertEqual(first["size"], "2560x1600", "less of it is cropped on this screen")
        self.picker.decide({first["id"]: "approved"})
        self.work()
        self.picker.change_settings({"highest": True})
        second = self.review()[0]
        self.assertEqual(second["size"], "3000x2000")
        self.picker.decide({second["id"]: "approved"})
        self.work()
        self.assertEqual(self.files(), ["1-0-1600.jpg", "1-1-2000.jpg"])
        sizes = {card["id"]: card["size"] for card in self.picker.cards("approved", 9)}
        self.assertEqual(sizes, {first["id"]: "2560x1600", second["id"]: "3000x2000"}, "shows what was really saved")

    def test_a_resolution_that_an_earlier_version_took_from_one_of_the_screens_is_not_seen_as_chosen(self):
        for stored, screen, chosen in (([1920, 1080], (2560, 1440), False), ([1921, 1080], (2560, 1440), False),
                                       ([3840, 2160], (3840, 2160), True)):
            with self.subTest(stored), tempfile.TemporaryDirectory() as temp:
                library = Library(Path(temp) / "library.db")
                library.change_settings({"screen": stored})
                library.close()
                for _ in range(2):  # also the next time
                    picker = Picker(Path(temp), [], FakeModel(), Path(temp), screens=lambda: [(1920, 1080), (2560, 1440)])
                    self.assertEqual((picker.screen, picker.state()["screen"]["chosen"]), (screen, chosen))
                    picker.stop()

    def test_keeps_the_part_that_the_user_chose_and_otherwise_the_whole_file(self):
        self.make(car(1, "2026-01-01T00:00:00", wallpapers=2, sizes=("2560x1600",)))
        self.session.real_sizes = True
        self.work()
        one = self.review()[0]["id"]
        self.picker.set_cut(one, 1.0)
        self.assertEqual(self.review()[0]["cut"], 1.0)
        self.picker.decide({one: "approved"})
        self.assertRaises(ValueError, self.picker.set_cut, one, 0.5)
        self.work()
        two = self.review()[0]["id"]
        self.picker.decide({two: "approved"})
        self.work()
        cut, whole = [Image.open(self.folder / file) for file in sorted(self.files(), key=lambda name: "-cut" not in name)]
        self.assertAlmostEqual(cut.width / cut.height, 16 / 9, 2)
        self.assertLess(whole.width / whole.height, 1.7)
        self.assertEqual({card["size"] for card in self.picker.cards("approved", 9)}, {self.picker.cards("approved", 9)[0]["size"]})
        cut.close(), whole.close()
        for wrong in (-0.1, 2, "top", True):
            self.assertRaises(ValueError, self.picker.set_cut, two, wrong)

    def test_the_part_that_fits_the_screen(self):
        self.assertEqual(part_for((2560, 1707), (2560, 1440), 0), (0, 0, 2560, 1440))
        self.assertEqual(part_for((2560, 1707), (1920, 1080), 1), (0, 267, 2560, 1707))
        self.assertEqual(part_for((3440, 1440), (2560, 1440), 0.5), (440, 0, 3000, 1440))
        self.assertEqual(part_for((3840, 2160), (2560, 1440), 0.3), (0, 0, 3840, 2160))

    def test_marks_wallpapers_that_are_smaller_than_the_screen(self):
        self.make(car(1, "2026-01-01T00:00:00", sizes=["1920x1080"]), car(2, "2026-01-02T00:00:00"))
        self.work()
        self.assertEqual([(c["size"], c["small"]) for c in self.review()], [("3840x2160", False), ("1920x1080", True)])

    def test_a_folder_inside_the_app_moves_along_with_it(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.picker.home = old = self.temp / "app"
        self.picker.change_settings({"folder": str(old / "Wallpapers")})
        self.work()
        wallpaper = self.approve_first()
        self.work()
        self.picker.home = self.temp / "moved"
        old.rename(self.picker.home)
        self.assertEqual(self.picker.state()["settings"]["folder"], str(self.temp / "moved" / "Wallpapers"))
        file = self.picker.folder / "1-0-2160.jpg"
        self.assertTrue(file.exists())
        self.picker.decide({wallpaper: "rejected"})
        self.assertFalse(file.exists())

    def test_the_usual_folder_is_not_tied_to_this_computer(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.picker.change_settings({"folder": str(self.folder)})  # Settings always sends it along
        self.assertIsNone(self.picker.library.settings()["folder"])
        elsewhere = self.temp / "elsewhere"
        self.picker.change_settings({"folder": str(elsewhere)})
        self.assertEqual((self.picker.folder, self.picker.state()["own_folder"]), (elsewhere, None))

    def test_file_names_cannot_leave_the_folder(self):
        for address in ("https://x/a/..%2F..%2Fevil.jpg", "https://x/a/..%5C..%5Cevil.jpg", "https://x/a/%2e%2e"):
            name = picker_module._file_name(address)
            self.assertNotRegex(name, r"[/\\]|^\.")
            self.assertTrue(name.endswith(".jpg"))


class FilterProgress(PickerTest):
    def test_says_what_was_checked_and_why_it_rests(self):
        self.make(*[car(n, date, white=[0]) for n, date in enumerate(dates(200), 1)], model=FakeModel(renders=(1, 5)))
        self.assertEqual(self.picker.state()["filtering"], "working")
        self.work()
        self.picker.change_settings({"hide_renders": True})
        state = self.picker.state()
        self.assertEqual((state["filtering"], state["counts"]["review"], state["counts"]["unscored"]), ("working", 0, BATCH))
        self.work()
        state = self.picker.state()
        counts = state["counts"]
        self.assertEqual((state["filtering"], counts["review"], counts["renders"]), ("resting", BATCH, 2))
        self.assertEqual(counts["checked"], counts["review"] + counts["white"] + counts["renders"] + counts["copies"] + counts["duplicates"])
        self.picker.decide({self.review(1)[0]["id"]: "rejected"})
        self.assertEqual(self.picker.state()["filtering"], "working", "a decision makes room for the next one")
        self.assertEqual(self.picker.state()["counts"]["checked"], counts["checked"], "decided ones still count as checked")

    def test_says_when_there_is_nothing_left_to_check(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        self.assertEqual(self.picker.state()["filtering"], "finished")


class TheOptionalModel(PickerTest):
    def test_the_app_does_not_touch_the_model_unless_it_is_switched_on(self):
        self.make(*[car(n, date, wallpapers=1) for n, date in enumerate(dates(3), 1)])
        self.model.start = self.model.ask = lambda *a: self.fail("the model was used")
        self.picker.start()
        deadline = time.time() + 5
        while len(self.review()) < 3 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(len(self.review()), 3)

    def test_switching_it_on_sets_renders_aside_and_off_brings_them_back(self):
        self.make(*[car(n, date, wallpapers=1) for n, date in enumerate(dates(12), 1)], model=FakeModel(renders=(1, 5)))
        self.work()
        self.picker.change_settings({"hide_renders": True})
        self.assertEqual(self.review(), [], "wallpapers wait for their score")
        self.work()
        self.assertEqual((len(self.review()), self.model.scored), (10, 12))
        self.assertEqual([c["reason"] for c in self.picker.cards("hidden", 9)], ["Looks like a render"] * 2)
        self.picker.change_settings({"hide_renders": False})
        self.work()
        self.assertEqual((len(self.review()), self.model.state, self.model.scored), (12, "off", 12))

    def test_without_a_model_the_switch_goes_back_off(self):
        self.make(car(1, "2026-01-01T00:00:00"), model=FakeModel(installed=False))
        self.picker.change_settings({"hide_renders": True})
        self.work()
        state = self.picker.state()
        self.assertEqual((state["settings"]["hide_renders"], state["model"]["state"]), (False, "missing"))
        self.assertEqual(len(self.review()), 1)

    def test_if_the_model_breaks_wallpapers_are_shown_without_it(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.picker.change_settings({"hide_renders": True})
        self.model.broken = True
        with self.assertRaises(ModelError):
            self.work()
        self.work()
        self.assertEqual(len(self.review()), 1)
        self.assertEqual(self.picker.state()["model"]["detail"], "The model stopped answering.")

    def test_the_user_can_unload_it_and_the_filters_do_not_bring_it_back(self):
        self.make(*[car(n, date, wallpapers=1) for n, date in enumerate(dates(12), 1)], model=FakeModel(renders=(1, 5)))
        self.picker.change_settings({"hide_renders": True})
        self.picker.change_model("unload")
        self.work()
        for change in ({"hide_white": False}, {"without": {"review": []}}):
            self.picker.change_settings(change)
        self.picker.change_filters({"add": {"kind": "title", "text": "concept", "keep": False}})
        self.picker._tested(False)
        self.work()
        state = self.picker.state()
        self.assertEqual((state["model"]["state"], state["model"]["unloaded"], state["model"]["wanted"]), ("off", True, True))
        self.assertEqual((state["settings"]["hide_renders"], len(self.review()), self.model.scored), (True, 12, 0))
        self.picker.change_model("load")
        self.assertEqual((self.model.state, self.picker.state()["model"]["unloaded"]), ("on", False))
        self.work()
        self.assertEqual((len(self.review()), self.model.scored), (10, 12))

    def test_switching_on_a_filter_that_needs_it_loads_it_again(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.picker.change_filters({"add": {"kind": "picture", "text": "people", "keep": False}})
        number = self.picker.state()["filters"][0]["id"]
        for switch_on in (lambda: self.picker.change_settings({"hide_renders": True}),
                          lambda: self.picker.change_filters({"add": {"kind": "picture", "text": "a truck", "keep": False}}),
                          lambda: self.picker.change_filters({"id": number, "used": True})):
            self.picker.change_model("unload")
            self.assertEqual(self.model.state, "off")
            self.picker.change_filters({"id": number, "used": False})
            self.assertEqual(self.model.state, "off")
            switch_on()
            self.assertEqual(self.model.state, "on")


class WhiteBackgrounds(unittest.TestCase):
    def check(self, expected, *arguments):
        import io
        self.assertIs(is_very_white(Image.open(io.BytesIO(picture(*arguments)))), expected)

    def test_flags_white_and_nothing_else(self):
        self.check(True, (250, 250, 250))
        self.check(False, (40, 45, 50))
        self.check(False, (200, 200, 200))                       # pale grey studio
        self.check(False, (60, 60, 60), (390, 244), (255,) * 3)  # white car, dark background
        self.check(False, (255, 235, 200))                       # warm light

    def test_a_bright_sky_is_fine_but_a_white_surround_is_not(self):
        sky = Image.new("RGB", (390, 244), (60, 70, 60))
        sky.paste((250, 250, 250), (0, 0, 390, 60))
        self.assertFalse(is_very_white(sky))
        surround = Image.new("RGB", (390, 244), (250, 250, 250))
        surround.paste((60, 70, 60), (30, 24, 360, 220))
        self.assertTrue(is_very_white(surround))
