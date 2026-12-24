import io
import sqlite3
import unittest

from PIL import Image, ImageDraw, ImageEnhance

from tests.fake_site import car, photo
from tests.test_picker import PickerTest
from wallpaper_picker import looks
from wallpaper_picker.library import Library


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

    def test_a_small_change_in_the_same_scene_is_another_photo(self):
        for light in (60, 25):  # also in the dark, where everything differs less
            closed = Image.new("RGB", (390, 244), (4, 4, 5))
            ImageDraw.Draw(closed).rectangle([110, 120, 280, 170], fill=(light * 3, light * 3, light * 3))
            opened = closed.copy()
            ImageDraw.Draw(opened).rectangle([140, 80, 190, 120], fill=(light * 2, light * 2, light * 2))
            self.assertFalse(same(closed, opened))


class NeverTwice(PickerTest):
    def test_a_copy_is_not_shown_for_review(self):
        self.make(car(2, "2026-01-02T00:00:00"), car(1, "2026-01-01T00:00:00", copies={0: (2, 0)}))
        self.work()
        self.assertEqual(len(self.review()), 2)
        hidden, = self.picker.cards("hidden", 9)
        self.assertEqual(hidden["reason"], "Same photo as another one")
        counts = self.picker.state()["counts"]
        self.assertEqual((counts["copies"], counts["renders"], counts["white"]), (1, 0, 0))
        self.picker.decide({self.review()[0]["id"]: "rejected"})
        self.assertEqual(self.picker.cards("hidden", 9)[0]["reason"], "Same photo as one you rejected")

    def test_deciding_about_the_copy_settles_the_first_one(self):
        self.make(car(2, "2026-01-02T00:00:00"), car(1, "2026-01-01T00:00:00", copies={0: (2, 0)}))
        self.work()
        first, copy = self.review()[0]["id"], self.picker.cards("hidden", 9)[0]["id"]
        self.picker.decide({copy: "approved"})
        self.assertNotIn(first, [card["id"] for card in self.review()])
        self.assertEqual(self.picker.cards("hidden", 9)[0]["reason"], "Same photo as one you approved")
        self.picker.decide({copy: "new"})  # undone: one of the two is there to decide about again
        self.assertEqual({first, copy} & {card["id"] for card in self.review()}, {copy})

    def test_remembers_after_a_restart(self):
        self.make(car(1, "2026-01-01T00:00:00"))
        self.work()
        self.picker.decide({card["id"]: "rejected" for card in self.review()})
        self.assertEqual(self.picker.looks, {number: looks.from_text(look) for number, look in self.picker.library.looks().items()})


class AnEarlierLibrary(PickerTest):
    def test_gets_ids_and_fingerprints_and_keeps_every_decision(self):
        self.make(car(2, "2026-01-02T00:00:00"), car(1, "2026-01-01T00:00:00", copies={0: (2, 0)}))
        self.work()
        decided = self.review()[1]["id"]
        self.picker.decide({decided: "rejected"})
        self.work()
        path = self.temp / "old.db"
        db = sqlite3.connect(path)
        self.picker.library.db.backup(db)
        db.executescript("""DROP INDEX wallpapers_by_photo; ALTER TABLE wallpapers DROP COLUMN photo;
                            ALTER TABLE wallpapers DROP COLUMN look; ALTER TABLE wallpapers DROP COLUMN same_as;
                            PRAGMA user_version = 0;""")
        db.close()
        self.picker.library.close()
        self.picker.library, self.picker.looks = Library(path), {}
        self.assertTrue((self.temp / "old-before-upgrade.db").exists())
        self.assertEqual(self.review(), [], "nothing is shown before it was compared")
        asked = len(self.session.asked)
        self.work()
        self.assertEqual(len(self.session.asked), asked, "the upgrade needs nothing from the website")
        self.assertEqual([card["id"] for card in self.picker.cards("rejected", 9)], [decided])
        self.assertEqual((len(self.review()), len(self.picker.cards("hidden", 9))), (2, 1))
        photos = [row["photo"] for row in self.picker.library._all("SELECT photo FROM wallpapers ORDER BY photo")]
        self.assertEqual(photos[:2], ["wsupercars:Brand/1-0", "wsupercars:Brand/1-1"])


del PickerTest  # or its tests would run here again
