"""The websites next to wsupercars, and using several at the same time."""

import json
import time
import unittest


from tests.fake_site import (FERRARI, FakeAlphaCoders, FakeAnswers, FakeSession, FakeWallhaven, car, gallery_picture)
from tests.test_picker import FakeModel, PickerTest, dates
from wallpaper_picker.alphacoders import AlphaCoders
from wallpaper_picker.model import ART, CAR, RENDER
from wallpaper_picker.picker import BATCH, Picker
from wallpaper_picker.site import SiteError
from wallpaper_picker.supercars_net import SupercarsNet
from wallpaper_picker.wallhaven import Wallhaven
from wallpaper_picker.wsupercars import WSupercars

SETTINGS = {"screen": [2560, 1440], "alphacoders_key": "right-key"}


class ReadingWallhaven(unittest.TestCase):
    def test_asks_for_large_wide_photos_of_cars(self):
        session = FakeWallhaven([(f"abc{n}", date) for n, date in enumerate(dates(30))])
        site = Wallhaven(session, pause=0)
        site.set_up(SETTINGS)
        page = site.page(None, 1)
        self.assertEqual((len(page.cars), page.last, site.page({"id": 1, "name": "Aston Martin"}, 2).last), (24, False, True))
        self.assertEqual(page.cars[0].wallpapers, [
            ("wallhaven:abc0", "https://th.wallhaven.cc/lg/xx/abc0.jpg", {"3840x2160": "https://w.wallhaven.cc/full/xx/wallhaven-abc0.jpg"})])
        first, second = session.lists()
        self.assertEqual((first["atleast"], first["purity"], first["q"][:15]), ("2560x1440", "100", '+car -"render" '))
        self.assertIn('+"Aston Martin"', second["q"])


class ReadingAlphaCoders(unittest.TestCase):
    def site(self, key="right-key"):
        session = FakeAlphaCoders([(n, date) for n, date in enumerate(dates(31), 1)])
        site = AlphaCoders(session, pause=0)
        site.set_up(SETTINGS | {"alphacoders_key": key})
        return site, session

    def test_reads_photos_with_the_users_key(self):
        site, session = self.site()
        page = site.page(None, 1)
        self.assertEqual((len(page.cars), page.last, site.page(None, 2).last), (30, False, True))
        self.assertEqual((page.cars[0].title, page.cars[0].wallpapers[0]), ("Photo 1", (
            "alphacoders:1", "https://images8.alphacoders.com/1/thumb-350-1.webp", {"3000x2000": "https://images8.alphacoders.com/1/1.jpg"})))
        self.assertEqual({key: session.lists()[0][key] for key in ("term", "width", "operator")}, {"term": "car", "width": 2560, "operator": "min"})

    def test_says_when_the_key_is_wrong_and_goes_on_with_a_new_one(self):
        site, _ = self.site("wrong-key")
        with self.assertRaisesRegex(SiteError, "did not accept your key"):
            site.page(None, 1)
        self.assertGreater(site.rest_left(), 3000)
        site.set_up(SETTINGS)
        self.assertEqual(len(site.page(None, 1).cars), 30)
        self.assertFalse(self.site(None)[0].ready)

    def test_never_shows_the_key_in_a_message(self):
        site, session = self.site()
        session.down = True
        with self.assertRaises(SiteError) as caught:
            site.page(None, 1)
        self.assertNotIn("right-key", str(caught.exception) + str(caught.exception.__cause__) + site.trouble)
        self.assertTrue(caught.exception.__suppress_context__)


class FakeSupercars(FakeAnswers):
    posts = []

    def answer(self, url, params):
        if url.endswith("/categories"):
            return [{"id": 56, "name": "Ferrari"}, {"id": 57, "name": "Ferrari Classiche"}]
        return self.posts

    def get(self, url, params=None, timeout=None, stream=False):
        reply = super().get(url, params, timeout, stream)
        reply.headers["X-WP-Total"] = "15"
        return reply


def post(number, content, title="Photo Gallery", categories=(13,)):
    return {"id": number, "date": "2026-01-01T00:00:00", "title": {"rendered": title}, "link": f"https://www.supercars.net/blog/{number}/",
            "content": {"rendered": content}, "categories": list(categories)}


class ReadingSupercarsNet(unittest.TestCase):
    def read(self, *posts, brand=None):
        self.session = FakeSupercars()
        self.session.posts = list(posts)
        self.page = SupercarsNet(self.session, pause=0).page(brand, 3)
        return [car.wallpapers for car in self.page.cars]

    def test_finds_the_photos_of_a_gallery_in_all_their_sizes(self):
        (photos,) = self.read(post(1, gallery_picture("Porsche-1") + gallery_picture("Race%20Car", 1500, 1000)))
        base = "https://www.supercars.net/blog/wp-content/uploads/2026/10/"
        self.assertEqual(photos[0], ("supercars.net:2026/10/Porsche-1", base + "Porsche-1-770x433.jpg",
                                     {"2560x1440": base + "Porsche-1-scaled.jpg", "1536x864": base + "Porsche-1-1536x864.jpg"}))
        self.assertEqual((photos[1][0], len(photos), self.page.last), ("supercars.net:2026/10/Race Car", 2, True))

    def test_leaves_out_what_cannot_be_a_wallpaper(self):
        elsewhere = gallery_picture("a").replace("www.supercars.net", "example.com")
        self.assertEqual(self.read(post(1, gallery_picture("small", 1024, 683, (300,)) + gallery_picture("portrait", 1600, 2400) + elsewhere
                                        + '<img src="x.jpg"><img width="1" height="0">')), [[]])

    def test_leaves_out_what_is_for_members_only(self):
        self.assertEqual(self.read(post(1, gallery_picture("a"), "Spa Classic (2024) &#8211; Subscriber Only Photo Gallery")), [[]])
        self.assertEqual(self.session.lists()[0]["categories_exclude"], 11272)

    def test_a_post_outside_the_photo_categories_needs_a_gallery(self):
        several = "".join(gallery_picture(f"p{n}") for n in range(5))
        found = self.read(post(1, several, categories=(56,)), post(2, gallery_picture("a"), categories=(56,)), post(3, gallery_picture("a")))
        self.assertEqual([len(photos) for photos in found[:3]], [5, 0, 1])

    def test_reads_the_photo_categories_and_all_posts(self):
        self.read(post(1, ""))
        photos, everything = self.session.lists()
        self.assertEqual((photos["categories"], photos["offset"]), ("13,2335,261,13063,12314", 10))
        self.assertEqual(("categories" in everything, everything["offset"]), (False, 10))

    def test_a_brand_has_its_own_galleries_and_not_every_one_that_mentions_it(self):
        self.read(post(1, "", categories=(56, 261)), post(2, "", "1962 Ferrari 250 GTO"), post(3, "", "Le Mans"),
                  brand={"id": 1, "name": "ferrari"})
        self.assertEqual({car.number for car in self.page.cars}, {"1", "2"})
        lists = [params for params in self.session.lists() if "offset" in params]
        self.assertEqual([(params["categories"], params.get("search")) for params in lists], [("13,2335,261,13063,12314", "ferrari"), (56, None)])

    def test_what_is_new_comes_from_the_list_of_all_posts(self):
        self.read(post(1, ""))
        self.session.asked.clear()
        site = SupercarsNet(self.session, pause=0)
        for newest, last in (("2025-12-31T00:00:00", False), ("2026-01-01T00:00:00", True)):
            self.assertEqual(site.newer(None, {"checking": 0, "newest": newest}, []).last, last)
        self.assertFalse(any("categories" in params for params in self.session.lists()))

    def test_never_sends_the_word_that_its_firewall_refuses(self):
        self.read(post(1, ""), brand={"id": 1, "name": "Ferrari"})
        self.assertFalse(any({"order", "orderby"} & set(params) for params in self.session.lists()))


class SeveralWebsites(PickerTest):
    def make(self, cars=30, photos=30, model=None, key=None):
        super().make(*[car(n, date, wallpapers=2) for n, date in enumerate(dates(cars), 1)], model=model or FakeModel(installed=False))
        self.picker.stop()
        self.wallhaven = FakeWallhaven([(f"w{n}", f"2020-01-01T00:00:{59 - n:02}") for n in range(photos)])
        self.alphacoders = FakeAlphaCoders([(n, "2019-01-01T00:00:00") for n in range(1, photos + 1)])
        self.picker = Picker(self.temp / "more", [WSupercars(self.session, 0), Wallhaven(self.wallhaven, 0), AlphaCoders(self.alphacoders, 0)],
                             self.model, self.folder)
        self.addCleanup(self.picker.stop)
        self.picker.change_settings({"screen": [2560, 1440]} | ({"alphacoders_key": key} if key else {}))
        return self.picker

    def sites(self, view="review", limit=BATCH):
        return [card["site"] for card in self.picker.cards(view, limit)]

    def test_the_page_takes_turns_between_them(self):
        self.make(key="right-key")
        self.work()
        self.assertEqual(self.sites()[:6], ["Alpha Coders", "Wallhaven", "wsupercars"] * 2)
        self.assertEqual({site: self.sites().count(site) for site in set(self.sites())}, {"Alpha Coders": 8, "Wallhaven": 8, "wsupercars": 8})
        self.assertEqual((len(self.wallhaven.pictures()), len(self.wallhaven.lists())), (8, 1), "no more than the page needs")

    def test_a_long_queue_from_one_does_not_keep_the_others_away(self):
        self.make(cars=60)
        self.picker.change_settings({"without": {"review": ["wallhaven"]}})
        self.work()
        self.picker.change_settings({"without": {"review": []}})
        self.work()
        self.assertEqual(self.sites()[:4], ["Wallhaven", "wsupercars"] * 2)
        self.assertEqual(self.sites().count("Wallhaven"), BATCH // 2)

    def test_one_without_anything_to_show_does_not_hold_up_the_others(self):
        self.make(cars=60, photos=600, model=PhotosOfCarsOnly.Judge())
        self.model.ask = lambda question, picture: 0.0  # no real car in any of them
        for _ in range(60):
            self.picker.step()
        self.assertGreater(self.session.count("/thumbnails/"), 8)

    def test_one_without_a_key_is_never_asked(self):
        self.make()
        self.work()
        self.assertEqual((self.alphacoders.asked, set(self.sites())), ([], {"Wallhaven", "wsupercars"}))
        self.assertFalse(self.picker.state()["websites"][2]["ready"])
        self.picker.change_settings({"alphacoders_key": "right-key"})
        state = self.picker.state()
        self.assertTrue(state["websites"][2]["ready"] and state["settings"]["has_alphacoders_key"])
        self.assertNotIn("right-key", json.dumps(state))

    def test_each_list_has_its_own_choice(self):
        self.make()
        self.work()
        first, second = self.review(2)
        self.picker.decide({first["id"]: "approved", second["id"]: "approved"})
        self.work()
        self.assertEqual(len(self.files()), 2)
        self.picker.change_settings({"without": {"approved": ["wallhaven"]}})
        self.picker.change_settings({"without": {"review": ["wsupercars"]}})
        self.assertEqual((set(self.sites("approved")), set(self.sites())), ({"wsupercars"}, {"Wallhaven"}))
        counts = self.picker.state()["counts"]
        self.assertEqual((counts["approved"], counts["review"]), (1, len(self.review(99))))
        self.picker.change_settings({"without": {"approved": []}})
        self.assertEqual(len(self.sites("approved")), 2)
        found = self.picker.state()["found"]
        self.assertLess(found["review"]["checked"], found["hidden"]["checked"], "each list counts its own websites")

    def test_a_website_that_is_not_chosen_is_left_alone(self):
        self.make()
        self.picker.change_settings({"without": {"review": ["wsupercars"]}})
        asked = len(self.session.asked)
        self.work()
        self.assertEqual((len(self.session.asked), len(self.review())), (asked, BATCH))
        self.picker.change_settings({"without": {"review": ["wsupercars", "wallhaven"]}})
        self.work()
        self.assertEqual((self.review(), self.picker.state()["filtering"]), ([], "finished"))

    def test_trouble_with_one_does_not_stop_the_others(self):
        self.make()
        self.wallhaven.status = 503
        self.work()
        state = self.picker.state()
        self.assertEqual((set(self.sites()), len(self.review())), ({"wsupercars"}, BATCH))
        self.assertIn("Wallhaven asked for a break", state["trouble"])
        self.assertEqual(len([url for url, _ in self.wallhaven.asked if "robots" not in url]), 1)
        self.assertGreater(self.picker.sites["wallhaven"].rest_left(), 50)

    def test_waits_when_every_website_needs_a_break(self):
        self.make(cars=3, photos=3)
        self.wallhaven.status = 503
        self.session.broken["/wp/v2/wallpapers"] = 503
        self.work()
        self.assertEqual(self.picker.state()["filtering"], "waiting")

    def test_the_same_photo_on_two_websites_is_shown_once(self):
        self.make(cars=1, photos=1)
        answer = self.wallhaven.get

        def same(url, **options):  # Wallhaven has the photo of the first car
            reply = answer(url, **options)
            if url.endswith(".jpg"):
                reply._content = self.session.get("https://www.wsupercars.com/thumbnails/Brand/1-0.jpg").content
            return reply
        self.wallhaven.get = same
        self.work()
        self.assertEqual((self.sites(), self.sites("rejected")), (["wsupercars"], ["Wallhaven"]))

    def test_new_photos_turn_up_without_a_gap(self):
        self.make(cars=0, photos=5)
        self.work()
        self.wallhaven.photos = [(f"n{n}", f"2026-01-01T00:{59 - n:02}:00") for n in range(50)] + self.wallhaven.photos
        with self.picker.library.db:
            self.picker.library.db.execute("UPDATE progress SET checked = 0")
        self.work()
        self.assertEqual(self.review()[0]["title"], "Photo n0")
        self.assertEqual([params["page"] for params in self.wallhaven.lists()], [1, 1, 2, 3])
        self.assertEqual(self.picker.library._one("SELECT COUNT(*) FROM cars WHERE site = 'wallhaven'")[0], 55)

    def test_a_larger_screen_asks_for_larger_wallpapers(self):
        self.make(cars=0, photos=3)
        self.work()
        before = [card["id"] for card in self.review()]
        self.picker.change_settings({"screen": [3840, 2160]})
        self.work()
        self.assertEqual(self.wallhaven.lists()[-1]["atleast"], "3840x2160")
        self.assertEqual([card["id"] for card in self.review()], before)

    def test_the_largest_screen_counts_until_the_user_chooses_a_resolution(self):
        self.make(cars=0, photos=3)
        found = [(1920, 1080), (2560, 1440), (2160, 3840)]
        self.picker.screens = lambda: found
        self.picker.change_settings({"screen": None})
        self.picker.look_at_screens([1920, 1080])
        self.work()
        self.assertEqual((self.picker.screen, self.wallhaven.lists()[-1]["atleast"]), ((2560, 1440), "2560x1440"), "not the upright one")
        lists = len(self.wallhaven.lists())
        self.picker.look_at_screens([1920, 1080])
        self.work()
        self.assertEqual(len(self.wallhaven.lists()), lists, "nothing is read again while the screens stay the same")
        found.append((3840, 2160))
        self.picker.look_at_screens([1920, 1080])
        self.work()
        self.assertEqual(self.wallhaven.lists()[-1]["atleast"], "3840x2160")
        self.picker.change_settings({"screen": [1600, 900]})
        self.picker.look_at_screens([1920, 1080])
        state = self.picker.state()
        self.assertEqual((state["settings"]["screen"], state["screen"]),
                         ((1600, 900), {"chosen": True, "largest": [3840, 2160], "page": [1920, 1080]}))
        self.picker.change_settings({"screen": None})
        self.assertEqual(self.picker.screen, (3840, 2160))

    def test_the_screen_of_the_page_counts_where_the_app_cannot_find_any(self):
        self.make(cars=0, photos=3)
        self.picker.change_settings({"screen": None})
        self.picker.look_at_screens([3440, 1440])
        self.assertEqual(self.picker.screen, (3440, 1440))
        for wrong in ([], [0, 1], "big", [1920.5, 1080]):
            self.assertRaises(ValueError, self.picker.look_at_screens, wrong)

    def test_a_slow_website_does_not_hold_up_the_others(self):
        self.make()
        answer = self.wallhaven.get
        self.wallhaven.get = lambda *arguments, **options: (time.sleep(1), answer(*arguments, **options))[1]
        self.picker.start()
        until = time.monotonic() + 10
        while len(self.review()) < BATCH and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual(set(self.sites()), {"wsupercars"})
        self.assertLess(time.monotonic(), until - 8)
        while "Wallhaven" not in self.sites() and time.monotonic() < until:
            time.sleep(0.02)
        self.assertIn("Wallhaven", self.sites())

    def test_robots_txt_is_kept_for_a_day_also_after_a_restart(self):
        self.make(cars=2, photos=2)
        self.work()
        count, with_card = self.session.count("robots.txt"), self.review()
        self.assertTrue(count and with_card)
        self.picker.stop()
        self.picker = Picker(self.temp / "more", [WSupercars(self.session, 0)], self.model, self.folder)
        self.addCleanup(self.picker.stop)
        self.picker.full_picture(with_card[-1]["id"])
        self.assertEqual(self.session.count("robots.txt"), count)
        self.assertGreater(self.session.count("/wallpapers-regular/"), 0)
        self.picker.sites["wsupercars"].rules.clear()
        self.picker.library.keep_robots("www.wsupercars.com", time.time() - 90_000, "User-agent: *\nDisallow: /\n")
        self.picker.sites["wsupercars"].thumbnail("https://www.wsupercars.com/thumbnails/Brand/1-0.jpg")
        self.assertEqual(self.session.count("robots.txt"), count + 1, "the old copy is not used any more")

    def test_a_brand_is_searched_everywhere(self):
        self.make()
        self.work()
        self.picker.change_settings({"brands": [FERRARI]})
        self.work()
        self.assertIn('+"Ferrari"', self.wallhaven.lists()[-1]["q"])


class PhotosOfCarsOnly(SeveralWebsites):
    """The questions about websites that also have other pictures."""

    class Judge(FakeModel):
        """Finds art in the first picture that it is asked about, and no car in the second."""
        def __init__(self, installed=True):
            super().__init__(installed)
            self.seen, self.questions = [], []

        def ask(self, question, picture):
            if picture not in self.seen:
                self.seen.append(picture)
            number = self.seen.index(picture)
            self.questions.append((question, number))
            return {ART: number == 0, CAR: number != 1, RENDER: number == 2}[question] * 1.0

    def test_sets_art_and_other_things_aside_but_only_from_those_websites(self):
        self.make(cars=3, photos=4, model=self.Judge())
        self.assertTrue(self.picker.state()["settings"]["only_photos"], "on by itself if there is a model")
        self.picker._use_model()  # as when the app starts
        self.work()
        self.assertEqual([(card["site"], card["reason"]) for card in self.picker.cards("hidden", 9)],
                         [("Wallhaven", "Looks like art"), ("Wallhaven", "No real car")])
        self.assertEqual({question for question, _ in self.model.questions}, {ART, CAR})
        self.assertEqual((len(self.model.seen), len(self.review())), (4, 2 + 3))
        counts = self.picker.state()["counts"]
        self.assertEqual((counts["art"], counts["no_car"], counts["renders"], counts["hidden"]), (1, 1, 0, 2))

    def test_what_is_set_aside_already_is_not_asked_about_again(self):
        self.make(cars=0, photos=4, model=self.Judge())
        self.picker.change_settings({"hide_renders": True})
        self.work()
        self.assertEqual([number for question, number in self.model.questions if question == RENDER], [2, 3])
        self.assertEqual(len(self.review()), 1)

    def test_the_model_does_not_start_for_websites_that_do_not_need_it(self):
        self.make(cars=1, photos=1, model=self.Judge())
        self.picker.change_settings({"without": {"review": ["wallhaven"]}})
        self.assertEqual(self.model.state, "off")
        self.picker.change_settings({"without": {"review": []}})
        self.assertEqual(self.model.state, "on")

    def test_works_without_a_model(self):
        self.make(cars=1, photos=4)
        self.assertFalse(self.picker.state()["settings"]["only_photos"])
        self.work()
        self.assertEqual(len(self.review()), 5)
        self.picker.change_settings({"only_photos": True})
        state = self.picker.state()
        self.assertEqual((state["settings"]["only_photos"], state["model"]["state"], len(self.review())), (False, "missing", 5))


for name in [name for name in dir(SeveralWebsites) if name.startswith("test_")]:
    setattr(PhotosOfCarsOnly, name, None)  # those tests run once
del PickerTest
