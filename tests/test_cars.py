import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from tests.fake_site import car
from tests.test_picker import PickerTest
from wallpaper_picker.cars import Cars
from wallpaper_picker.picker import Picker
from wallpaper_picker.sizes import cut_around, part_for
from wallpaper_picker.wsupercars import WSupercars

DRAWN = Path(__file__).with_name("drawn_car.png")  # the car is low in this picture, and near the middle from left to right


class FakeCars:
    """Says that the car is at the same place in every picture."""

    def __init__(self, box=(0.2, 0.6, 0.8, 0.9)):
        self.box, self.broken, self.asked = box, False, 0

    def find(self, picture):
        self.asked += 1
        return self.box


class FindingTheCar(unittest.TestCase):
    def test_finds_a_car_in_any_shape_of_picture_and_nothing_where_there_is_none(self):
        cars = Cars()
        with Image.open(DRAWN) as picture:
            for box in ((0, 0, 900, 600), (0, 200, 900, 600), (200, 100, 900, 600)):
                found = cars.find(picture.crop(box))
                middle = (found[0] + found[2]) / 2 * (box[2] - box[0]) + box[0], (found[1] + found[3]) / 2 * (box[3] - box[1]) + box[1]
                self.assertAlmostEqual(middle[0], 450, delta=20)
                self.assertAlmostEqual(middle[1], 480, delta=30)
        self.assertIsNone(cars.find(Image.new("L", (900, 600), 90)))
        self.assertFalse(cars.broken)

    def test_the_app_goes_on_without_it_if_it_does_not_work(self):
        cars = Cars(Path("nothing here.onnx"))
        with mock.patch("traceback.print_exc") as told:
            self.assertIsNone(cars.find(Image.new("RGB", (90, 60))))
            self.assertIsNone(cars.find(Image.new("RGB", (90, 60))))
        self.assertTrue(cars.broken)
        told.assert_called_once()

    def test_the_way_in_which_the_packages_are_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            answer = Path(temp) / "answer.txt"
            subprocess.run([sys.executable, "-m", "wallpaper_picker", "--find-car", DRAWN, answer], check=True)
            answer = json.loads(answer.read_text())
        self.assertTrue(answer["works"])
        self.assertGreater(answer["car"][1], 0.5)

    def test_the_part_around_the_car(self):
        screen = 2560, 1440
        self.assertAlmostEqual(cut_around((0.5, 0.5), (1920, 1280), screen), 0.5)
        self.assertEqual(cut_around((0.5, 0.9), (1920, 1280), screen), 1, "no further than the edge")
        self.assertEqual(cut_around((0.5, 0.1), (1920, 1280), screen), 0)
        left, top, right, bottom = part_for((3000, 2400), screen, cut_around((0.5, 0.55), (3000, 2400), screen))
        self.assertAlmostEqual((top + bottom) / 2, 0.55 * 2400, delta=1)
        left, top, right, bottom = part_for((3440, 1440), screen, cut_around((0.45, 0.9), (3440, 1440), screen))
        self.assertAlmostEqual((left + right) / 2, 0.45 * 3440, delta=1)
        for fits in ((3840, 2160), (1366, 768), (1920, 1084)):
            self.assertIsNone(cut_around((0.5, 0.9), fits, screen))


class CenteringBase(PickerTest):
    def make(self, *cars, finder=None):
        super().make(*cars or [car(1, "2026-01-01T00:00:00", wallpapers=3, sizes=("2400x1600",))])
        self.picker.cars = finder or FakeCars()
        self.session.real_sizes = True
        self.work()

    def approve(self, wallpaper):
        self.picker.decide({wallpaper: "approved"})
        self.work()
        saved, = [card for card in self.picker.cards("approved", 9) if card["id"] == wallpaper]
        file = Path(self.picker.library.wallpaper(wallpaper)["file"])
        with Image.open(file) as picture:
            return saved, file.name, picture.size


class CenteringTheCar(CenteringBase):
    def test_saves_the_part_that_the_page_showed(self):
        self.make()
        card = self.review()[0]
        size, data = self.picker.full_picture(card["id"])
        self.assertEqual(size, "2400x1600")
        self.assertAlmostEqual(self.picker.center(card["id"], data), 1.0, msg="as low as it goes")
        self.assertAlmostEqual(card["centered"], 1.0)
        saved, name, size = self.approve(card["id"])
        self.assertEqual((size, saved["size"], saved["cut"]), ((2400, 1350), "2400x1600", card["centered"]))
        self.assertIn("-cut", name)
        self.assertIsNone(self.picker.center(card["id"], data), "it is saved already")

    def test_what_the_user_chose_comes_first(self):
        self.make()
        card = self.review()[0]
        self.picker.set_cut(card["id"], 0.0)
        with mock.patch.object(self.picker, "_center", side_effect=AssertionError):
            self.assertEqual(self.approve(card["id"])[2], (2400, 1350))

    def test_leaves_the_file_as_it_is_without_a_car_or_if_it_fits_or_if_the_user_does_not_want_it(self):
        self.make(finder=FakeCars(box=None))
        card = self.review()[0]
        self.assertIsNone(card["centered"])
        saved, name, size = self.approve(card["id"])
        self.assertEqual((size, "-cut" in name), ((2400, 1600), False))

        self.picker.cars = FakeCars()
        self.picker.change_settings({"center": False})
        self.work()
        saved, name, size = self.approve(self.review()[0]["id"])
        self.assertEqual((size, "-cut" in name, self.picker.cars.asked), ((2400, 1600), False, 0))
        self.picker.library.db.execute("UPDATE wallpapers SET middle = NULL")
        self.picker.change_settings({"center": True})
        self.work()
        self.assertEqual({card["centered"] for card in self.picker.cards("approved", 9)}, {None}, "these files are whole")
        self.assertRaises(ValueError, self.picker.change_settings, {"center": "yes"})

        self.make(car(1, "2026-01-01T00:00:00", wallpapers=1, sizes=("1920x1080",)))
        card = self.review()[0]
        self.assertIsNone(card["centered"])
        self.assertNotIn("-cut", self.approve(card["id"])[1])

    def test_finds_the_cars_in_thumbnails_from_before_and_keeps_the_answers(self):
        self.make()
        self.picker.library.db.execute("UPDATE wallpapers SET middle = NULL")
        self.assertIsNone(self.review()[0]["centered"])
        asked = len(self.session.asked)
        self.work()
        self.assertEqual(self.review()[0]["centered"], 1.0)
        self.assertEqual(len(self.session.asked), asked)
        before = self.picker.cars.asked
        self.work()
        self.assertEqual(self.picker.cars.asked, before)

    def test_does_not_wait_for_the_model_or_look_at_what_was_rejected(self):
        self.make()
        one, two, three = [row["id"] for row in self.picker.library._all("SELECT id FROM wallpapers ORDER BY id")]
        self.approve(one)
        self.picker.decide({two: "rejected"})
        self.picker.library.db.execute("UPDATE wallpapers SET middle = NULL, cut = NULL")
        self.assertEqual(self.picker.library.without_middle(9), [one, three], "what the user still has to frame goes first")
        self.assertEqual([(card["centered"], card["looking"]) for card in self.picker.cards("framing", 9)], [(None, True)])
        with mock.patch.object(self.picker, "_score_one", side_effect=AssertionError("the model came first")):
            self.assertTrue(self.picker.check())
        self.assertEqual([(card["centered"], card["looking"]) for card in self.picker.cards("framing", 9)], [(1.0, False)])
        self.assertEqual(self.picker.state()["counts"]["framing"], 1, "the user still has to check it")

    def test_goes_on_if_the_detector_does_not_work(self):
        with mock.patch("traceback.print_exc"):
            self.make(finder=Cars(Path("nothing here.onnx")))
            card = self.review()[0]
            self.assertIsNone(card["centered"])
            self.assertEqual(self.approve(card["id"])[2], (2400, 1600))
        self.assertIsNone(self.picker.library.wallpaper(card["id"])["middle"], "a later version may find it")


class Framing(CenteringBase):
    def framing(self):
        return self.picker.cards("framing", 9)

    def file(self, wallpaper):
        return Path(self.picker.library.wallpaper(wallpaper)["file"])

    def test_lists_what_the_user_has_not_seen_and_nothing_else(self):
        self.make(car(1, "2026-01-01T00:00:00", wallpapers=5, sizes=("2400x1600",)), car(2, "2025-01-01T00:00:00", wallpapers=1, sizes=("1920x1080",)))
        fits = next(card for card in self.review() if card["size"] == "1920x1080")
        self.approve(fits["id"])
        one = self.review()[0]
        self.approve(one["id"])
        two, three, four, _ = [card["id"] for card in self.review()]
        self.picker.set_cut(two, None)  # the page says that the user has seen it
        self.picker.set_cut(three, 0.5)
        self.approve(two), self.approve(three)
        self.picker.decide({four: "rejected"})
        self.assertEqual([(card["id"], card["cut"], card["centered"]) for card in self.framing()], [(one["id"], None, 1.0)])
        self.assertEqual(self.picker.state()["counts"]["framing"], 1)
        self.assertEqual([file.name for file in self.picker.originals.iterdir()], [str(one["id"])])
        self.picker.change_settings({"without": {"framing": ["wsupercars"]}})
        self.assertEqual((self.framing(), self.picker.state()["counts"]["framing"]), ([], 0))
        self.picker.change_settings({"without": {"framing": []}, "screen": [1500, 1000]})
        self.assertNotIn(one["id"], [card["id"] for card in self.framing()], "it fits this screen")

    def test_another_part_replaces_the_file_without_the_website(self):
        self.make()
        number = self.review()[0]["id"]
        self.approve(number)
        asked, before = len(self.session.asked), self.file(number).read_bytes()
        size, whole = self.picker.whole_picture(number)
        with Image.open(io.BytesIO(whole)) as picture:
            self.assertEqual((size, picture.size), ("2400x1600", (2400, 1600)))
        self.assertEqual(self.picker.center(number, whole, framing=True), 1.0)
        for cut, high in ((0.25, 1350), (0.0, 1350), (None, 1600), (0.75, 1350)):  # the user can go back to it
            self.assertEqual(self.picker.frame({number: cut}), {"failed": [], "messages": []})
            with Image.open(self.file(number)) as picture:
                self.assertEqual(picture.size, (2400, high))
            self.assertEqual((len(self.files()), self.framing(), self.picker.library.wallpaper(number)["cut"]), (1, [], cut))
        self.assertNotEqual(self.file(number).read_bytes(), before)
        self.assertEqual(len(self.session.asked), asked)
        self.picker.unframe([number])
        self.assertEqual([(card["id"], card["centered"]) for card in self.framing()], [(number, 0.75)])
        self.picker.decide({number: "new"})
        self.assertEqual((self.files(), list(self.picker.originals.iterdir())), ([], []))
        self.assertIsNone(self.review()[0]["cut"], "the app chose that, not the user")

    def test_the_same_part_leaves_the_file_alone_unless_the_screen_is_another_one(self):
        self.make()
        number = self.review()[0]["id"]
        self.approve(number)
        with mock.patch.object(Path, "write_bytes", side_effect=AssertionError):
            self.picker.frame({number: self.framing()[0]["centered"]})
        self.assertEqual(self.framing(), [])
        self.picker.unframe([number])
        self.picker.change_settings({"screen": [3440, 1440]})
        self.picker.frame({number: self.framing()[0]["centered"]})
        with Image.open(self.file(number)) as picture:
            self.assertAlmostEqual(picture.width / picture.height, 3440 / 1440, 2)

    def test_wallpapers_from_before_are_whole_and_can_be_framed(self):
        self.make()
        self.picker.change_settings({"center": False})
        number = self.review()[0]["id"]
        self.approve(number)
        self.assertIsNone(self.framing()[0]["centered"])
        self.picker.change_settings({"center": True})
        self.work()
        self.assertEqual(self.framing()[0]["centered"], 1.0)
        before = self.file(number)
        self.picker.frame({number: 1.0})
        self.assertFalse(before.exists())
        self.assertEqual(self.files(), [before.stem + "-cut" + before.suffix])
        self.assertEqual(self.picker.cards("approved", 9)[0]["size"], "2400x1600")

    def test_gets_the_whole_picture_again_if_it_is_not_here_any_more(self):
        self.make()
        number = self.review()[0]["id"]
        self.approve(number)
        (self.picker.originals / str(number)).unlink()
        self.picker.frame({number: 0.2})
        with Image.open(self.file(number)) as picture:
            self.assertEqual(picture.size, (2400, 1350))

    def test_files_that_are_gone_or_were_the_users_are_not_listed(self):
        self.make()
        self.picker.decide({self.review()[0]["id"]: "approved"})
        self.work()
        first = self.framing()[0]["id"]
        self.file(first).unlink()
        self.assertEqual((self.framing(), self.picker.state()["counts"]["framing"]), ([], 0))
        result = self.picker.frame({999: 0.5})
        self.assertEqual(result["failed"], [999])
        self.assertRaises(ValueError, self.picker.frame, {first: 2})

    def test_whole_pictures_are_deleted_at_the_next_start_once_they_were_checked(self):
        self.make()
        for _ in range(2):
            self.approve(self.review()[0]["id"])
        one, two = [card["id"] for card in self.framing()]
        self.picker.frame({one: 0.5})
        self.assertEqual(len(list(self.picker.originals.iterdir())), 2)
        self.picker.stop()
        again = Picker(self.temp / "data", [WSupercars(self.session, pause=0)], self.model, self.folder)
        self.addCleanup(again.stop)
        self.assertEqual([file.name for file in again.originals.iterdir()], [str(two)])


if __name__ == "__main__":
    unittest.main()
