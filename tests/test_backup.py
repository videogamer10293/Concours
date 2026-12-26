import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.fake_site import FakeSession, car
from tests.test_picker import PickerTest
from wallpaper_picker import backup
from wallpaper_picker.picker import Picker
from wallpaper_picker.wsupercars import WSupercars


class RestoringABackup(PickerTest):
    def saved(self):
        """A backup of a library with one approved, one rejected and one new wallpaper."""
        self.make(*[car(n, f"2026-01-0{n}T00:00:00", wallpapers=1) for n in (1, 2, 3)])
        self.work()
        one, two, _ = [card["id"] for card in self.review()]
        self.picker.decide({one: "approved", two: "rejected"})
        self.work()
        return self.picker.make_backup()

    def on_another_computer(self, file, folder="Pictures of someone else"):
        data = self.temp / "other"
        data.mkdir(exist_ok=True)
        (data / backup.WAITING).write_bytes(file.read_bytes())
        backup.put_in_place(data)
        self.other = FakeSession(self.session.cars)
        picker = Picker(data, [WSupercars(self.other, pause=0)], self.model, self.temp / folder)
        self.addCleanup(picker.stop)
        return picker

    def test_everything_is_there_and_missing_wallpapers_are_downloaded_again(self):
        self.saved()
        self.picker.library.db.execute("UPDATE wallpapers SET file = 'C:/gone/' || id || '.jpg' WHERE file IS NOT NULL")
        self.picker.library.db.commit()
        picker = self.on_another_computer(self.picker.make_backup())
        self.assertEqual([len(picker.cards(view, 9)) for view in ("approved", "rejected", "review")], [1, 1, 1])
        while picker.step():
            pass
        self.assertEqual(len(list((self.temp / "Pictures of someone else").iterdir())), 1)
        self.assertEqual(self.other.count("/thumbnails/"), 0, "the thumbnails are in the backup")
        self.assertFalse(picker.library.settings()["restored"], "this is done only once")

    def test_wallpapers_that_are_here_stay_as_they_are(self):
        picker = self.on_another_computer(self.saved())
        while picker.step():
            pass
        self.assertEqual(self.other.count("/wallpapers/"), 0)
        card, = picker.cards("approved", 9)
        self.assertTrue(card["saved"])

    def test_what_was_there_is_kept(self):
        file = self.saved()
        data = self.temp / "data"
        self.picker.stop()
        (data / backup.WAITING).write_bytes(file.read_bytes())
        backup.put_in_place(data)
        self.assertTrue((data / "library-before-restore.db").exists() and (data / "thumbs-before-restore").is_dir())
        self.assertFalse((data / backup.WAITING).exists())
        before = (data / "library-before-restore.db").read_bytes()
        backup.put_in_place(data)
        self.assertEqual((data / "library-before-restore.db").read_bytes(), before, "starting again changes nothing")

    def test_a_damaged_one_does_not_keep_the_app_from_opening(self):
        data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (data / backup.WAITING).write_bytes(b"damaged")
        backup.put_in_place(data)
        self.assertEqual(sorted(path.name for path in data.iterdir() if path.is_file()), ["restore-failed.zip"])

    def test_refuses_what_the_app_did_not_make(self):
        file = self.saved()
        library = self.temp / "library.db"
        for change, message in (("PRAGMA user_version = 99", "newer version"),
                                ("CREATE TRIGGER t AFTER UPDATE ON settings BEGIN DELETE FROM wallpapers; END", "not a backup"),
                                ("DROP TABLE wallpapers", "not a backup")):
            with self.subTest(change):
                self.picker.library.copy_to(library)
                db = sqlite3.connect(library)
                db.execute(change)
                db.close()
                with zipfile.ZipFile(file) as good, zipfile.ZipFile(self.temp / "changed.zip", "w") as changed:
                    changed.writestr(backup.ABOUT, good.read(backup.ABOUT))
                    changed.write(library, backup.LIBRARY)
                self.assertRaisesRegex(backup.BackupError, message, backup.check, self.temp / "changed.zip")
                library.unlink()


del PickerTest  # or its tests would run here again


if __name__ == "__main__":
    unittest.main()
