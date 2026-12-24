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
    decision TEXT NOT NULL DEFAULT 'new',   -- new, approved, rejected
    decided REAL,
    file TEXT,                              -- where the approved wallpaper was saved
    was_there INTEGER NOT NULL DEFAULT 0,   -- 1 if the user already had that file, so it is not the app's to delete
    problem TEXT                            -- why it could not be saved
);
CREATE UNIQUE INDEX IF NOT EXISTS wallpapers_by_photo ON wallpapers(photo);
CREATE INDEX IF NOT EXISTS wallpapers_by_car ON wallpapers(car);
CREATE INDEX IF NOT EXISTS wallpapers_by_decision ON wallpapers(decision, decided);
"""

# The wallpapers of the chosen brand, as far as its list has been read, newest car first
IN_BRAND = """
    FROM wallpapers w
    JOIN cars c ON c.id = w.car
    JOIN car_brands b ON b.car = w.car AND b.brand = :brand
    JOIN progress p ON p.brand = :brand AND c.date >= p.oldest
"""
NEWEST_FIRST = " ORDER BY c.date DESC, c.id DESC, w.position"
HIDDEN = "(w.same_as IS NOT NULL OR (:hide_white AND w.white) OR (:hide_renders AND COALESCE(w.render, 0) >= :threshold))"
UNDECIDED = "w.decision = 'new' AND w.thumb = 1 AND w.look IS NOT NULL"
# While the model is in use, a wallpaper waits for its score before it is shown
READY = f"{UNDECIDED} AND NOT {HIDDEN} AND (NOT :model_in_use OR w.render IS NOT NULL)"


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

    def next_without_thumbnail(self) -> dict | None:
        return self._work(f"{IN_BRAND} WHERE w.thumb = 0 AND w.decision = 'new'", NEWEST_FIRST)

    def next_unscored(self) -> dict | None:
        return self._work(f"{IN_BRAND} WHERE {UNDECIDED} AND w.render IS NULL AND NOT {HIDDEN}", NEWEST_FIRST)

    def next_to_save(self) -> dict | None:
        return self._work("FROM wallpapers w WHERE w.decision = 'approved' AND w.file IS NULL AND w.problem IS NULL",
                          " ORDER BY w.decided")

    def _work(self, source: str, order: str) -> dict | None:
        return _wallpaper(self._one(f"SELECT w.* {source}{order} LIMIT 1", self._view()))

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
            source = f"{IN_BRAND} WHERE " + (READY if view == "review" else f"{UNDECIDED} AND {HIDDEN}") + NEWEST_FIRST
        else:
            source = "FROM wallpapers w JOIN cars c ON c.id = w.car WHERE w.decision = :decision ORDER BY w.decided DESC, w.id"
        rows = self._all(f"""SELECT w.*, c.title, c.link,
                                    (SELECT decision FROM wallpapers first WHERE first.id = w.same_as) AS copy_of {source} LIMIT :limit""",
                         self._view(model_in_use) | {"decision": view, "limit": limit})
        return [_wallpaper(row) for row in rows]

    def counts(self, model_in_use: bool = False) -> dict:
        view = self._view(model_in_use)
        here = self._one(f"""SELECT COUNT(CASE WHEN {READY} THEN 1 END) AS review,
                                    COUNT(CASE WHEN {UNDECIDED} AND {HIDDEN} THEN 1 END) AS hidden,
                                    COUNT(CASE WHEN {UNDECIDED} AND w.same_as IS NULL AND :hide_white AND w.white THEN 1 END) AS white,
                                    COUNT(CASE WHEN {UNDECIDED} AND w.same_as IS NOT NULL THEN 1 END) AS copies,
                                    COUNT(CASE WHEN w.thumb = 1 THEN 1 END) AS checked,
                                    COUNT(CASE WHEN w.thumb = 0 AND w.decision = 'new' THEN 1 END) AS unseen,
                                    COUNT(CASE WHEN {UNDECIDED} AND NOT {HIDDEN} THEN 1 END) AS showable {IN_BRAND}""", view)
        total = self._one("""SELECT COUNT(CASE WHEN decision = 'approved' THEN 1 END) AS approved,
                                    COUNT(CASE WHEN decision = 'rejected' THEN 1 END) AS rejected,
                                    COUNT(CASE WHEN decision = 'approved' AND file IS NULL AND problem IS NULL THEN 1 END) AS saving,
                                    COUNT(CASE WHEN decision = 'approved' AND problem IS NOT NULL THEN 1 END) AS failed
                             FROM wallpapers""")
        counts = dict(here) | dict(total)
        counts["unscored"] = counts.pop("showable") - counts["review"]
        counts["checked"] -= counts["unscored"]
        counts["renders"] = counts["hidden"] - counts["white"] - counts["copies"]
        return counts

    def decide(self, decisions: dict[int, str]) -> list[tuple[str, bool]]:
        """Record decisions. Returns the saved files that are no longer approved, and whether the user had them before."""
        dropped = []
        with self.lock, self.db:
            for wallpaper, decision in decisions.items():
                now = self.wallpaper(wallpaper)
                if not now or now["decision"] == decision:
                    continue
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
