import time
import unittest

from tests.fake_site import FERRARI, FakeSession, car
from wallpaper_picker.site import NotFound, SiteError
from wallpaper_picker.sizes import best_first
from wallpaper_picker.wsupercars import WSupercars

THUMB = "https://www.wsupercars.com/thumbnails/Brand/1-0.jpg"


def site(*cars, **options):
    session = FakeSession(cars, **options)
    return WSupercars(session, pause=0), session


class ReadingTheSite(unittest.TestCase):
    def test_reads_only_the_desktop_wallpapers_of_a_car_page(self):
        found, = site(car(1, "2026-01-01T00:00:00", wallpapers=2))[0].older(None, None, []).cars
        self.assertEqual(found.title, "Car 1 – GT")
        self.assertEqual([thumb.rsplit("/", 1)[1] for _, thumb, _ in found.wallpapers], ["1-0.jpg", "1-1.jpg"])
        self.assertEqual([photo for photo, _, _ in found.wallpapers], ["wsupercars:Brand/1-0", "wsupercars:Brand/1-1"])
        self.assertEqual(found.wallpapers[1][2]["3840x2160"],
                         "https://www.wsupercars.com/wallpapers-regular/Brand/1-1-2160.jpg")
        self.assertEqual(set(found.wallpapers[0][2]), {"1920x1080", "2560x1600", "3840x2160"})

    def test_ignores_pictures_on_other_websites(self):
        client, session = site(car(1, "2026-01-01T00:00:00", wallpapers=1))
        post = session._post(session.cars[0])
        post["content"]["rendered"] = post["content"]["rendered"].replace("https://www.wsupercars.com", "https://example.com")
        session._post = lambda c: post
        self.assertEqual(client.older(None, None, []).cars[0].wallpapers, [])

    def test_brands_are_readable_and_leave_out_site_plumbing(self):
        self.assertEqual(site()[0].brands(), [(FERRARI, "Ferrari"), (12, "Porsche & friends")])


class GoodManners(unittest.TestCase):
    def test_pauses_between_requests(self):
        client, session = site(car(1, "2026-01-01T00:00:00"))
        client.pause = 0.1
        times = []
        answer = session.get
        session.get = lambda *a, **k: (times.append(time.perf_counter()), answer(*a, **k))[1]
        for _ in range(4):
            client.picture(THUMB)
            client.recent.clear()
        self.assertGreater(min(b - a for a, b in zip(times, times[1:])), 0.08)  # Windows' clock is coarse

    def test_the_time_a_slow_website_takes_for_a_preview_is_part_of_the_pause(self):
        for takes, least, most in (0, 0.18, 0.27), (0.25, 0.28, 0.4):
            client, session = site(car(1, "2026-01-01T00:00:00"))
            client.thumbnail(THUMB)  # and robots.txt
            client.preview_pause, client.preview_every = 0.05, 0.2
            times = []
            answer = session.get
            session.get = lambda *a, **k: (times.append(time.perf_counter()), time.sleep(takes), answer(*a, **k))[2]
            for _ in range(4):
                client.thumbnail(THUMB)
            gaps = [b - a for a, b in zip(times[1:], times[2:])]
            self.assertGreater(min(gaps), least)
            self.assertLess(min(gaps), most)

    def test_takes_the_break_the_site_asks_for(self):
        client, session = site(car(1, "2026-01-01T00:00:00"))
        client.thumbnail(THUMB)
        session.broken["thumbnails"] = 429
        session.answer_headers["Retry-After"] = "90"
        with self.assertRaises(SiteError):
            client.thumbnail(THUMB)
        self.assertAlmostEqual(client.rest_left(), 90, delta=1)
        asked = len(session.asked)
        with self.assertRaisesRegex(SiteError, "asked for a break"):
            client.older(None, None, [])
        self.assertEqual(len(session.asked), asked, "nothing may be requested during the break")

    def test_leaves_the_site_alone_after_a_refusal(self):
        client, session = site()
        session.broken["wallpapers"] = 403
        with self.assertRaises(SiteError):
            client.older(None, None, [])
        self.assertGreater(client.rest_left(), 3500)

    def test_says_who_it_is_and_follows_rules_for_its_name(self):
        client, session = site(car(1, "2026-01-01T00:00:00"), robots="User-agent: concours\nDisallow: /\n\nUser-agent: *\nAllow: /\n")
        self.assertRegex(session.headers["User-Agent"], r"^concours/[\d.]+ \(\+https://github\.com/\w+/Concours\)$")
        with self.assertRaisesRegex(SiteError, "robots.txt"):
            client.thumbnail(THUMB)

    def test_obeys_robots_txt(self):
        client, session = site(car(1, "2026-01-01T00:00:00"), robots="User-agent: *\nDisallow: /\n")
        with self.assertRaisesRegex(SiteError, "robots.txt"):
            client.older(None, None, [])
        self.assertEqual([url.rsplit("/", 1)[1] for url in session.asked], ["robots.txt"])

    def test_a_missing_file_does_not_stop_everything(self):
        client, session = site(car(1, "2026-01-01T00:00:00"))
        session.broken["1-0"] = 404
        with self.assertRaises(NotFound):
            client.thumbnail(THUMB)
        self.assertEqual(client.rest_left(), 0)


class ChoosingASize(unittest.TestCase):
    def test_prefers_4k_then_a_sharp_picture_over_a_small_one_of_the_right_shape(self):
        sizes = ["1920x1080", "1920x1440", "2560x1600", "2800x2100", "3000x2000", "3840x2160"]
        self.assertEqual(best_first(sizes, (2560, 1440))[0], "3840x2160")
        self.assertEqual(best_first(sizes[:-1], (2560, 1440))[:2], ["2560x1600", "3000x2000"])
        self.assertEqual(best_first(["1920x1080", "1920x1440"], (2560, 1440))[0], "1920x1080")
        self.assertEqual(best_first(sizes[:-1], (3840, 2160))[0], "3000x2000")
