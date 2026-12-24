"""The app itself: loads wallpapers a little ahead of the user and saves what they approve."""

from __future__ import annotations

import io
import re
import threading
import time
import traceback
from collections import Counter, deque
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PIL import Image

from . import __version__, looks
from .filters import is_very_white
from .library import ALL_BRANDS, Library
from .render_check import ModelError, RenderCheck
from .wsupercars import CARS_PER_PAGE, DAY, NotFound, Site, SiteError, best_first, sharpness

BATCH = 24                     # wallpapers on one page
AHEAD = 60                     # the most to have ready. Fewer are enough for someone who decides slowly: one page, and
PACE = 60                      # as many more as were decided in this many seconds
FOLLOWING = 8                  # how many more photos of the cars that the user opened to have ready at least
UNATTENDED = 200               # requests to make for the review page before the user does something again
NEW_CARS_AFTER = 12 * 60 * 60  # seconds before looking for new cars in a list again
BRANDS_AFTER = 30 * DAY
TRIES = 3
VIEWS = ("review", "hidden", "approved", "rejected")
DECISIONS = ("new", "approved", "rejected", "skipped")
COPIES = {"approved": "Same photo as one you approved", "rejected": "Same photo as one you rejected",
          "skipped": "Same photo as one you rejected",
          "new": "Same photo as another one"}


class Picker:
    def __init__(self, data: Path, site: Site, render_check: RenderCheck, default_folder: Path,
                 home: Path | None = None):
        """`home` is the app's folder, if it may be moved. Folders and files inside it are remembered from there."""
        self.home = home
        self.thumbs = data / "thumbs"
        self.thumbs.mkdir(parents=True, exist_ok=True)
        self.library = Library(data / "library.db")
        self.looks = {wallpaper: looks.from_text(look) for wallpaper, look in self.library.looks().items()}
        self.site = site
        self.render_check = render_check
        self.default_folder = default_folder
        self.loaded = 0            # requests made for the review page since the user last did something
        self.decided: deque[float] = deque(maxlen=AHEAD)  # when the last decisions were made
        self.failures = Counter()  # failed tries per wallpaper since the app started
        self.problem: str | None = None
        self.stopping = False
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._use_model(self.library.settings()["hide_renders"])
        self.thread.start()

    def stop(self) -> None:
        self.stopping = True
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join(5)
        self.render_check.stop()
        if not self.thread.is_alive():
            self.library.close()

    # ---------- What the page can ask for ----------

    @property
    def folder(self) -> Path:
        folder = self.library.settings()["folder"]
        return self._find(folder) if folder else self.default_folder

    def _find(self, path: str) -> Path:
        return self.home / path if self.home else Path(path)  # a full path stays as it is

    def _remember(self, path: Path) -> str:
        inside = self.home and path.is_relative_to(self.home)
        return str(path.relative_to(self.home) if inside else path)

    @property
    def screen(self) -> tuple[int, int]:
        width, height = self.library.settings()["screen"] or (1920, 1080)
        return width, height

    @property
    def ahead(self) -> int:
        """How many wallpapers to have ready: more for someone who decides quickly."""
        since = time.monotonic() - PACE
        return min(AHEAD, BATCH + sum(moment > since for moment in list(self.decided)))

    @property
    def model_in_use(self) -> bool:
        return self.library.settings()["hide_renders"] and self.render_check.state in ("starting", "on")

    def state(self) -> dict:
        counts = self.library.counts(self.model_in_use)
        filtering = self._filtering(counts)
        return {
            "counts": counts,
            "brands": self.library.brands(),
            "settings": self.library.settings() | {"folder": str(self.folder)},
            "filtering": filtering,
            "loading": "ready" if counts["review"] >= BATCH else filtering,
            "trouble": self.site.trouble if self.site.rest_left() else self.problem,
            "model": {"state": self.render_check.state, "detail": self.render_check.detail},
            "batch": BATCH,
            "ahead": self.ahead,
            "unattended": UNATTENDED,
            "version": __version__,
            "own_folder": self.home and str(self.home / "Wallpapers"),  # offered in Settings
        }

    def _filtering(self, counts: dict) -> str:
        """What loading and filtering are doing: working, or why not."""
        if counts["review"] >= self.ahead:
            return "resting"
        progress = self.library.progress(self.library.settings()["brand"])
        if progress and progress["finished"] and not counts["unseen"] and not counts["unscored"]:
            return "finished"
        return "paused" if self.loaded >= UNATTENDED and not counts["unscored"] else "working"

    def cards(self, view: str, limit: int) -> list[dict]:
        screen, settings = self.screen, self.library.settings()
        cards = []
        for w in self.library.cards(view, limit, self.model_in_use):
            size = _saved_size(w) or best_first(w["sizes"], screen, settings["highest"])[0]
            reason = None
            if view == "hidden":
                reason = (COPIES[w["copy_of"]] if w["same_as"] else
                          "White background" if w["white"] and settings["hide_white"] else "Looks like a render")
            cards.append({
                "id": w["id"], "title": w["title"], "link": w["link"], "decision": w["decision"], "reason": reason,
                "car": w["car"], "opened": bool(w["opened"]), "others": w["others"],
                "size": size, "small": sharpness(size, screen) < 1, "saved": bool(w["file"]), "problem": w["problem"],
            })
        return cards

    def thumbnail(self, wallpaper: int) -> bytes:
        return self._thumbnail_file(wallpaper).read_bytes()

    def decide(self, decisions: dict[int, str]) -> list[str]:
        """Record decisions and delete files that are no longer approved. Returns messages about files that stay."""
        messages = []
        self.decided.extend(time.monotonic() for decision in decisions.values() if decision != "new")
        for file, was_there in self.library.decide(decisions):
            if was_there:
                messages.append(f"{self._find(file)} was already in the folder before you approved it, so it was not deleted.")
                continue
            try:
                self._find(file).unlink(missing_ok=True)
            except OSError:
                messages.append(f"{self._find(file)} could not be deleted. Is it open in another program?")
        self.carry_on()
        return messages

    def change_settings(self, changes: dict) -> None:
        """Check and store settings. Raises ValueError with a message for the user."""
        for name, value in changes.items():
            if name in ("hide_white", "hide_renders", "highest"):
                valid = isinstance(value, bool)
            elif name == "brand":
                valid = value == ALL_BRANDS or any(value == brand["id"] for brand in self.library.brands())
            elif name == "screen":
                valid = (isinstance(value, list) and len(value) == 2
                         and all(type(side) is int and 300 <= side <= 20000 for side in value))
            elif name == "folder":
                valid = isinstance(value, str) and Path(value).is_absolute()
            else:
                valid = False
            if not valid:
                raise ValueError({"folder": "Enter the full path of a folder.",
                                  "screen": "Enter the width and height of your screen in pixels."}.get(name, "Unknown setting."))
        if "folder" in changes:
            try:
                Path(changes["folder"]).mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise ValueError(f"That folder cannot be used: {error.strerror}.") from error
            folder = Path(changes["folder"])
            changes["folder"] = None if folder == self.default_folder else self._remember(folder)
        self.library.change_settings(changes)
        if "hide_renders" in changes:
            self._use_model(changes["hide_renders"])
        self.carry_on()

    def retry_saving(self) -> None:
        self.failures.clear()
        self.library.retry_saving()
        self.carry_on()

    def carry_on(self) -> None:
        """The user did something, so loading ahead may continue."""
        self.loaded = 0
        self.wake.set()

    def _use_model(self, wanted: bool) -> None:
        if wanted:
            self.render_check.start()
            if self.render_check.state == "missing":
                self.library.change_settings({"hide_renders": False})
        else:
            self.render_check.stop()

    # ---------- The background loop ----------

    def _run(self) -> None:
        while not self.stopping:
            busy = False
            try:
                busy = self.step()
                self.problem = None
            except (SiteError, ModelError):
                pass  # the site and the model keep their own message for the page
            except Exception as error:  # keep the app alive, but do not hide what happened
                traceback.print_exc()
                self.problem = f"Something went wrong: {error}"
            if not busy:
                self.wake.wait(self._nap())
                self.wake.clear()

    def _nap(self) -> float | None:
        """Seconds until there may be something to do. None: until the user does something."""
        if self.render_check.state == "starting":
            return 0.5
        return self.site.rest_left() or (5 if self.problem else None)

    def step(self) -> bool:
        """Do the next useful thing, at most one request to the site. False if there is nothing to do."""
        if self._recognise_one() or self._score_one():
            return True
        brand = self.library.settings()["brand"]
        if self._refresh_lists(brand):
            return True
        counts = self.library.counts(self.model_in_use)
        ready = counts["review"] + counts["unscored"]
        return ((counts["following"] < FOLLOWING and self._load(brand, opened=True)) or (ready < BATCH and self._load(brand))
                or self._save_one() or (ready < self.ahead and self._load(brand)))

    def _recognise_one(self) -> bool:
        """Take the fingerprint of a new thumbnail, and look for the same photo among all earlier ones."""
        wallpaper = self.library.next_without_look()
        if not wallpaper:
            return False
        number = wallpaper["id"]
        picture = self._thumbnail_picture(number)
        look = looks.fingerprint(picture) if picture else []
        same = next((other for other, known in self.looks.items() if other != number and look and known
                     and looks.could_match(look, known) and (first := self._thumbnail_picture(other))
                     and looks.is_same(picture, look, first, known)), None)
        self.library.set_look(number, looks.to_text(look), same)
        if same is None:
            self.looks[number] = look
        return True

    def _score_one(self) -> bool:
        if not self.model_in_use or self.render_check.refresh() != "on":
            return False
        wallpaper = self.library.next_unscored()
        if not wallpaper:
            return False
        self.library.set_render(wallpaper["id"], self.render_check.score(self.thumbnail(wallpaper["id"])))
        return True

    def _refresh_lists(self, brand: int) -> bool:
        """Now and then, look for new brands and for new cars at the top of the list."""
        if time.time() - self.library.settings().get("brands_read", 0) > BRANDS_AFTER:
            self.library.set_brands(self.site.brands())
            self.library.change_settings({"brands_read": time.time()})
            return True
        progress = self.library.progress(brand)
        if not progress or not progress["newest"] or time.time() - progress["checked"] < NEW_CARS_AFTER:
            return False
        cars = self.site.cars(brand, newer_than=progress["newest"],
                              seen=self.library.cars_on(brand, progress["newest"]))
        self.library.add_cars(brand, cars, caught_up=len(cars) < CARS_PER_PAGE)
        return True

    def _load(self, brand: int, opened: bool = False) -> bool:
        """One request for the review page: a missing thumbnail, or else the next cars on the list.

        `opened`: only a thumbnail, and only of a car that the user is deciding about.
        """
        if self.loaded >= UNATTENDED:
            return False
        wallpaper = self.library.next_without_thumbnail(opened)
        if wallpaper:
            self._fetch_thumbnail(wallpaper)
        elif opened:
            return False
        else:
            progress = self.library.progress(brand)
            if progress and progress["finished"]:
                return False
            oldest = progress and progress["oldest"]
            cars = self.site.cars(brand, older_than=oldest, seen=oldest and self.library.cars_on(brand, oldest))
            self.library.add_cars(brand, cars, finished=len(cars) < CARS_PER_PAGE)
        self.loaded += 1
        return True

    def _fetch_thumbnail(self, wallpaper: dict) -> None:
        """Fetch the thumbnail once. The same copy is used for the filters and on the page."""
        try:
            data = self.site.thumbnail(wallpaper["thumb_url"])
        except NotFound:
            return self.library.no_thumbnail(wallpaper["id"])
        except SiteError:
            if self._failed_too_often(wallpaper["id"]):
                self.library.no_thumbnail(wallpaper["id"], for_now=True)
            raise
        picture = _open(data)
        if not picture:
            return self.library.no_thumbnail(wallpaper["id"])
        self._thumbnail_file(wallpaper["id"]).write_bytes(data)
        self.library.set_thumbnail(wallpaper["id"], white=is_very_white(picture))

    def _save_one(self) -> bool:
        """Download one approved wallpaper, in the best size for the user's screen or the highest there is."""
        wallpaper = self.library.next_to_save()
        if not wallpaper:
            return False
        for size in best_first(wallpaper["sizes"], self.screen, self.library.settings()["highest"]):
            address = wallpaper["sizes"][size]
            try:
                data = self.site.picture(address)
            except NotFound:
                continue
            except SiteError as error:
                if self._failed_too_often(wallpaper["id"]):
                    self.library.not_saved(wallpaper["id"], str(error))
                raise
            if not _open(data):
                continue
            try:
                file, was_there = _write(self.folder, _file_name(address), data)
            except OSError as error:
                self.library.not_saved(wallpaper["id"], f"Could not write to {self.folder}: {error.strerror}.")
                return True
            if not self.library.saved(wallpaper["id"], self._remember(file), was_there) and not was_there:
                file.unlink()
            return True
        self.library.not_saved(wallpaper["id"], "wsupercars.com no longer has this wallpaper.")
        return True

    def _failed_too_often(self, wallpaper: int) -> bool:
        self.failures[wallpaper] += 1
        return self.failures[wallpaper] >= TRIES

    def _thumbnail_picture(self, wallpaper: int) -> Image.Image | None:
        try:
            return _open(self._thumbnail_file(wallpaper).read_bytes())
        except OSError:
            return None

    def _thumbnail_file(self, wallpaper: int) -> Path:
        return self.thumbs / f"{int(wallpaper)}.jpg"


def _open(data: bytes) -> Image.Image | None:
    """The decoded picture, or None if this is not a complete picture."""
    try:
        picture = Image.open(io.BytesIO(data))
        picture.load()
        return picture
    except (OSError, SyntaxError, Image.DecompressionBombError):
        return None


def _saved_size(wallpaper: dict) -> str | None:
    """The size that was really saved, which the settings may no longer choose. Each size has its own file name."""
    if not wallpaper["file"]:
        return None
    saved = re.sub(r"(?<=\d{4})-\d+$", "", Path(wallpaper["file"]).stem)  # without the number of a second copy
    return next((size for size, address in wallpaper["sizes"].items() if Path(_file_name(address)).stem == saved), None)


def _file_name(address: str) -> str:
    """The site's own file name, without anything that could lead outside the folder."""
    name = unquote(urlsplit(address).path).replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^\w.()+ -]", "_", name).strip(". ")
    return name if name.lower().endswith((".jpg", ".jpeg", ".png")) else f"{name or 'wallpaper'}.jpg"


def _write(folder: Path, name: str, data: bytes) -> tuple[Path, bool]:
    """Write the file under a free name, unless the very same file is already there (then the second value is True)."""
    folder.mkdir(parents=True, exist_ok=True)
    target, number = folder / name, 2
    while target.exists():
        if target.read_bytes() == data:
            return target, True
        target = folder / f"{Path(name).stem}-{number}{Path(name).suffix}"
        number += 1
    part = target.with_name(target.name + ".part")  # a half-written file never looks like a wallpaper
    part.write_bytes(data)
    part.replace(target)
    return target, False
