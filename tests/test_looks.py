import ctypes
import io
import sqlite3
import sys
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageEnhance

from tests.fake_site import car, photo
from tests.test_picker import PickerTest
from wallpaper_picker import looks
from wallpaper_picker.library import ALL_BRANDS, Library
from wallpaper_picker.picker import Picker


def image(data):
    return Image.open(io.BytesIO(data)).convert("RGB")


def same(one, other):
    look, look_other = looks.fingerprint(one), looks.fingerprint(other)
    return looks.could_match(look, look_other) and looks.is_same(one, look, other, look_other)


class RecognisingAPhoto(unittest.TestCase):
    def test_other_sizes_crops_and_brightness_are_still_the_same_photo(self):
        one = image(photo(1, 0))
        width, height = one.size
        self.assertTrue(same(one, image(photo(1, 0, size=(300, 188), quality=50))))
        self.assertTrue(same(one, one.crop((0, 12, width, height - 12))), "16:9")
        self.assertTrue(same(one, one.crop((32, 0, width - 32, height))), "4:3")
        self.assertTrue(same(one.crop((32, 0, width - 32, height)), one), "the other way around")
        self.assertTrue(same(one, ImageEnhance.Brightness(one).enhance(1.1)))
        self.assertFalse(same(one, image(photo(1, 1))))

    def test_a_crop_that_is_not_around_the_middle_is_still_the_same_photo(self):
        one = image(photo(1, 0))
        width, height = one.size
        for box in ((width // 10, 0, width, height), (0, 0, width * 9 // 10, height), (0, height // 16, width, height), (0, 0, width, height * 15 // 16)):
            self.assertTrue(same(one, one.crop(box)), box)
            self.assertTrue(same(one.crop(box), one), box)

    def test_another_small_car_on_the_same_track_is_another_photo(self):
        def track(x, color, shift=0):
            picture = image(photo(1, 0))
            ImageDraw.Draw(picture).rectangle([x, 150, x + 45, 165], fill=color)
            return picture.crop((shift, 0, picture.width, picture.height))
        self.assertTrue(same(track(100, "red"), track(100, "red", 15)))
        self.assertFalse(same(track(100, "red"), track(250, "white")))
        self.assertFalse(same(track(100, "red"), track(250, "white", 15)))

    def test_a_small_change_in_the_same_scene_is_another_photo(self):
        for light in (60, 25):  # also in the dark, where everything differs less
            closed = Image.new("RGB", (390, 244), (4, 4, 5))
            ImageDraw.Draw(closed).rectangle([110, 120, 280, 170], fill=(light * 3, light * 3, light * 3))
            opened = closed.copy()
            ImageDraw.Draw(opened).rectangle([140, 80, 190, 120], fill=(light * 2, light * 2, light * 2))
            self.assertFalse(same(closed, opened))


    def test_the_quick_search_finds_the_same_as_comparing_with_each(self):
        some = {n: looks.fingerprint(image(photo(n, 0))) for n in range(60)} | {60: []}
        for n in (3, 40):
            some[100 + n] = looks.fingerprint(image(photo(n, 0, size=(300, 188), quality=50)))
        album = looks.Album(some)
        for look in some.values():
            self.assertEqual(list(album.like(look)), [n for n, other in some.items() if look and other and looks.could_match(look, other)])
        self.assertEqual(list(album.like(some[3])), [3, 103])
        album.remove(3)
        self.assertEqual(list(album.like(some[3])), [103])


class NeverTwice(PickerTest):
    def make_copy(self):
        self.make(car(2, "2026-01-02T00:00:00"), car(1, "2026-01-01T00:00:00", copies={0: (2, 0)}))
        self.work()

    def rejected(self):
        return self.picker.cards("rejected", 9)

    def test_a_clear_copy_is_rejected_and_not_shown_for_review(self):
        self.make_copy()
        self.assertEqual((len(self.review()), self.picker.cards("hidden", 9)), (2, []))
        copy, = self.rejected()
        self.assertEqual((copy["decision"], copy["automatic"], copy["reason"]), ("rejected", True, "Same photo as another one"))
        counts = self.picker.state()["counts"]
        self.assertEqual([counts[name] for name in ("duplicates", "copies", "hidden", "rejected", "renders", "white")], [1, 0, 0, 1, 0, 0])
        self.picker.decide({self.review()[0]["id"]: "rejected"})
        self.assertEqual({card["reason"] for card in self.rejected() if card["automatic"]}, {"Same photo as one you rejected"})
        self.assertEqual(self.picker.state()["counts"]["rejected"], 2)

    def test_what_the_app_rejected_is_not_a_decision_of_the_user(self):
        self.make_copy()
        self.assertEqual(self.picker.library.statistics(1), {"websites": [], "brands": [], "too_few": 0})
        self.assertFalse(any(card["opened"] for card in self.review()), "only the user's own decision brings the other photos of a car")

    def test_a_copy_that_is_not_beyond_doubt_is_only_set_aside(self):
        with patch("wallpaper_picker.looks.CLEAR", -1):
            self.make_copy()
        self.assertEqual((len(self.review()), self.rejected()), (2, []))
        hidden, = self.picker.cards("hidden", 9)
        self.assertEqual((hidden["reason"], hidden["automatic"]), ("Same photo as another one", False))
        counts = self.picker.state()["counts"]
        self.assertEqual([counts[name] for name in ("duplicates", "copies", "hidden", "rejected")], [0, 1, 1, 0])

    def test_the_clearest_match_counts(self):
        album = looks.Album({1: [0], 2: [0], 3: [0]})
        for found, answer in (((0.9, 0.7, 2), (2, False)), ((0.9, 0.1, 0), (2, True)), ((3, 2, 1.1), (None, False))):
            with patch("wallpaper_picker.looks.difference", side_effect=found):
                self.assertEqual(Picker._most_alike("one", [0], album, lambda number: "other"), answer)

    def test_approving_the_copy_settles_the_first_one(self):
        self.make_copy()
        first, copy = self.review()[0]["id"], self.rejected()[0]["id"]
        self.picker.decide({copy: "approved"})
        self.assertNotIn(first, [card["id"] for card in self.review()])
        self.assertEqual([(card["id"], card["reason"]) for card in self.rejected()], [(first, "Same photo as one you approved")])
        self.picker.decide({copy: "new"})  # undone: one of the two is there to decide about again
        self.assertEqual({first, copy} & {card["id"] for card in self.review()}, {copy})
        self.assertEqual([card["id"] for card in self.rejected()], [first])

    def test_undoing_the_approval_of_a_copy_of_a_rejected_one_rejects_it_again(self):
        self.make_copy()
        first, copy = self.review()[0]["id"], self.rejected()[0]["id"]
        self.picker.decide({first: "rejected"})
        self.picker.decide({copy: "approved"})
        self.assertEqual([card["id"] for card in self.rejected()], [first])
        self.picker.decide({copy: "new"})
        self.assertEqual({card["id"]: card["automatic"] for card in self.rejected()}, {first: False, copy: True})

    def test_remembers_after_a_restart(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        self.picker.decide({card["id"]: "rejected" for card in self.review()})
        self.assertEqual(self.picker.looks.looks, {number: looks.from_text(look) for number, look in self.picker.library.looks().items()})


# What a library was like in earlier versions, by its number
VERSION_5 = "DROP INDEX wallpapers_duplicate; ALTER TABLE wallpapers DROP COLUMN duplicate; PRAGMA user_version = 5;"
VERSION_4 = VERSION_5 + "DROP INDEX wallpapers_without_middle; ALTER TABLE wallpapers DROP COLUMN middle; ALTER TABLE wallpapers DROP COLUMN framed; PRAGMA user_version = 4;"
VERSION_3 = VERSION_4 + "ALTER TABLE wallpapers DROP COLUMN cut; PRAGMA user_version = 3;"
VERSION_2 = VERSION_3 + """
    ALTER TABLE wallpapers DROP COLUMN have; DROP TABLE existing; DROP TABLE robots; DROP INDEX wallpapers_without_look; PRAGMA user_version = 2;"""
VERSION_1 = VERSION_2 + """
    DROP INDEX cars_by_number; ALTER TABLE cars DROP COLUMN site; ALTER TABLE cars DROP COLUMN number;
    ALTER TABLE wallpapers DROP COLUMN is_car; ALTER TABLE wallpapers DROP COLUMN art;
    CREATE TABLE old(brand INTEGER PRIMARY KEY, newest TEXT NOT NULL, oldest TEXT NOT NULL, finished INTEGER NOT NULL, checked REAL NOT NULL);
    INSERT INTO old SELECT brand, newest, oldest, finished, checked FROM progress;
    DROP TABLE progress; ALTER TABLE old RENAME TO progress; PRAGMA user_version = 1;"""
VERSION_0 = VERSION_1 + """
    DROP INDEX wallpapers_by_photo; ALTER TABLE wallpapers DROP COLUMN photo;
    ALTER TABLE wallpapers DROP COLUMN look; ALTER TABLE wallpapers DROP COLUMN same_as; PRAGMA user_version = 0;"""


class AnEarlierLibrary(PickerTest):
    def upgrade(self, earlier):
        self.make(car(2, "2026-01-02T00:00:00"), car(1, "2026-01-01T00:00:00", copies={0: (2, 0)}))
        self.work()
        decided = self.review()[1]["id"]
        self.picker.decide({decided: "rejected"})
        self.work()
        self.reopen(earlier)
        return decided

    def reopen(self, earlier):
        """Go on with a library as this earlier version left it."""
        path = self.temp / "old.db"
        db = sqlite3.connect(path)
        self.picker.library.db.backup(db)
        db.executescript(earlier)
        db.close()
        self.picker.library.close()
        self.picker.library = Library(path)
        self.picker.looks = looks.Album({number: looks.from_text(look) for number, look in self.picker.library.looks().items()})
        self.assertTrue((self.temp / "old-before-upgrade.db").exists())

    def check(self, decided):
        self.assertEqual(self.review(), [], "those to decide about are compared again first")
        self.work()
        self.assertEqual(sorted(card["automatic"] or card["id"] for card in self.picker.cards("rejected", 9)), [True, decided])
        self.assertEqual((len(self.review()), len(self.picker.cards("hidden", 9))), (2, 0))
        photos = [row["photo"] for row in self.picker.library._all("SELECT photo FROM wallpapers ORDER BY photo")]
        self.assertEqual(photos[:2], ["wsupercars:Brand/1-0", "wsupercars:Brand/1-1"])

    def test_gets_ids_and_fingerprints_and_keeps_every_decision(self):
        decided = self.upgrade(VERSION_0)
        asked = len(self.session.asked)
        self.check(decided)
        self.assertEqual(len(self.session.asked), asked, "the upgrade needs nothing from the website")

    def test_from_before_there_were_several_websites_goes_on_where_it_was(self):
        decided = self.upgrade(VERSION_1)
        self.check(decided)
        asked = len(self.session.asked)
        self.work()
        self.assertEqual(len(self.session.asked), asked)
        self.session.cars.append(car(3, "2026-01-03T00:00:00", wallpapers=1))
        with self.picker.library.db:
            self.picker.library.db.execute("UPDATE progress SET checked = 0")
        self.work()
        self.assertIn("Car 3 – GT", [card["title"] for card in self.review()])


    def test_from_before_a_cut_could_be_chosen(self):
        self.check(self.upgrade(VERSION_3))

    def test_from_before_the_car_was_centered(self):
        self.check(self.upgrade(VERSION_4))

    def test_copies_that_an_earlier_version_did_not_recognise_are_found_after_the_update(self):
        with patch("wallpaper_picker.looks.difference", return_value=2):
            self.make(car(2, "2026-01-02T00:00:00"), car(1, "2026-01-01T00:00:00", copies={0: (2, 0)}))
            self.work()
            self.assertEqual(len(self.picker.cards("hidden", 9)), 0)
            first, copy = [row["id"] for row in self.picker.library._all(
                "SELECT id FROM wallpapers WHERE photo IN ('wsupercars:Brand/1-0', 'wsupercars:Brand/2-0') ORDER BY id")]
            self.picker.decide({copy: "rejected"})
        self.reopen(VERSION_5)
        self.work()
        self.assertEqual({card["id"]: card["automatic"] and card["reason"] for card in self.picker.cards("rejected", 9)},
                         {copy: False, first: "Same photo as one you rejected"})

    def test_the_copies_of_a_copy_belong_to_the_first_one(self):
        self.make(car(1, "2026-01-01T00:00:00", wallpapers=3))
        self.work()
        first, second, third = [row["id"] for row in self.picker.library._all("SELECT id FROM wallpapers ORDER BY id")]
        self.picker.library.set_look(third, "1", second)
        self.picker.library.set_look(second, "1", first)
        self.assertEqual([row["same_as"] for row in self.picker.library._all("SELECT same_as FROM wallpapers ORDER BY id")], [None, first, first])

    def test_the_brand_that_was_chosen_stays_chosen(self):
        self.upgrade(VERSION_2 + "INSERT OR REPLACE INTO settings VALUES ('brand', '11');"
                     "INSERT INTO cars(date, title, link, site, number) VALUES ('2026', '2024 Ferrari 296 at Spa', '', 'supercars.net', '7');")
        settings = self.picker.library.settings()
        self.assertEqual((settings["brands"], "brand" in settings), ([11], False))
        self.assertEqual({row["brand"] for row in self.picker.library._all(
            "SELECT b.brand FROM car_brands b JOIN cars c ON c.id = b.car WHERE c.number = '7'")} - {ALL_BRANDS}, {11})
        self.work()
        self.assertTrue(self.review())


class PicturesTheUserAlreadyHas(PickerTest):
    def put(self, folder, number, position=0, size=(1600, 1000)):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{number}-{position}.jpg").write_bytes(photo(number, position, size=size))

    def make(self, *cars):
        super().make(*cars or [car(n, f"2026-01-0{n}T00:00:00", wallpapers=1) for n in (1, 2, 3)])
        self.mine = self.temp / "mine"

    def titles(self, view="review"):
        return sorted(card["title"][:5] for card in self.picker.cards(view, 9))

    def test_are_not_shown_for_review(self):
        self.make()
        self.put(self.folder, 1)               # in the folder for approved wallpapers
        self.put(self.mine / "2025", 2)        # and somewhere else, in a folder inside it
        self.picker.change_settings({"existing": str(self.mine)})
        self.work()
        self.assertEqual((self.titles(), self.titles("rejected")), (["Car 3"], ["Car 1", "Car 2"]))
        self.assertEqual({card["reason"] for card in self.picker.cards("rejected", 9)}, {"You already have this one"})
        state = self.picker.state()
        self.assertEqual((state["existing"], state["counts"]["duplicates"], state["settings"]["existing"]), ({"known": 2, "left": 0}, 2, str(self.mine)))

    def test_are_also_found_among_what_was_loaded_before_and_come_back_with_the_setting_off(self):
        self.make()
        self.work()
        self.put(self.mine, 2)
        self.picker.change_settings({"existing": str(self.mine)})
        self.work()
        self.assertEqual((self.titles(), self.titles("rejected")), (["Car 1", "Car 3"], ["Car 2"]))
        self.picker.change_settings({"existing": None})
        self.work()
        self.assertEqual((len(self.titles()), len(self.titles("rejected")), self.picker.state()["existing"]["known"]), (3, 0, 0))

    def test_only_new_and_changed_files_are_looked_at_again(self):
        self.make()
        self.put(self.mine, 2)
        self.put(self.mine, 9)
        self.put(self.mine, 8, size=(390, 244))  # too small to be a wallpaper
        (self.mine / "broken.png").write_bytes(b"not a picture")
        self.picker.change_settings({"existing": str(self.mine)})
        self.work()
        self.picker._search_folders()
        self.assertEqual(len(self.picker.to_look_at), 0)
        (self.mine / "2-0.jpg").write_bytes(photo(1, 0, size=(1700, 1000)))
        self.picker._search_folders()
        self.assertEqual([file.name for file in self.picker.to_look_at], ["2-0.jpg"])
        self.work()
        self.assertEqual(self.titles("rejected"), ["Car 1"])

    @unittest.skipUnless(sys.platform == "win32", "only Windows marks files this way")
    def test_files_that_are_only_in_the_cloud_are_not_downloaded(self):
        self.make()
        self.put(self.mine, 1)
        self.put(self.mine, 2)
        ctypes.windll.kernel32.SetFileAttributesW(str(self.mine / "1-0.jpg"), 0x1000)  # as OneDrive marks them
        self.picker.change_settings({"existing": str(self.mine)})
        self.picker._search_folders()
        self.assertEqual([file.name for file in self.picker.to_look_at], ["2-0.jpg"])

    def test_a_picture_that_cannot_be_read_is_left_out_and_the_others_follow(self):
        self.make()
        self.put(self.mine, 1)
        self.put(self.mine, 2)
        self.picker.change_settings({"existing": str(self.mine)})
        self.picker.look_at_existing()  # this only finds the files
        with patch("wallpaper_picker.picker._open_small", side_effect=RuntimeError):
            self.assertRaises(RuntimeError, self.picker.look_at_existing)
        self.work()
        self.assertEqual(self.picker.state()["existing"], {"known": 1, "left": 0})

    def test_what_the_app_saved_does_not_count(self):
        self.make()
        self.work()
        self.picker.decide({card["id"]: "approved" for card in self.review(1)})
        self.work()
        self.picker._search_folders()
        self.assertEqual((len(self.picker.to_look_at), len(self.files())), (0, 1))

    def test_the_thumbnails_of_the_app_itself_are_left_out(self):
        self.make()
        self.work()
        self.picker.change_settings({"existing": str(self.temp)})
        self.work()
        self.assertEqual((len(self.titles()), self.picker.state()["existing"]["known"]), (3, 0))


del PickerTest  # or its tests would run here again
