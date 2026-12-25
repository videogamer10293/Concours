"""What the app remembers: cars, wallpapers, the user's decisions and settings (one SQLite file)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from .model import THRESHOLD
from .site import Car
from .wsupercars import WSupercars, photo_id

ALL_BRANDS = 0
DEFAULTS = {"brand": ALL_BRANDS, "folder": None, "screen": None, "hide_white": True, "hide_renders": False,
            "highest": False,
            "only_photos": None,      # for websites that also have art. None: not until there is a model
            "without": {},            # websites that the user does not want to see, for each list
            "alphacoders_key": None}

VERSION = 2  # of the tables below
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS brands(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
-- A car, a gallery or a single photo: whatever has a page of its own on that website.
CREATE TABLE IF NOT EXISTS cars(
    id INTEGER PRIMARY KEY, date TEXT NOT NULL, title TEXT NOT NULL, link TEXT NOT NULL,
    site TEXT NOT NULL, number TEXT NOT NULL  -- the website, and its own number for the car
);
CREATE UNIQUE INDEX IF NOT EXISTS cars_by_number ON cars(site, number);
CREATE TABLE IF NOT EXISTS car_brands(brand INTEGER, car INTEGER, PRIMARY KEY(brand, car)) WITHOUT ROWID;
-- How far each brand's list on each website has been read. Everything between oldest and newest is known.
CREATE TABLE IF NOT EXISTS progress(
    site TEXT NOT NULL, brand INTEGER NOT NULL, newest TEXT NOT NULL, oldest TEXT NOT NULL,
    finished INTEGER NOT NULL, checked REAL NOT NULL,
    pages INTEGER NOT NULL,     -- how many pages have been read
    checking INTEGER NOT NULL,  -- how many pages of a search for new cars, 0 if there is none going on
    PRIMARY KEY(site, brand)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS wallpapers(
    id INTEGER PRIMARY KEY,
    photo TEXT NOT NULL,                    -- the photo ID: the website and its own name for the photo
    car INTEGER NOT NULL REFERENCES cars(id),
    position INTEGER NOT NULL,
    thumb_url TEXT NOT NULL UNIQUE,
    sizes TEXT NOT NULL,                    -- {"3840x2160": address, ...}
    thumb INTEGER NOT NULL DEFAULT 0,       -- 0 not fetched yet, 1 saved, -1 not on the site, -2 failed today
    look TEXT,                              -- the fingerprint, see looks.py; empty until the thumbnail is there
    same_as INTEGER,                        -- the wallpaper that shows the same photo and came first
    white INTEGER NOT NULL DEFAULT 0,
    render REAL,                            -- the optional model's answers, empty until it has looked: is it a render,
    is_car REAL,                            -- is it a real car,
    art REAL,                               -- and is it art? These two only for websites that have such pictures
    decision TEXT NOT NULL DEFAULT 'new',   -- new, approved, rejected, or skipped for the whole car
    decided REAL,
    file TEXT,                              -- where the approved wallpaper was saved
    was_there INTEGER NOT NULL DEFAULT 0,   -- 1 if the user already had that file, so it is not the app's to delete
    problem TEXT                            -- why it could not be saved
);
CREATE UNIQUE INDEX IF NOT EXISTS wallpapers_by_photo ON wallpapers(photo);
CREATE INDEX IF NOT EXISTS wallpapers_by_car ON wallpapers(car);
CREATE INDEX IF NOT EXISTS wallpapers_by_decision ON wallpapers(decision, decided);
"""

# How the review page works through the cars of the chosen brand, newest first. Of each car it shows one photo, the
# first that no filter sets aside. If the user approves or rejects that one, the car is `opened` and its other photos
# follow. If the user skips the car, they never do. A photo that is not in turn is not fetched from the website.
TURNS = """
    WITH filtered AS (
        SELECT w.id, w.car, w.position, w.decision, w.decided, w.thumb, c.date, c.site,
               w.decision = 'new' AND w.thumb = 1 AND w.look IS NOT NULL AS undecided,
               CASE WHEN w.same_as IS NOT NULL THEN 'copy'
                    WHEN :hide_white AND w.white THEN 'white'
                    WHEN :only_photos AND instr(:mixed, c.site) AND w.is_car < :threshold THEN 'no car'
                    WHEN :only_photos AND instr(:mixed, c.site) AND w.art >= :threshold THEN 'art'
                    WHEN :hide_renders AND w.render >= :threshold THEN 'render' END AS reason,
               -- while the model is in use, photos wait for its answers
               :model_in_use AND :hide_renders AND w.render IS NULL AS ask_render,
               :model_in_use AND :only_photos AND instr(:mixed, c.site) AND w.art IS NULL AS ask_photo
        FROM wallpapers w
        JOIN cars c ON c.id = w.car
        JOIN car_brands b ON b.car = w.car AND b.brand = :brand
        JOIN progress p ON p.site = c.site AND p.brand = :brand AND c.date >= p.oldest  -- as far as the list has been read
    ), here AS (
        SELECT *, reason IS NOT NULL AS set_aside, NOT ask_render AND NOT ask_photo AS scored FROM filtered
    ), whole AS (
        SELECT car, MAX(decision = 'skipped') AS skipped, MAX(decision IN ('approved', 'rejected')) AS opened,
               MIN(CASE WHEN decision IN ('approved', 'rejected') THEN decided END) AS opened_at,
               MIN(CASE WHEN undecided AND NOT set_aside THEN position END) AS first
        FROM here GROUP BY car
    ), turns AS (
        SELECT here.*, skipped, opened, opened_at,
               undecided AND NOT set_aside AND NOT skipped AND (opened OR position = first) AS in_turn,
               thumb = 0 AND decision = 'new' AND NOT skipped AND (opened OR first IS NULL) AS to_fetch
        FROM here JOIN whole USING (car)
    )
"""
# A decision that was undone comes back at the top.
IN_ORDER = " ORDER BY t.decided IS NOT NULL DESC, t.opened DESC, t.opened_at, t.date DESC, t.car DESC, t.position"
# With several websites, the page takes turns between them. By date alone, one would only follow when another is finished.
TAKING_TURNS = f""" ORDER BY t.decided IS NOT NULL DESC, ROW_NUMBER() OVER (
    PARTITION BY t.site, t.decided IS NOT NULL {IN_ORDER}), t.site"""
FOUND = ("copies", "white", "no_car", "art", "renders", "checked")
COUNTED = ("review", "following", "unscored", "unseen", "hidden", "approved", "rejected", *FOUND)


class Library:
    def __init__(self, path: Path | str, mixed: str = ""):
        """`mixed`: the names of the websites that also have art and pictures of other things."""
        self.mixed = mixed
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        _upgrade(self.db, Path(path))
        self.db.executescript("PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL;" + SCHEMA + f"PRAGMA user_version = {VERSION};")
        with self.db:  # thumbnails that kept failing get another chance each time the app starts
            self.db.execute("UPDATE wallpapers SET thumb = 0 WHERE thumb = -2")

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def _all(self, sql: str, values=()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, values).fetchall()

    def _one(self, sql: str, values=()) -> sqlite3.Row | None:
        with self.lock:
            return self.db.execute(sql, values).fetchone()

    # ---------- Settings ----------

    def settings(self) -> dict:
        return DEFAULTS | {row["name"]: json.loads(row["value"]) for row in self._all("SELECT * FROM settings")}

    def change_settings(self, changes: dict) -> None:
        with self.lock, self.db:
            self.db.executemany("INSERT OR REPLACE INTO settings VALUES (?, ?)",
                                [(name, json.dumps(value)) for name, value in changes.items()])

    def _view(self, model_in_use: bool = False) -> dict:
        settings = self.settings()
        return {name: settings[name] for name in ("brand", "hide_white", "hide_renders", "only_photos")} | {
            "threshold": THRESHOLD, "model_in_use": model_in_use, "mixed": self.mixed}

    # ---------- Reading the websites' lists ----------

    def brands(self) -> list[dict]:
        return [dict(row) for row in self._all("SELECT id, name FROM brands ORDER BY name COLLATE NOCASE")]

    def set_brands(self, brands: list[tuple[int, str]]) -> None:
        with self.lock, self.db:
            self.db.executemany("INSERT OR REPLACE INTO brands VALUES (?, ?)", brands)

    def progress(self, site: str, brand: int) -> dict | None:
        row = self._one("SELECT * FROM progress WHERE site = ? AND brand = ?", (site, brand))
        return row and dict(row)

    def cars_on(self, site: str, brand: int, date: str) -> list[str]:
        return [row["number"] for row in self._all(
            "SELECT c.number FROM cars c JOIN car_brands b ON b.car = c.id AND b.brand = ? WHERE c.site = ? AND c.date = ?",
            (brand, site, date))]

    def add_older(self, site: str, brand: int, cars: list[Car], last: bool, in_order: bool = True) -> None:
        """Store the next page of a brand's list. `last`: there are no older cars.

        `in_order`: the list is read by date, so cars before the oldest one may still be missing.
        """
        with self.lock, self.db:
            self._add_cars(site, brand, cars)
            before = self.progress(site, brand)
            dates = [car.date for car in cars]
            if before:
                self.db.execute("UPDATE progress SET oldest = ?, finished = ?, pages = pages + 1 WHERE site = ? AND brand = ?",
                                (min([before["oldest"], *dates]), last, site, brand))
            else:
                self.db.execute("INSERT INTO progress VALUES (?, ?, ?, ?, ?, ?, 1, 0)", (
                    site, brand, max(dates, default=""), min(dates, default="") if in_order else "", last, time.time()))

    def add_newer(self, site: str, brand: int, cars: list[Car], last: bool, in_order: bool = True) -> None:
        """Store cars that are new on the website. `last`: the list is up to date again.

        `in_order`: they come from old to new. Otherwise there is a gap below them until the last page.
        """
        with self.lock, self.db:
            self._add_cars(site, brand, cars)
            newest = max((car.date for car in cars), default="") if in_order else self._one(
                "SELECT MAX(c.date) FROM cars c JOIN car_brands b ON b.car = c.id AND b.brand = ? WHERE c.site = ?", (brand, site))[0]
            if in_order or last:
                self.db.execute("UPDATE progress SET newest = MAX(newest, ?) WHERE site = ? AND brand = ?", (newest or "", site, brand))
            self.db.execute("UPDATE progress SET checked = CASE WHEN ? THEN ? ELSE checked END, "
                            "checking = CASE WHEN ? THEN 0 ELSE checking + 1 END WHERE site = ? AND brand = ?",
                            (last, time.time(), last, site, brand))

    def _add_cars(self, site: str, brand: int, cars: list[Car]) -> None:
        for car in cars:
            self.db.execute("INSERT OR IGNORE INTO cars(date, title, link, site, number) VALUES (?, ?, ?, ?, ?)",
                            (car.date, car.title, car.link, site, car.number))
            number = self._one("SELECT id FROM cars WHERE site = ? AND number = ?", (site, car.number))["id"]
            self.db.executemany("INSERT OR IGNORE INTO car_brands VALUES (?, ?)",
                                [(b, number) for b in {ALL_BRANDS, brand, *car.brands}])
            self.db.executemany(
                "INSERT OR IGNORE INTO wallpapers(photo, car, position, thumb_url, sizes) VALUES (?, ?, ?, ?, ?)",
                [(photo, number, n, thumb, json.dumps(sizes)) for n, (photo, thumb, sizes) in enumerate(car.wallpapers)])

    def read_again(self, site: str) -> None:
        """Start again at the top of a website's lists, because they depend on a setting that changed."""
        with self.lock, self.db:
            self.db.execute("DELETE FROM progress WHERE site = ?", (site,))

    # ---------- Work for the background loop ----------

    def next_without_thumbnail(self, sites: list[str], opened: bool = False) -> dict | None:
        """`opened`: only the other photos of a car that the user is deciding about."""
        return self._turn("t.to_fetch AND t.opened" if opened else "t.to_fetch", sites)

    def next_unscored(self, sites: list[str]) -> dict | None:
        return self._turn("t.in_turn AND NOT t.scored", sites, TAKING_TURNS, model_in_use=True)

    def next_to_save(self, sites: list[str]) -> dict | None:
        return _wallpaper(self._one("SELECT w.*, c.site FROM wallpapers w JOIN cars c ON c.id = w.car WHERE w.decision = 'approved' "
                                    f"AND w.file IS NULL AND w.problem IS NULL AND {_one_of(sites)} ORDER BY w.decided LIMIT 1"))

    def _turn(self, condition: str, sites: list[str], order: str = IN_ORDER, model_in_use: bool = False) -> dict | None:
        return _wallpaper(self._one(
            f"{TURNS} SELECT w.*, t.site, t.ask_render, t.ask_photo FROM turns t JOIN wallpapers w ON w.id = t.id "
            f"JOIN cars c ON c.id = w.car WHERE {condition} AND {_one_of(sites)} {order} LIMIT 1", self._view(model_in_use)))

    def set_thumbnail(self, wallpaper: int, white: bool) -> None:
        self._update(wallpaper, thumb=1, white=white)

    def next_without_look(self) -> dict | None:
        """Decided wallpapers go first, so that the copies of those are recognised, and not the other way around."""
        return _wallpaper(self._one("SELECT * FROM wallpapers WHERE thumb = 1 AND look IS NULL "
                                    "ORDER BY decision = 'new', id LIMIT 1"))

    def looks(self) -> dict[int, str]:
        """The fingerprints to compare a new photo with. Copies are left out: they match the one that came first."""
        return {row["id"]: row["look"] for row in self._all(
            "SELECT id, look FROM wallpapers WHERE look IS NOT NULL AND same_as IS NULL")}

    def set_look(self, wallpaper: int, look: str, same_as: int | None = None) -> None:
        with self.lock, self.db:
            self.db.execute("""UPDATE wallpapers SET look = :look, same_as = CASE WHEN decision = 'new' THEN
                                   (SELECT COALESCE(first.same_as, first.id) FROM wallpapers first WHERE first.id = :same_as)
                               END WHERE id = :wallpaper""", {"look": look, "same_as": same_as, "wallpaper": wallpaper})

    def no_thumbnail(self, wallpaper: int, for_now: bool = False) -> None:
        self._update(wallpaper, thumb=-2 if for_now else -1)

    def set_answers(self, wallpaper: int, **answers: float) -> None:
        """What the model said: render, is_car or art."""
        self._update(wallpaper, **answers)

    def not_saved(self, wallpaper: int, problem: str) -> None:
        self._update(wallpaper, problem=problem)

    def saved(self, wallpaper: int, file: str, was_there: bool) -> bool:
        """Remember the saved file. False if the user changed their mind while it was downloading."""
        with self.lock, self.db:
            return self.db.execute("UPDATE wallpapers SET file = ?, was_there = ? WHERE id = ? AND decision = 'approved'",
                                   (file, was_there, wallpaper)).rowcount == 1

    def retry_saving(self) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE wallpapers SET problem = NULL WHERE decision = 'approved'")

    def _update(self, wallpaper: int, **changes) -> None:
        with self.lock, self.db:
            self.db.execute(f"UPDATE wallpapers SET {', '.join(f'{name} = ?' for name in changes)} WHERE id = ?",
                            (*changes.values(), wallpaper))

    # ---------- What the page shows ----------

    def wallpaper(self, wallpaper: int) -> dict | None:
        return _wallpaper(self._one("SELECT * FROM wallpapers WHERE id = ?", (wallpaper,)))

    def cards(self, view: str, limit: int, sites: list[str], model_in_use: bool = False) -> list[dict]:
        if view in ("review", "hidden"):
            condition = "t.in_turn AND t.scored" if view == "review" else "t.undecided AND t.set_aside AND NOT t.skipped"
            source, order = f"turns t JOIN wallpapers w ON w.id = t.id JOIN cars c ON c.id = w.car WHERE {condition}", TAKING_TURNS
        else:
            decisions = "('approved')" if view == "approved" else "('rejected', 'skipped')"
            source = f"wallpapers w JOIN cars c ON c.id = w.car WHERE w.decision IN {decisions}"
            order = " ORDER BY w.decided DESC, w.id"
        extra = "t.opened, t.reason" if view in ("review", "hidden") else "0 AS opened, NULL AS reason"
        rows = self._all(f"""{TURNS} SELECT w.*, c.title, c.link, c.site, {extra},
                                 (SELECT decision FROM wallpapers first WHERE first.id = w.same_as) AS copy_of,
                                 (SELECT COUNT(*) FROM wallpapers other WHERE other.car = w.car AND other.id != w.id
                                  AND other.decision = 'new' AND other.thumb >= 0) AS others
                             FROM {source} AND {_one_of(sites)} {order} LIMIT :limit""", self._view(model_in_use) | {"limit": limit})
        return [_wallpaper(row) for row in rows]

    def counts(self, model_in_use: bool = False) -> dict[str, dict]:
        """How many wallpapers there are of each kind, for each website."""
        rows = self._all(f"""{TURNS} SELECT site,
            COUNT(CASE WHEN in_turn AND scored THEN 1 END) AS review,
            COUNT(CASE WHEN in_turn AND scored AND opened THEN 1 END) AS following,
            COUNT(CASE WHEN in_turn AND NOT scored THEN 1 END) AS unscored,
            COUNT(CASE WHEN to_fetch THEN 1 END) AS unseen,
            COUNT(CASE WHEN aside THEN 1 END) AS hidden,
            COUNT(CASE WHEN aside AND reason = 'copy' THEN 1 END) AS copies,
            COUNT(CASE WHEN aside AND reason = 'white' THEN 1 END) AS white,
            COUNT(CASE WHEN aside AND reason = 'no car' THEN 1 END) AS no_car,
            COUNT(CASE WHEN aside AND reason = 'art' THEN 1 END) AS art,
            COUNT(CASE WHEN aside AND reason = 'render' THEN 1 END) AS renders,
            COUNT(CASE WHEN thumb = 1 AND (scored OR set_aside OR decision != 'new') THEN 1 END) AS checked
            FROM (SELECT *, undecided AND set_aside AND NOT skipped AS aside FROM turns) GROUP BY site""", self._view(model_in_use))
        rows += self._all("""SELECT c.site, COUNT(CASE WHEN decision = 'approved' THEN 1 END) AS approved,
                                    COUNT(CASE WHEN decision IN ('rejected', 'skipped') THEN 1 END) AS rejected
                             FROM wallpapers w JOIN cars c ON c.id = w.car WHERE decision != 'new' GROUP BY c.site""")
        counts: dict[str, dict] = {}
        for row in map(dict, rows):
            counts.setdefault(row.pop("site"), dict.fromkeys(COUNTED, 0)).update(row)
        return counts

    def saving(self) -> dict:
        return dict(self._one("""SELECT COUNT(CASE WHEN problem IS NULL THEN 1 END) AS saving,
                                        COUNT(CASE WHEN problem IS NOT NULL THEN 1 END) AS failed
                                 FROM wallpapers WHERE decision = 'approved' AND file IS NULL"""))

    def decide(self, decisions: dict[int, str]) -> list[tuple[str, bool]]:
        """Record decisions. Returns the saved files that are no longer approved, and whether the user had them before."""
        dropped = []
        with self.lock, self.db:
            for wallpaper, decision in decisions.items():
                now = self.wallpaper(wallpaper)
                if not now or now["decision"] == decision or (now["decision"], decision) == ("approved", "skipped"):
                    continue  # skipping a car never undoes an approval
                if now["file"]:
                    dropped.append((now["file"], bool(now["was_there"])))
                self.db.execute(
                    "UPDATE wallpapers SET decision = ?, decided = ?, file = NULL, problem = NULL WHERE id = ?",
                    (decision, time.time(), wallpaper))
                if decision != "new" and now["same_as"]:
                    self._comes_first(wallpaper, now["same_as"])
        return dropped

    def _comes_first(self, copy: int, first: int) -> None:
        """The user decided about a copy. If the first one is still undecided, it must not be asked about as well."""
        if self.wallpaper(first)["decision"] == "new":
            self.db.execute("UPDATE wallpapers SET same_as = ? WHERE same_as = ? OR id = ?", (copy, first, first))
            self.db.execute("UPDATE wallpapers SET same_as = NULL WHERE id = ?", (copy,))


def _upgrade(db: sqlite3.Connection, path: Path) -> None:
    """Bring a library from an earlier version up to date, after making a copy of it."""
    old = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'wallpapers'").fetchone()
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if not old or version >= VERSION:
        return
    copy = sqlite3.connect(path.with_name(f"{path.stem}-before-upgrade.db"))
    try:
        db.backup(copy)
    finally:
        copy.close()
    with db:
        db.execute("BEGIN")
        if version < 1:  # photos had no ID yet
            for column in ("photo TEXT", "look TEXT", "same_as INTEGER"):
                db.execute(f"ALTER TABLE wallpapers ADD COLUMN {column}")
            db.executemany("UPDATE wallpapers SET photo = ? WHERE id = ?", [
                (photo_id(row["thumb_url"]), row["id"]) for row in db.execute("SELECT id, thumb_url FROM wallpapers").fetchall()])
        # Version 1 only knew wsupercars, and used the site's own numbers for the cars
        db.execute(f"ALTER TABLE cars ADD COLUMN site TEXT NOT NULL DEFAULT '{WSupercars.name}'")
        db.execute("ALTER TABLE cars ADD COLUMN number TEXT NOT NULL DEFAULT ''")
        db.execute("UPDATE cars SET number = id")
        for column in ("is_car REAL", "art REAL"):
            db.execute(f"ALTER TABLE wallpapers ADD COLUMN {column}")
        db.execute("ALTER TABLE progress RENAME TO old_progress")
        db.execute(next(table for table in SCHEMA.split(";") if "EXISTS progress(" in table))
        db.execute(f"""INSERT INTO progress SELECT '{WSupercars.name}', brand, newest, oldest, finished, checked, 0, 0
                       FROM old_progress""")
        db.execute("DROP TABLE old_progress")
        db.execute(f"PRAGMA user_version = {VERSION}")


def _one_of(sites: list[str]) -> str:
    """A condition for the websites to look at. Their names come from the app's own list, never from the page."""
    return f"c.site IN ({', '.join(repr(site) for site in sites)})"


def _wallpaper(row: sqlite3.Row | None) -> dict | None:
    return row and dict(row) | {"sizes": json.loads(row["sizes"])}
