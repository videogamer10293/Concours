"""What the app remembers: cars, wallpapers, the user's decisions and settings (one SQLite file)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from .render_check import THRESHOLD
from .wsupercars import Car, photo_id

ALL_BRANDS = 0
DEFAULTS = {"brand": ALL_BRANDS, "folder": None, "screen": None, "hide_white": True, "hide_renders": False,
            "highest": False}

VERSION = 1  # of the tables below
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS brands(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cars(id INTEGER PRIMARY KEY, date TEXT NOT NULL, title TEXT NOT NULL, link TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS car_brands(brand INTEGER, car INTEGER, PRIMARY KEY(brand, car)) WITHOUT ROWID;
-- How far each brand's list has been read. Everything between oldest and newest is known.
CREATE TABLE IF NOT EXISTS progress(
    brand INTEGER PRIMARY KEY, newest TEXT NOT NULL, oldest TEXT NOT NULL,
    finished INTEGER NOT NULL, checked REAL NOT NULL
);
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
    render REAL,                            -- the optional model's score, empty until it has looked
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
    WITH here AS (
        SELECT w.id, w.car, w.position, w.decision, w.decided, w.thumb, w.same_as, w.white, c.date,
               w.decision = 'new' AND w.thumb = 1 AND w.look IS NOT NULL AS undecided,
               w.same_as IS NOT NULL OR (:hide_white AND w.white)
                   OR (:hide_renders AND COALESCE(w.render, 0) >= :threshold) AS set_aside,
               NOT :model_in_use OR w.render IS NOT NULL AS scored  -- while the model is in use, photos wait for their score
        FROM wallpapers w
        JOIN cars c ON c.id = w.car
        JOIN car_brands b ON b.car = w.car AND b.brand = :brand
        JOIN progress p ON p.brand = :brand AND c.date >= p.oldest  -- as far as the list has been read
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


class Library:
    def __init__(self, path: Path | str):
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
        return {name: settings[name] for name in ("brand", "hide_white", "hide_renders")} | {
            "threshold": THRESHOLD, "model_in_use": model_in_use}

    # ---------- Reading the site's lists ----------

    def brands(self) -> list[dict]:
        return [dict(row) for row in self._all("SELECT id, name FROM brands ORDER BY name COLLATE NOCASE")]

    def set_brands(self, brands: list[tuple[int, str]]) -> None:
        with self.lock, self.db:
            self.db.executemany("INSERT OR REPLACE INTO brands VALUES (?, ?)", brands)

    def progress(self, brand: int) -> sqlite3.Row | None:
        return self._one("SELECT * FROM progress WHERE brand = ?", (brand,))

    def cars_on(self, brand: int, date: str) -> list[int]:
        return [row["id"] for row in self._all(
            "SELECT c.id FROM cars c JOIN car_brands b ON b.car = c.id AND b.brand = ? WHERE c.date = ?", (brand, date))]

    def add_cars(self, brand: int, cars: list[Car], finished: bool = False, caught_up: bool = False) -> None:
        """Store one page of a brand's list. `finished`: no older cars. `caught_up`: no newer ones."""
        with self.lock, self.db:
            for car in cars:
                self.db.execute("INSERT OR IGNORE INTO cars VALUES (?, ?, ?, ?)", (car.id, car.date, car.title, car.link))
                self.db.executemany("INSERT OR IGNORE INTO car_brands VALUES (?, ?)",
                                    [(b, car.id) for b in {ALL_BRANDS, brand, *car.brands}])
                self.db.executemany(
                    "INSERT OR IGNORE INTO wallpapers(photo, car, position, thumb_url, sizes) VALUES (?, ?, ?, ?, ?)",
                    [(photo, car.id, n, thumb, json.dumps(sizes)) for n, (photo, thumb, sizes) in enumerate(car.wallpapers)])
            before = self.progress(brand)
            dates = [car.date for car in cars] + ([before["newest"], before["oldest"]] if before else [])
            self.db.execute("INSERT OR REPLACE INTO progress VALUES (?, ?, ?, ?, ?)", (
                brand, max(dates, default=""), min(dates, default=""),
                finished or bool(before and before["finished"]),
                time.time() if caught_up or not before else before["checked"]))

    # ---------- Work for the background loop ----------

    def next_without_thumbnail(self, opened: bool = False) -> dict | None:
        """`opened`: only the other photos of a car that the user is deciding about."""
        return self._turn("t.to_fetch AND t.opened" if opened else "t.to_fetch")

    def next_unscored(self) -> dict | None:
        return self._turn("t.in_turn AND NOT t.scored", model_in_use=True)

    def next_to_save(self) -> dict | None:
        return _wallpaper(self._one("SELECT * FROM wallpapers WHERE decision = 'approved' AND file IS NULL "
                                    "AND problem IS NULL ORDER BY decided LIMIT 1"))

    def _turn(self, condition: str, model_in_use: bool = False) -> dict | None:
        return _wallpaper(self._one(
            f"{TURNS} SELECT w.* FROM wallpapers w WHERE w.id = (SELECT t.id FROM turns t WHERE {condition} {IN_ORDER} LIMIT 1)",
            self._view(model_in_use)))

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

    def set_render(self, wallpaper: int, score: float) -> None:
        self._update(wallpaper, render=score)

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

    def cards(self, view: str, limit: int, model_in_use: bool = False) -> list[dict]:
        if view in ("review", "hidden"):
            condition = "t.in_turn AND t.scored" if view == "review" else "t.undecided AND t.set_aside AND NOT t.skipped"
            source, order = f"turns t JOIN wallpapers w ON w.id = t.id JOIN cars c ON c.id = w.car WHERE {condition}", IN_ORDER
        else:
            decisions = "('approved')" if view == "approved" else "('rejected', 'skipped')"
            source = f"wallpapers w JOIN cars c ON c.id = w.car WHERE w.decision IN {decisions}"
            order = " ORDER BY w.decided DESC, w.id"
        opened = "t.opened" if view in ("review", "hidden") else "0"
        rows = self._all(f"""{TURNS} SELECT w.*, c.title, c.link, {opened} AS opened,
                                 (SELECT decision FROM wallpapers first WHERE first.id = w.same_as) AS copy_of,
                                 (SELECT COUNT(*) FROM wallpapers other WHERE other.car = w.car AND other.id != w.id
                                  AND other.decision = 'new' AND other.thumb >= 0) AS others
                             FROM {source} {order} LIMIT :limit""", self._view(model_in_use) | {"limit": limit})
        return [_wallpaper(row) for row in rows]

    def counts(self, model_in_use: bool = False) -> dict:
        here = self._one(f"""{TURNS} SELECT
            COUNT(CASE WHEN in_turn AND scored THEN 1 END) AS review,
            COUNT(CASE WHEN in_turn AND scored AND opened THEN 1 END) AS following,
            COUNT(CASE WHEN in_turn AND NOT scored THEN 1 END) AS unscored,
            COUNT(CASE WHEN to_fetch THEN 1 END) AS unseen,
            COUNT(CASE WHEN aside THEN 1 END) AS hidden,
            COUNT(CASE WHEN aside AND same_as IS NOT NULL THEN 1 END) AS copies,
            COUNT(CASE WHEN aside AND same_as IS NULL AND :hide_white AND white THEN 1 END) AS white,
            COUNT(CASE WHEN thumb = 1 AND (scored OR set_aside OR decision != 'new') THEN 1 END) AS checked
            FROM (SELECT *, undecided AND set_aside AND NOT skipped AS aside FROM turns)""", self._view(model_in_use))
        total = self._one("""SELECT COUNT(CASE WHEN decision = 'approved' THEN 1 END) AS approved,
                                    COUNT(CASE WHEN decision IN ('rejected', 'skipped') THEN 1 END) AS rejected,
                                    COUNT(CASE WHEN decision = 'approved' AND file IS NULL AND problem IS NULL THEN 1 END) AS saving,
                                    COUNT(CASE WHEN decision = 'approved' AND problem IS NOT NULL THEN 1 END) AS failed
                             FROM wallpapers""")
        counts = dict(here) | dict(total)
        counts["renders"] = counts["hidden"] - counts["white"] - counts["copies"]
        return counts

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
    if not old or db.execute("PRAGMA user_version").fetchone()[0] >= VERSION:
        return
    copy = sqlite3.connect(path.with_name(f"{path.stem}-before-upgrade.db"))
    try:
        db.backup(copy)
    finally:
        copy.close()
    with db:
        db.execute("BEGIN")
        for column in ("photo TEXT", "look TEXT", "same_as INTEGER"):
            db.execute(f"ALTER TABLE wallpapers ADD COLUMN {column}")
        db.executemany("UPDATE wallpapers SET photo = ? WHERE id = ?", [
            (photo_id(row["thumb_url"]), row["id"]) for row in db.execute("SELECT id, thumb_url FROM wallpapers").fetchall()])
        db.execute(f"PRAGMA user_version = {VERSION}")


def _wallpaper(row: sqlite3.Row | None) -> dict | None:
    return row and dict(row) | {"sizes": json.loads(row["sizes"])}
