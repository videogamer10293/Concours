"""What the app remembers: cars, wallpapers, the user's decisions and settings (one SQLite file)."""

from __future__ import annotations

import functools
import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable

from .model import THRESHOLD
from .site import Car
from .sizes import is_wide
from .wsupercars import WSupercars, photo_id

ALL_BRANDS = 0
DEFAULTS = {"brands": [],             # to show only these. Empty: all
            "hidden_brands": [],      # never to show
            "folder": None, "existing": None,  # a folder with wallpapers that the user already has, besides the one for approved ones
            "screen": None,           # the resolution that the user chose. None: that of the largest screen,
            "largest_screen": None,   # which was this one when the app last looked
            "hide_white": True, "hide_renders": False,
            "only_wide": False,       # only photos that the website has in 16:9
            "highest": False,
            "center": True,           # the car, in pictures with another shape than the screen
            "only_photos": None,      # for websites that also have art. None: not until there is a model
            "without": {},            # websites that the user does not want to see, for each list
            "alphacoders_key": None,
            "likely_first": True,     # brands and websites that the user approves more often
            "zoom": 1,                # of the photo in the middle of the full-screen view
            "welcomed": False,        # the user has seen the first page and chosen the websites there
            "updates": True,          # look for a new version once a day
            "update": None,           # when the app last did that, and the version it found
            "skipped_update": None}   # the version that the user does not want to hear about

# Likeliest first: it only counts the user's own decisions
ENOUGH_DECISIONS = 30  # and so many approvals, before it changes the order. Until then the newest come first
ENOUGH_APPROVALS = 3
DOUBT = 10             # a brand or website is judged as if it had this many more decisions like all others
MOST_LIFT = {"brand": 4.0, "site": 2.0}  # the most that this can multiply or divide the chance to come early

VERSION = 6  # of the tables below
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS brands(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
-- A car, a gallery or a single photo: whatever has a page of its own on that website.
CREATE TABLE IF NOT EXISTS cars(
    id INTEGER PRIMARY KEY, date TEXT NOT NULL, title TEXT NOT NULL, link TEXT NOT NULL,
    site TEXT NOT NULL, number TEXT NOT NULL  -- the website, and its own number for the car
);
CREATE UNIQUE INDEX IF NOT EXISTS cars_by_number ON cars(site, number);
-- The brands of each car: those that wsupercars gives it, or that its title names, and the one it was searched for
CREATE TABLE IF NOT EXISTS car_brands(brand INTEGER, car INTEGER, PRIMARY KEY(brand, car)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS car_brands_by_car ON car_brands(car);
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
    have INTEGER,                           -- the picture in the user's own folders that shows the same photo
    duplicate REAL,                         -- when the app found that, if there is no doubt. It then counts as rejected, but not by the user
    white INTEGER NOT NULL DEFAULT 0,
    render REAL,                            -- the optional model's answers, empty until it has looked: is it a render,
    is_car REAL,                            -- is it a real car,
    art REAL,                               -- and is it art? These two only for websites that have such pictures
    decision TEXT NOT NULL DEFAULT 'new',   -- new, approved, rejected, or skipped for the whole car
    decided REAL,
    cut REAL,                               -- where the part is that fits the screen: 0 top or left, 1 bottom or right
    framed INTEGER NOT NULL DEFAULT 0,      -- 1 once the user has seen or chosen that part. Until then the app chose it
    middle TEXT,                            -- of the car in the thumbnail, see cars.py: "0.5 0.61", "" if there is none, or not looked for yet
    file TEXT,                              -- where the approved wallpaper was saved
    was_there INTEGER NOT NULL DEFAULT 0,   -- 1 if the user already had that file, so it is not the app's to delete
    problem TEXT                            -- why it could not be saved
);
CREATE UNIQUE INDEX IF NOT EXISTS wallpapers_by_photo ON wallpapers(photo);
CREATE INDEX IF NOT EXISTS wallpapers_by_car ON wallpapers(car);
CREATE INDEX IF NOT EXISTS wallpapers_by_decision ON wallpapers(decision, decided);
CREATE INDEX IF NOT EXISTS wallpapers_duplicate ON wallpapers(duplicate) WHERE duplicate IS NOT NULL;
CREATE INDEX IF NOT EXISTS wallpapers_without_look ON wallpapers(id) WHERE thumb = 1 AND look IS NULL;
CREATE INDEX IF NOT EXISTS wallpapers_without_middle ON wallpapers(id) WHERE thumb = 1 AND middle IS NULL;
-- Pictures that the user already has, to recognise them on the websites. What was recognised stays set aside if the file is deleted.
CREATE TABLE IF NOT EXISTS existing(
    id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, size INTEGER NOT NULL, modified INTEGER NOT NULL,
    look TEXT NOT NULL          -- the fingerprint, or nothing if it is too small or not a picture
);
CREATE TABLE IF NOT EXISTS robots(host TEXT PRIMARY KEY, read REAL NOT NULL, rules TEXT NOT NULL) WITHOUT ROWID;
-- The user's own filters. A changed one gets a new number, because the model's answers belong to the old words.
CREATE TABLE IF NOT EXISTS filters(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,         -- title: words in the title, picture: what the picture shows, which only the model can tell
    text TEXT NOT NULL,
    keep INTEGER NOT NULL,      -- 1: show only what matches, 0: hide what matches
    used INTEGER NOT NULL DEFAULT 1
);
-- How much more often than usual the user approves a brand or a website. These two are only in memory.
CREATE TEMP TABLE IF NOT EXISTS brand_lift(brand INTEGER PRIMARY KEY, lift REAL NOT NULL);
CREATE TEMP TABLE IF NOT EXISTS site_lift(site TEXT PRIMARY KEY, lift REAL NOT NULL);
CREATE TABLE IF NOT EXISTS answers(  -- the model's, to the filters of the kind picture
    wallpaper INTEGER NOT NULL, filter INTEGER NOT NULL, chance REAL NOT NULL, PRIMARY KEY(wallpaper, filter)
) WITHOUT ROWID;
"""

# How the review page works through the cars of the chosen brands, newest first. Of each car it shows one photo, the
# first that no filter sets aside. If the user approves or rejects that one, the car is `opened` and its other photos
# follow. If the user skips the car, they never do. A photo that is not in turn is not fetched from the website.
# Only cars with something left to decide take part, so this stays fast when thousands have been decided.
LISTED = """EXISTS (  -- as far as the list of the brand has been read
        SELECT 1 FROM car_brands b JOIN progress p ON p.site = c.site AND p.brand = b.brand AND c.date >= p.oldest
        WHERE b.car = c.id AND b.brand IN ({brands}))
    AND NOT EXISTS (SELECT 1 FROM car_brands b WHERE b.car = c.id AND b.brand IN ({hidden}))"""
OPEN = """(SELECT car FROM wallpapers WHERE decision = 'new' EXCEPT SELECT car FROM wallpapers WHERE decision = 'skipped')"""
# Rejected by the app. The decision stays `new`, so that the statistics and the order only go by what the user decided
DUPLICATE = "(w.duplicate IS NOT NULL AND w.decision = 'new')"
NOT_WIDE = ":only_wide AND w.decision = 'new' AND NOT has_wide(w.sizes)"
TURNS = f"""
    WITH filtered AS (
        SELECT w.id, w.car, w.position, w.decision, w.decided, w.thumb, w.look, c.date, c.site,
               w.decision = 'new' AND w.thumb = 1 AND w.look IS NOT NULL AS undecided, {DUPLICATE} AS duplicate,
               CASE WHEN w.same_as IS NOT NULL THEN 'copy'
                    WHEN w.have IS NOT NULL THEN 'have'
                    WHEN {NOT_WIDE} THEN 'shape'
                    WHEN :hide_white AND w.white THEN 'white'
                    WHEN :only_photos AND instr(:mixed, c.site) AND w.is_car < :threshold THEN 'no car'
                    WHEN :only_photos AND instr(:mixed, c.site) AND w.art >= :threshold THEN 'art'
                    WHEN :hide_renders AND w.render >= :threshold THEN 'render' END AS built_in,
               -- the first of the user's own filters that sets it aside
               CASE WHEN w.decision = 'new' THEN (
                   SELECT MIN(f.id) FROM filters f WHERE f.used AND f.kind = 'title' AND has_words(c.title, f.text) != f.keep) END AS by_title,
               CASE WHEN w.decision = 'new' THEN (
                   SELECT MIN(f.id) FROM filters f JOIN answers a ON a.filter = f.id AND a.wallpaper = w.id
                   WHERE f.used AND f.kind = 'picture' AND (a.chance >= :threshold) != f.keep) END AS by_picture,
               {NOT_WIDE} AS by_shape,
               -- while the model is in use, photos wait for its answers
               :model_in_use AND :hide_renders AND w.render IS NULL AS ask_render,
               :model_in_use AND :only_photos AND instr(:mixed, c.site) AND w.art IS NULL AS ask_photo,
               :model_in_use AND EXISTS (SELECT 1 FROM filters f WHERE f.used AND f.kind = 'picture' AND NOT EXISTS (
                   SELECT 1 FROM answers a WHERE a.wallpaper = w.id AND a.filter = f.id)) AS ask_own
        FROM wallpapers w JOIN cars c ON c.id = w.car
        WHERE w.car IN {OPEN} AND {LISTED}
    ), here AS (
        SELECT *, COALESCE(built_in, CASE WHEN COALESCE(by_title, by_picture) IS NOT NULL THEN 'own' END) AS reason,
               COALESCE(built_in, by_title, by_picture) IS NOT NULL AS set_aside,
               by_title IS NOT NULL OR by_shape AS unwanted,  -- which is known without its thumbnail, so that is never fetched
               NOT ask_render AND NOT ask_photo AND NOT ask_own AS scored
        FROM filtered
    ), whole AS (
        SELECT car, MAX(decision != 'new') AS opened, MIN(CASE WHEN decision != 'new' THEN decided END) AS opened_at,
               MIN(CASE WHEN undecided AND NOT set_aside THEN position END) AS first,
               CASE WHEN :likely_first THEN drawn(car, (
                   SELECT AVG(l.lift) FROM car_brands b CROSS JOIN brand_lift l ON l.brand = b.brand WHERE b.car = here.car)) END AS draw
        FROM here GROUP BY car
    ), turns AS (
        SELECT here.*, opened, opened_at, draw,
               undecided AND NOT set_aside AND (opened OR position = first) AS in_turn,
               thumb = 0 AND decision = 'new' AND NOT unwanted AND (opened OR first IS NULL) AS to_fetch
        FROM here JOIN whole USING (car)
    )
"""
# A decision that was undone comes back at the top.
IN_ORDER = " ORDER BY t.decided IS NOT NULL DESC, t.opened DESC, t.opened_at, t.draw DESC, t.date DESC, t.car DESC, t.position"
# With several websites, the page takes turns between them. By date alone, one would only follow when another is finished.
# One that the user approves more often gets more turns.
TURN = (f"ROW_NUMBER() OVER (PARTITION BY t.site, t.decided IS NOT NULL {IN_ORDER}) "
        "/ COALESCE((SELECT lift FROM site_lift s WHERE s.site = t.site), 1.0)")
TAKING_TURNS = f" ORDER BY t.decided IS NOT NULL DESC, {TURN}, t.site"
FOUND = ("duplicates", "copies", "have", "shape", "white", "no_car", "art", "renders", "own", "checked")
COUNTED = ("review", "following", "unlooked", "unscored", "unseen", "unseen_cars", "hidden", "approved", "rejected", *FOUND)


class Library:
    def __init__(self, path: Path | str, mixed: str = ""):
        """`mixed`: the names of the websites that also have art and pictures of other things."""
        self.mixed = mixed
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("has_words", 2, has_words, deterministic=True)
        self.db.create_function("has_wide", 1, has_wide, deterministic=True)
        self.db.create_function("drawn", 2, drawn, deterministic=True)
        _upgrade(self.db, Path(path))
        self.db.executescript("PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL;" + SCHEMA + f"PRAGMA user_version = {VERSION};")
        self.remembered: dict[str, tuple] = {}  # answers that stay the same until something is written
        self.decisions = 0  # goes up when something changes about what was decided
        with self.db:  # thumbnails that kept failing get another chance each time the app starts
            self.db.execute("UPDATE wallpapers SET thumb = 0 WHERE thumb = -2")

    @property
    def is_new(self) -> bool:
        return not self._one("SELECT 1 FROM cars LIMIT 1")

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def _all(self, sql: str, values=()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, values).fetchall()

    def _one(self, sql: str, values=()) -> sqlite3.Row | None:
        with self.lock:
            return self.db.execute(sql, values).fetchone()

    def _remember(self, name: str, when: tuple, ask):
        """The answer of `ask`, which is asked again only if `when` is different from the last time."""
        with self.lock:
            known = self.remembered.get(name)
            if not known or known[0] != when:
                known = self.remembered[name] = when, ask()
            return known[1]

    # ---------- Settings ----------

    def settings(self) -> dict:
        return DEFAULTS | {row["name"]: json.loads(row["value"]) for row in self._all("SELECT * FROM settings")}

    def change_settings(self, changes: dict) -> None:
        with self.lock, self.db:
            self.db.executemany("INSERT OR REPLACE INTO settings VALUES (?, ?)",
                                [(name, json.dumps(value)) for name, value in changes.items()])

    def _view(self, model_in_use: bool = False) -> dict:
        settings = self.settings()
        return {name: settings[name] for name in ("hide_white", "hide_renders", "only_photos", "only_wide")} | {
            "likely_first": self.likely_first(),
            "threshold": THRESHOLD, "model_in_use": model_in_use, "mixed": self.mixed}

    def likely_first(self) -> bool:
        """Whether the user wants this, and has decided about enough wallpapers for it. Looked at again every ten decisions."""
        wanted = self.settings()["likely_first"]
        return self._remember("lifts", (self.decisions // 10, wanted), lambda: self._weigh(wanted))

    def _weigh(self, wanted: bool) -> bool:
        """Work out how much more often than usual the user approves each brand and website."""
        def rates(source, name):
            return self._all(f"""SELECT {name}, COUNT(*), SUM(w.decision = 'approved') FROM wallpapers w {source}
                                 WHERE w.decision != 'new' GROUP BY 1""")
        sites = rates("JOIN cars c ON c.id = w.car", "c.site") if wanted else []
        decided, approved = sum(row[1] for row in sites), sum(row[2] for row in sites)
        enough = decided >= ENOUGH_DECISIONS and approved >= ENOUGH_APPROVALS
        brands = rates("JOIN car_brands b ON b.car = w.car JOIN brands ON brands.id = b.brand", "b.brand") if enough else []

        def lifts(rows, most):
            usual = approved / decided if enough else 1
            return [(name, min(max((good + DOUBT * usual) / (all_of_it + DOUBT) / usual, 1 / most), most)) for name, all_of_it, good in rows]
        with self.lock, self.db:
            self.db.execute("DELETE FROM brand_lift")
            self.db.execute("DELETE FROM site_lift")
            self.db.executemany("INSERT INTO brand_lift VALUES (?, ?)", lifts(brands, MOST_LIFT["brand"]))
            self.db.executemany("INSERT INTO site_lift VALUES (?, ?)", lifts(sites if enough else [], MOST_LIFT["site"]))
        return enough

    def _of_brands(self, sql: str) -> str:
        """Fill in which brands to look at. These are numbers from the settings, which only take brands that exist."""
        settings = self.settings()
        return sql.replace("{brands}", _numbers(settings["brands"] or [ALL_BRANDS])).replace("{hidden}", _numbers(settings["hidden_brands"]))

    # ---------- The user's own filters ----------

    def filters(self) -> list[dict]:
        return [dict(row) for row in self._all("SELECT * FROM filters ORDER BY id")]

    def add_filter(self, kind: str, text: str, keep: bool) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO filters(kind, text, keep) VALUES (?, ?, ?)", (kind, text, keep))

    def use_filter(self, number: int, used: bool) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE filters SET used = ? WHERE id = ?", (used, number))

    def remove_filter(self, number: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM answers WHERE filter = ?", (number,))
            self.db.execute("DELETE FROM filters WHERE id = ?", (number,))

    def unanswered(self, wallpaper: int) -> list[dict]:
        """The filters in use for which the model has not looked at this wallpaper yet."""
        return [dict(row) for row in self._all(
            "SELECT * FROM filters f WHERE used AND kind = 'picture' AND NOT EXISTS "
            "(SELECT 1 FROM answers a WHERE a.wallpaper = ? AND a.filter = f.id) ORDER BY id", (wallpaper,))]

    def set_answer(self, wallpaper: int, number: int, chance: float) -> None:
        with self.lock, self.db:  # not if the filter was removed while the model was looking
            self.db.execute("INSERT OR REPLACE INTO answers SELECT ?, id, ? FROM filters WHERE id = ?", (wallpaper, chance, number))

    def hidden_by_filter(self, sites: list[str]) -> dict[int, int]:
        """How many undecided wallpapers each of the user's filters hides, with those that were never loaded because of it."""
        return self._remember("hidden by filter", (self.db.total_changes, sites), lambda: {row[0]: row[1] for row in self._all(
            f"{self._of_brands(TURNS)} SELECT COALESCE(by_title, by_picture), COUNT(*) FROM turns c WHERE built_in IS NULL "
            f"AND COALESCE(by_title, by_picture) IS NOT NULL AND {_one_of(sites)} GROUP BY 1", self._view())})

    # ---------- Reading the websites' lists ----------

    def brands(self) -> list[dict]:
        return [dict(row) for row in self._all("SELECT id, name FROM brands ORDER BY name COLLATE NOCASE")]

    def set_brands(self, brands: list[tuple[int, str]]) -> None:
        with self.lock, self.db:
            self.db.executemany("INSERT OR REPLACE INTO brands VALUES (?, ?)", brands)
            self.db.execute(NAMED_IN_TITLE)
            self.decisions += 1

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
            self.decisions += 1  # cars that were decided about before can be on this list too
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
            self.db.execute(f"{NAMED_IN_TITLE} AND c.id = ?", (number,))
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

    def next_of_car(self, car: int, sites: list[str]) -> dict | None:
        """The next photo of this car to fetch."""
        return self._turn("t.car = :car AND t.thumb = 0 AND t.decision = 'new' AND NOT t.unwanted", sites, car=car)

    def next_unscored(self, sites: list[str], car: int | None = None) -> dict | None:
        """`car`: only its photos, also those that are not in turn."""
        if car:
            return self._turn("t.car = :car AND t.undecided AND NOT t.set_aside AND NOT t.scored", sites, model_in_use=True, car=car)
        return self._turn("t.in_turn AND NOT t.scored", sites, TAKING_TURNS, model_in_use=True)

    def next_to_save(self, sites: list[str]) -> dict | None:
        return _wallpaper(self._one("SELECT w.*, c.site FROM wallpapers w JOIN cars c ON c.id = w.car WHERE w.decision = 'approved' "
                                    f"AND w.file IS NULL AND w.problem IS NULL AND {_one_of(sites)} ORDER BY w.decided LIMIT 1"))

    def _turn(self, condition: str, sites: list[str], order: str = IN_ORDER, model_in_use: bool = False,
              car: int | None = None) -> dict | None:
        return _wallpaper(self._one(
            f"{self._of_brands(TURNS)} SELECT w.*, t.site, t.ask_render, t.ask_photo, t.ask_own FROM turns t JOIN wallpapers w ON w.id = t.id "
            f"JOIN cars c ON c.id = w.car WHERE {condition} AND {_one_of(sites)} {order} LIMIT 1", self._view(model_in_use) | {"car": car}))

    def set_thumbnail(self, wallpaper: int, white: bool) -> None:
        self._update(wallpaper, thumb=1, white=white)

    def next_without_look(self) -> dict | None:
        """Decided wallpapers go first, so that the copies of those are recognised, and not the other way around."""
        return _wallpaper(self._one("SELECT * FROM wallpapers WHERE thumb = 1 AND look IS NULL "
                                    "ORDER BY decision = 'new', id LIMIT 1"))

    def without_middle(self, limit: int) -> list[int]:
        """Some of which it is not known yet where the car is. Those that are still to be decided about go first."""
        return [row["id"] for row in self._all("SELECT id FROM wallpapers WHERE thumb = 1 AND middle IS NULL "
                                               "ORDER BY decision != 'new', id LIMIT ?", (limit,))]

    def set_middles(self, middles: dict[int, str]) -> None:
        with self.lock, self.db:
            self.db.executemany("UPDATE wallpapers SET middle = ? WHERE id = ?", [(middle, number) for number, middle in middles.items()])

    def looks(self) -> dict[int, str]:
        """The fingerprints to compare a new photo with. Copies are left out: they match the one that came first."""
        return {row["id"]: row["look"] for row in self._all(
            "SELECT id, look FROM wallpapers WHERE look IS NOT NULL AND same_as IS NULL")}

    def set_look(self, wallpaper: int, look: str, same_as: int | None = None, have: int | None = None, clear: bool = False) -> None:
        """`clear`: there is no doubt that it is the same photo as that one."""
        with self.lock, self.db:
            self.db.execute("""UPDATE wallpapers SET look = :look, have = :have, duplicate = CASE WHEN decision = 'new' THEN :found END,
                                   same_as = CASE WHEN decision = 'new' THEN
                                       (SELECT COALESCE(first.same_as, first.id) FROM wallpapers first WHERE first.id = :same_as)
                               END WHERE id = :wallpaper""",
                            {"look": look, "same_as": same_as, "have": have, "wallpaper": wallpaper, "found": time.time() if clear else None})
            # its own copies, if it had any, are now copies of the one that came first
            self.db.execute("""UPDATE wallpapers SET same_as = (SELECT same_as FROM wallpapers WHERE id = :wallpaper)
                               WHERE same_as = :wallpaper AND (SELECT same_as FROM wallpapers WHERE id = :wallpaper) IS NOT NULL""",
                            {"wallpaper": wallpaper})

    def no_thumbnail(self, wallpaper: int, for_now: bool = False) -> None:
        self._update(wallpaper, thumb=-2 if for_now else -1)

    def set_answers(self, wallpaper: int, **answers: float) -> None:
        """What the model said: render, is_car or art."""
        self._update(wallpaper, **answers)

    def not_saved(self, wallpaper: int, problem: str) -> None:
        self._update(wallpaper, problem=problem)

    def saved(self, wallpaper: int, file: str, was_there: bool, cut: float | None = None) -> bool:
        """Remember the saved file, and which part of the picture it is. False if the user changed their mind while it was downloading."""
        with self.lock, self.db:
            return self.db.execute("UPDATE wallpapers SET file = ?, was_there = ?, cut = ? WHERE id = ? AND decision = 'approved'",
                                   (file, was_there, cut, wallpaper)).rowcount == 1

    def unframed(self) -> list[dict]:
        """Saved wallpapers of which the user has not seen which part shows. Files that the user had before are left alone."""
        return [_wallpaper(row) for row in self._all(
            "SELECT w.id, w.file, w.sizes, c.site FROM wallpapers w JOIN cars c ON c.id = w.car "
            "WHERE w.decision = 'approved' AND w.file IS NOT NULL AND NOT w.was_there AND NOT w.framed")]

    def set_framed(self, wallpapers: list[int], framed: bool = True) -> None:
        with self.lock, self.db:
            self.db.executemany("UPDATE wallpapers SET framed = ? WHERE id = ?", [(framed, number) for number in wallpapers])

    def retry_saving(self) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE wallpapers SET problem = NULL WHERE decision = 'approved'")

    def _update(self, wallpaper: int, **changes) -> None:
        with self.lock, self.db:
            self.db.execute(f"UPDATE wallpapers SET {', '.join(f'{name} = ?' for name in changes)} WHERE id = ?",
                            (*changes.values(), wallpaper))

    # ---------- Wallpapers that the user already has ----------

    def existing(self) -> dict[str, dict]:
        """What is known about them, by path."""
        return {row["path"]: dict(row) for row in self._all("SELECT * FROM existing")}

    def add_existing(self, path: str, size: int, modified: int, look: str) -> int:
        with self.lock, self.db:
            return self.db.execute("INSERT INTO existing(path, size, modified, look) VALUES (?, ?, ?, ?)", (path, size, modified, look)).lastrowid

    def existing_path(self, number: int) -> str:
        return self._one("SELECT path FROM existing WHERE id = ?", (number,))["path"]

    def forget_existing(self, numbers: list[int]) -> None:
        with self.lock, self.db:
            for sql in ("UPDATE wallpapers SET have = NULL, duplicate = CASE WHEN same_as IS NOT NULL THEN duplicate END WHERE have = ?",
                        "DELETE FROM existing WHERE id = ?"):
                self.db.executemany(sql, [(number,) for number in numbers])

    def set_have(self, wallpaper: int, existing: int, clear: bool = False) -> None:
        with self.lock, self.db:
            self.db.execute("""UPDATE wallpapers SET have = ?, duplicate = COALESCE(duplicate, CASE WHEN decision = 'new' THEN ? END)
                               WHERE id = ?""", (existing, time.time() if clear else None, wallpaper))

    def saved_files(self) -> set[str]:
        return {row["file"] for row in self._all("SELECT file FROM wallpapers WHERE file IS NOT NULL AND NOT was_there")}

    # ---------- What the websites' robots.txt say ----------

    def robots(self, host: str) -> tuple[float, str] | None:
        """When it was read, and its contents."""
        row = self._one("SELECT read, rules FROM robots WHERE host = ?", (host,))
        return row and tuple(row)

    def keep_robots(self, host: str, read: float, rules: str) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO robots VALUES (?, ?, ?)", (host, read, rules))

    # ---------- What the page shows ----------

    def wallpaper(self, wallpaper: int) -> dict | None:
        return _wallpaper(self._one("SELECT * FROM wallpapers WHERE id = ?", (wallpaper,)))

    def cards(self, view: str, limit: int, sites: list[str], model_in_use: bool = False, car: int | None = None,
              only: list[int] = ()) -> list[dict]:
        """`car`: only its photos, also those that are not in turn. `only`: for the framing list, which these are."""
        if view in ("review", "hidden"):
            condition = "t.undecided AND t.set_aside AND NOT t.duplicate" if view == "hidden" else "t.in_turn AND t.scored"
            if car:
                condition = f"t.car = :car AND {condition if view == 'hidden' else 't.undecided AND NOT t.set_aside AND t.scored'}"
            chosen = f"""{self._of_brands(TURNS)}, chosen AS (
                SELECT t.id, t.opened, t.reason, COALESCE(t.by_title, t.by_picture) AS own, {TURN} AS turn
                FROM turns t JOIN cars c ON c.id = t.car WHERE {condition} AND {_one_of(sites)} {TAKING_TURNS} LIMIT :limit)"""
            order = "w.decided IS NOT NULL DESC, chosen.turn, c.site"
        else:
            condition = {"approved": "w.decision = 'approved'", "framing": f"w.decision = 'approved' AND w.id IN ({_numbers(only)})"}.get(
                view, f"(w.decision IN ('rejected', 'skipped') OR {DUPLICATE})")
            order = f"CASE WHEN {DUPLICATE} THEN w.duplicate ELSE w.decided END DESC, w.id"
            chosen = f"""WITH chosen AS (
                SELECT w.id, 0 AS opened, NULL AS own,
                       CASE WHEN {DUPLICATE} THEN CASE WHEN w.same_as IS NOT NULL THEN 'copy' ELSE 'have' END END AS reason
                FROM wallpapers w JOIN cars c ON c.id = w.car WHERE {condition} AND {_one_of(sites)}
                ORDER BY {order} LIMIT :limit)"""
        rows = self._all(f"""{chosen} SELECT w.*, c.title, c.link, c.site, chosen.opened, chosen.reason, chosen.own,
                                 (SELECT decision FROM wallpapers first WHERE first.id = w.same_as) AS copy_of,
                                 (SELECT COUNT(*) FROM wallpapers other WHERE other.car = w.car AND other.id != w.id
                                  AND other.decision = 'new' AND other.thumb >= 0
                                  AND (NOT :only_wide OR has_wide(other.sizes))) AS others
                             FROM chosen JOIN wallpapers w ON w.id = chosen.id JOIN cars c ON c.id = w.car ORDER BY {order}""",
                         self._view(model_in_use) | {"limit": limit, "car": car})
        return [_wallpaper(row) for row in rows]

    def gallery(self, car: int, model_in_use: bool = False) -> dict:
        """How far the undecided photos of one car are: `coming` may still have to be fetched or checked, and `rest` is one of those."""
        return dict(self._one(f"""{self._of_brands(TURNS)} SELECT MAX(opened) AS opened, MAX(site) AS site,
            COUNT(CASE WHEN undecided AND NOT set_aside THEN 1 END) AS here, COUNT(CASE WHEN coming THEN 1 END) AS coming,
            COUNT(CASE WHEN coming AND thumb = 1 AND look IS NULL THEN 1 END) AS unlooked, MIN(CASE WHEN coming THEN id END) AS rest
            FROM (SELECT *, decision = 'new' AND (thumb = 0 AND NOT unwanted OR thumb = 1 AND look IS NULL
                                                  OR undecided AND NOT set_aside AND NOT scored) AS coming
                  FROM turns WHERE car = :car)""", self._view(model_in_use) | {"car": car}))

    def counts(self, model_in_use: bool = False) -> dict[str, dict]:
        """How many wallpapers there are of each kind, for each website."""
        return self._remember("counts", (self.db.total_changes, model_in_use), lambda: self._count(model_in_use))

    def _count(self, model_in_use: bool) -> dict[str, dict]:
        turns = self._all(f"""{self._of_brands(TURNS)} SELECT site,
            COUNT(CASE WHEN in_turn AND scored THEN 1 END) AS review,
            COUNT(CASE WHEN in_turn AND scored AND opened THEN 1 END) AS following,
            COUNT(CASE WHEN thumb = 1 AND look IS NULL AND decision = 'new' THEN 1 END) AS unlooked,
            COUNT(CASE WHEN in_turn AND NOT scored THEN 1 END) AS unscored,
            COUNT(CASE WHEN to_fetch THEN 1 END) AS unseen,
            COUNT(DISTINCT CASE WHEN to_fetch THEN car END) AS unseen_cars,
            COUNT(CASE WHEN aside THEN 1 END) AS hidden,
            COUNT(CASE WHEN undecided AND duplicate THEN 1 END) AS duplicates,
            COUNT(CASE WHEN aside AND reason = 'copy' THEN 1 END) AS copies,
            COUNT(CASE WHEN aside AND reason = 'have' THEN 1 END) AS have,
            COUNT(CASE WHEN aside AND reason = 'shape' THEN 1 END) AS shape,
            COUNT(CASE WHEN aside AND reason = 'white' THEN 1 END) AS white,
            COUNT(CASE WHEN aside AND reason = 'no car' THEN 1 END) AS no_car,
            COUNT(CASE WHEN aside AND reason = 'art' THEN 1 END) AS art,
            COUNT(CASE WHEN aside AND reason = 'render' THEN 1 END) AS renders,
            COUNT(CASE WHEN aside AND reason = 'own' THEN 1 END) AS own,
            COUNT(CASE WHEN thumb = 1 AND (scored OR set_aside OR decision != 'new') THEN 1 END) AS checked
            FROM (SELECT *, undecided AND set_aside AND NOT duplicate AS aside FROM turns) GROUP BY site""", self._view(model_in_use))
        settings = self.settings()
        done = self._remember("done", (self.decisions, settings["brands"], settings["hidden_brands"]), self._count_done)
        duplicates = self._all(f"SELECT c.site, COUNT(*) AS rejected FROM wallpapers w JOIN cars c ON c.id = w.car WHERE {DUPLICATE} GROUP BY c.site")
        counts: dict[str, dict] = {}
        for row in map(dict, turns + done + duplicates):
            total = counts.setdefault(row.pop("site"), dict.fromkeys(COUNTED, 0))
            for name, number in row.items():
                total[name] += number
        return counts

    def _count_done(self) -> list[sqlite3.Row]:
        """The part of the counts that only changes when the user decides, which takes longest in a large library."""
        return self._all("""SELECT c.site, COUNT(CASE WHEN decision = 'approved' THEN 1 END) AS approved,
                                   COUNT(CASE WHEN decision IN ('rejected', 'skipped') THEN 1 END) AS rejected
                            FROM wallpapers w JOIN cars c ON c.id = w.car WHERE decision != 'new' GROUP BY c.site""") + self._all(
            self._of_brands(f"""SELECT c.site, SUM((SELECT COUNT(*) FROM wallpapers w WHERE w.car = c.id AND w.thumb = 1)) AS checked
                                FROM cars c WHERE c.id NOT IN {OPEN} AND {LISTED} GROUP BY c.site"""))

    def statistics(self, least: int) -> dict:
        """How many of the user's decisions were approvals, for each website and for each brand with at least `least` decisions."""
        def rates(source, name):
            return [dict(row) for row in self._all(f"""SELECT {name} AS name, COUNT(*) AS decided, SUM(w.decision = 'approved') AS approved
                FROM wallpapers w {source} WHERE w.decision != 'new' GROUP BY {name}
                ORDER BY 1.0 * SUM(w.decision = 'approved') / COUNT(*) DESC, COUNT(*) DESC, {name}""")]
        brands = rates("JOIN car_brands b ON b.car = w.car JOIN brands ON brands.id = b.brand", "brands.name")
        return {"websites": rates("JOIN cars c ON c.id = w.car", "c.site"),
                "brands": [brand for brand in brands if brand["decided"] >= least],
                "too_few": sum(brand["decided"] < least for brand in brands)}

    def saving(self) -> dict:
        return dict(self._one("""SELECT COUNT(CASE WHEN problem IS NULL THEN 1 END) AS saving,
                                        COUNT(CASE WHEN problem IS NOT NULL THEN 1 END) AS failed
                                 FROM wallpapers WHERE decision = 'approved' AND file IS NULL"""))

    def decide(self, decisions: dict[int, str]) -> list[tuple[str, bool]]:
        """Record decisions. Returns the saved files that are no longer approved, and whether the user had them before."""
        dropped = []
        with self.lock, self.db:
            self.decisions += 1
            for wallpaper, decision in decisions.items():
                now = self.wallpaper(wallpaper)
                if not now or now["decision"] == decision or (now["decision"], decision) == ("approved", "skipped"):
                    continue  # skipping a car never undoes an approval
                if now["file"]:
                    dropped.append((now["file"], bool(now["was_there"])))
                self.db.execute(
                    "UPDATE wallpapers SET decision = ?, decided = ?, file = NULL, problem = NULL, "
                    "cut = CASE WHEN framed THEN cut END WHERE id = ?",
                    (decision, time.time(), wallpaper))
                if decision != "new" and now["same_as"]:
                    self._comes_first(wallpaper, now["same_as"])
        return dropped

    def set_cut(self, wallpaper: int, cut: float | None) -> bool:
        """The user has seen the whole picture, and which part of it to keep. False if it is approved already, because then it may be saved."""
        with self.lock, self.db:
            return bool(self.db.execute("UPDATE wallpapers SET cut = ?, framed = 1 WHERE id = ? AND decision != 'approved'", (cut, wallpaper)).rowcount)

    # ---------- Backup ----------

    def copy_to(self, path: Path) -> None:
        """A copy of everything in one file, without the user's key for Alpha Coders."""
        copy = sqlite3.connect(path, isolation_level=None)
        try:
            with self.lock:
                self.db.backup(copy)
            copy.execute("PRAGMA journal_mode = DELETE")
            copy.execute("DELETE FROM settings WHERE name IN ('alphacoders_key', 'update', 'largest_screen')")
            copy.execute("VACUUM")  # or the key would still be in the unused parts of the file
        finally:
            copy.close()

    def settle_in(self, folder: Callable[[str], str | None], picture: Callable[[str], str | None]) -> None:
        """After a backup was restored: this may be another computer. The functions return where a folder or file is here."""
        settings = self.settings()
        self.change_settings({name: settings[name] and folder(settings[name]) for name in ("folder", "existing")} | {"restored": False})
        with self.lock, self.db:
            for row in self.db.execute("SELECT id, file FROM wallpapers WHERE file IS NOT NULL").fetchall():
                here = picture(row["file"])
                if here != row["file"]:  # without a file, an approved wallpaper is downloaded again
                    self.db.execute("UPDATE wallpapers SET file = ?, was_there = was_there AND ? WHERE id = ?", (here, bool(here), row["id"]))

    def _comes_first(self, copy: int, first: int) -> None:
        """The user decided about a copy. If the first one is still undecided, it must not be asked about as well."""
        if self.wallpaper(first)["decision"] == "new":
            self.db.execute("""UPDATE wallpapers SET same_as = ?1, duplicate = COALESCE(duplicate, (SELECT duplicate FROM wallpapers WHERE id = ?1))
                               WHERE same_as = ?2 AND id != ?1 OR id = ?2""", (copy, first))
            self.db.execute("UPDATE wallpapers SET same_as = NULL, duplicate = NULL WHERE id = ?", (copy,))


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
        if version < 2:  # it only knew wsupercars, and used the site's own numbers for the cars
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
        if version < 3:  # there was one brand at a time, and only wsupercars said which brand a car is
            db.execute("ALTER TABLE wallpapers ADD COLUMN have INTEGER")
            brand = db.execute("SELECT value FROM settings WHERE name = 'brand' AND value != '0'").fetchone()
            if brand:
                db.execute("INSERT OR REPLACE INTO settings VALUES ('brands', ?)", (f"[{brand[0]}]",))
            db.execute("DELETE FROM settings WHERE name = 'brand'")
            db.execute(NAMED_IN_TITLE)
        if version < 4:
            db.execute("ALTER TABLE wallpapers ADD COLUMN cut REAL")
        if version < 5:
            db.execute("ALTER TABLE wallpapers ADD COLUMN middle TEXT")
            db.execute("ALTER TABLE wallpapers ADD COLUMN framed INTEGER NOT NULL DEFAULT 0")
            db.execute("UPDATE wallpapers SET framed = 1 WHERE cut IS NOT NULL")
        # version 6 recognises more copies and rejects the clear ones, so those that are still to be decided about are compared again
        db.execute("ALTER TABLE wallpapers ADD COLUMN duplicate REAL")
        db.execute("UPDATE wallpapers SET look = NULL, same_as = NULL WHERE decision = 'new' AND have IS NULL")
        db.execute(f"PRAGMA user_version = {VERSION}")


def drawn(car: int, lift: float | None) -> float:
    """A car's place in a draw where a lift of 2 means twice the chance to come early. The highest comes first.

    So the likeliest come first most of the time, but not all of one brand in a row, and the others still turn up.
    It is always the same for a car as long as its lift is, so the order does not jump around.
    """
    luck = (car * 2654435761 % 2**32 + 0.5) / 2**32
    return luck ** (1 / (lift or 1.0))


@functools.lru_cache(maxsize=50_000)
def has_wide(sizes: str) -> bool:
    """Whether the website has this photo in 16:9."""
    return any(is_wide(size) for size in json.loads(sizes))


@functools.lru_cache(maxsize=50_000)
def has_words(title: str, words: str) -> bool:
    """Whether the title has one of these words, which commas separate. Only whole words count: GT is not in Lightning."""
    title = title.casefold()
    return any(re.search(rf"(?<!\w){re.escape(word.strip())}(?!\w)", title) for word in words.casefold().split(",") if word.strip())


# Other websites do not say which brand a car is, but most of their titles do
NAMED_IN_TITLE = f"""INSERT OR IGNORE INTO car_brands SELECT brands.id, c.id FROM cars c JOIN brands
                     WHERE c.site != '{WSupercars.name}' AND has_words(c.title, brands.name)"""


def _numbers(values: list[int]) -> str:
    return ", ".join(str(int(value)) for value in values)


def _one_of(sites: list[str]) -> str:
    """A condition for the websites to look at. Their names come from the app's own list, never from the page."""
    return f"c.site IN ({', '.join(repr(site) for site in sites)})"


def _wallpaper(row: sqlite3.Row | None) -> dict | None:
    return row and dict(row) | {"sizes": json.loads(row["sizes"])}
