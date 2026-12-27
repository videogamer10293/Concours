"""The app itself: loads wallpapers a little ahead of the user and saves what they approve."""

from __future__ import annotations

import io
import os
import re
import threading
import time
import traceback
from collections import Counter, deque
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlsplit

from PIL import Image

from . import __version__, backup, looks, slideshow, updates
from .cars import Cars
from .filters import is_very_white
from .library import ALL_BRANDS, COUNTED, FOUND, Library
from .model import ART, CAR, OWN, RENDER, THRESHOLD, Model, ModelError
from .model_setup import ModelSetup
from .pictures import IN_FOLDERS, open_picture
from .site import DAY, NotFound, Site, SiteError
from .sizes import USUAL_CUT, best_first, cut_around, part_for, sharpness
from .wsupercars import WSupercars

BATCH = 24                     # wallpapers on one page
AHEAD = 60                     # the most to have ready. Fewer are enough for someone who decides slowly: one page, and
PACE = 60                      # as many more as were decided in this many seconds
MOST_IN_GALLERY = 1000         # photos of one car for the page
FIRST_FEW = 4                  # photos to have ready of the car in the middle of the full-screen view, and of the next few cars
NEXT_FEW = 10                  # and then of the very next ones, because a long gallery is decided on faster than it loads
VERY_NEXT = 2
WATCHED_AHEAD = 16             # and once the user decides about it. That is enough for as long as a slow list takes
WATCHED = 5                    # seconds after which the app takes it that nobody looks at that car any more
FOLLOWING = 8                  # how many more photos of the cars that the user opened to have ready at least
UNATTENDED = 200               # requests to make for the review page before the user does something again
NEW_CARS_AFTER = 12 * 60 * 60  # seconds before looking for new cars in a list again
BRANDS_AFTER = 30 * DAY
TO_CHOOSE_FROM = 60            # cars to know of on each website, so that the likeliest can come first
UPDATES_AFTER = 3 * 60 * 60    # seconds before looking for a new version of the app again, while it stays open...
UPDATES_RETRY = 60 * 60        # ...or if there was no answer
TRIES = 3
MISSING = 5                    # previews in a row that a website no longer has. Then it has changed, and they are not given up
VIEWS = ("review", "hidden", "approved", "framing", "rejected")
DECISIONS = ("new", "approved", "rejected", "skipped")
MOST_FILTERS = 20              # of the user's own
FEWEST_DECISIONS = 10          # for a brand to be in the statistics. With fewer, its share says little
MOST_EXISTING = 20_000         # pictures to look through in the user's folders, in case they choose a whole drive
SMALLEST_EXISTING = 800        # pixels wide. Smaller ones are no wallpapers
IN_THE_CLOUD = 0x401000         # how Windows marks files that OneDrive would have to download first
PICTURES = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
COPIES = {"approved": "Same photo as one you approved", "rejected": "Same photo as one you rejected",
          "skipped": "Same photo as one you rejected",
          "new": "Same photo as another one"}
CUT = re.compile(r"-cut(-\d+)?$")  # how the name of a saved part ends, before .jpg
REASONS = {"have": "You already have this one", "white": "White background", "no car": "No real car", "shape": "Not 16:9", "art": "Looks like art",
           "render": "Looks like a render"}


class Picker:
    def __init__(self, data: Path, sites: list[Site], model: Model, default_folder: Path, home: Path | None = None,
                 runtime: Path | None = None, screens: Callable[[], list[tuple[int, int]]] = list,
                 updater: updates.Updater | None = None, cars: Cars | None = None):
        """`home` is the app's folder, if it may be moved. Folders and files inside it are remembered from there.
        `screens` finds the resolutions of this computer's screens, if it can. `updater` is for new versions of the app.
        `cars` finds the car in a picture. Without it, the user or Windows chooses which part shows."""
        self.home, self.data, self.updater, self.cars = home, data, updater, cars
        self.thumbs = data / "thumbs"
        self.originals = data / "originals"  # whole pictures of which the user has not yet seen which part was saved
        for folder in (self.thumbs, self.originals):
            folder.mkdir(parents=True, exist_ok=True)
        self.sites = {site.name: site for site in sites}
        self.library = Library(data / "library.db", mixed=" ".join(site.name for site in sites if site.mixed))
        self.looks = looks.Album({wallpaper: looks.from_text(look) for wallpaper, look in self.library.looks().items()})
        self.existing = looks.Album({one["id"]: looks.from_text(one["look"]) for one in self.library.existing().values()})
        self.matching = threading.Lock()  # held while a new picture is compared and added to one of these two
        self.to_look_at: deque[Path] = deque()  # pictures in the user's own folders
        self.search_folders = True
        self.model = model
        self.unloaded = False      # by the user, until they load it again, switch on a filter that needs it, or restart the app
        self.setup = ModelSetup(model, runtime, when_tested=self._tested)
        self.default_folder = default_folder
        self.next_look = 0.0       # when to look for a new version of the app. The first time is at the start
        self.restoring = False     # a backup waits for the next start
        self.loaded = 0            # requests made for the review page since the user last did something
        self.decided: deque[float] = deque(maxlen=AHEAD)  # when the last decisions were made
        self.last_turn: dict[str, int] = {}  # which request was the last one to each website
        self.turns = Counter()     # how often that was
        self.watched = 0, 0.0      # the car in the middle of the full-screen view, and when the page last said so
        self.upcoming: list[int] = []  # the cars after it, in the order of the page
        self.loading = Counter()   # thumbnails that are on their way from each website
        self.failures = Counter()  # failed tries per wallpaper since the app started
        self.missing: dict[str, list[int]] = {site.name: [] for site in sites}  # the last previews that were not there, in a row
        self.problems: dict[str, str] = {}  # what went wrong in each worker, until it works again
        self.stopping = False
        self.news = 0              # goes up whenever there may be something new to do
        self.changed = threading.Condition()
        for site in sites:
            site.memory = self.library
        # Each website has a worker of its own, so while one waits for its pause, the others and the model go on
        self.threads = [threading.Thread(target=self._run, args=work, daemon=True) for work in (
            ("checks", self.check, self._until_model), ("folders", self.look_at_existing, lambda: None),
            ("updates", self.look_for_update, lambda: 60 * 60),
            *((site.name, lambda site=site: self.load(site), lambda site=site: site.rest_left() or site.changed_left() or None) for site in sites))]
        self.screens = screens
        self.page_screen: list[int] | None = None  # the screen that the page is on, once it has told
        self._forget_guess()
        self._tidy_originals()
        if self.library.settings().get("restored"):
            self.library.settle_in(self._folder_here, self._picture_here)
        self._set_up_sites()
        self.look_at_screens()
        if self.library.settings()["only_photos"] is None and model.installed:
            self.library.change_settings({"only_photos": True})

    def start(self) -> None:
        self._use_model()
        for thread in self.threads:
            thread.start()

    def stop(self) -> None:
        self.stopping = True
        self._tell()
        self.setup.close()
        until = time.monotonic() + 5
        for thread in self.threads:
            if thread.is_alive():
                thread.join(max(0.0, until - time.monotonic()))
        self.model.stop()
        if not any(thread.is_alive() for thread in self.threads):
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
        settings = self.library.settings()
        width, height = settings["screen"] or settings["largest_screen"] or (1920, 1080)
        return width, height

    def look_at_screens(self, page_screen: list[int] | None = None) -> None:
        """Remember the largest screen, which counts unless the user chose a resolution. `page_screen`: the one the page is on."""
        if page_screen is not None:
            if not _is_resolution(page_screen):
                raise ValueError("Unknown screen.")
            self.page_screen = page_screen
        found = self.screens() or ([page_screen] if page_screen else [])
        if not found:
            return
        before = self.screen
        largest = max(found, key=lambda size: (size[0] >= size[1], size[0] * size[1]))  # wallpapers are wide, so an upright one
        if list(largest) != self.library.settings()["largest_screen"]:                  # only counts if there is no other
            self.library.change_settings({"largest_screen": list(largest)})
        self._if_new_screen(before)

    def _forget_guess(self) -> None:
        """Until version 0.12.0 the app kept the resolution of the screen that its window was first on, as if the user chose it."""
        settings = self.library.settings()
        if settings["screen"] and not settings["largest_screen"]:
            width, height = settings["screen"]
            if any(abs(width - w) <= 2 and abs(height - h) <= 2 for w, h in self.screens()):  # the page rounded it
                self.library.change_settings({"screen": None, "largest_screen": [width, height]})

    def _if_new_screen(self, before: tuple[int, int]) -> None:
        if self.screen == before:
            return
        self._set_up_sites()
        for site in self.sites.values():
            if site.mixed:  # these are asked only for wallpapers that are large enough
                self.library.read_again(site.name)

    @property
    def ahead(self) -> int:
        """How many wallpapers to have ready: more for someone who decides quickly."""
        since = time.monotonic() - PACE
        return min(AHEAD, BATCH + sum(moment > since for moment in list(self.decided)))

    @property
    def model_in_use(self) -> bool:
        return self._model_wanted() and self.model.state in ("starting", "on")

    def _model_wanted(self) -> bool:
        settings = self.library.settings()
        return (settings["hide_renders"] or bool(settings["only_photos"] and any(site.mixed for site in self._chosen("review")))
                or any(one["used"] and one["kind"] == "picture" for one in self.library.filters()))

    def _chosen(self, view: str) -> list[Site]:
        """The websites that the user wants to see in this list, without those that are not set up yet."""
        without = self.library.settings()["without"].get(view, [])
        return [site for site in self.sites.values()
                if site.name not in without and (site.ready or view in ("approved", "framing", "rejected"))]

    def _names(self, view: str) -> list[str]:
        return [site.name for site in self._chosen(view)]

    def state(self) -> dict:
        by_site = self.library.counts(self.model_in_use)
        counts = {name: self._total(by_site, "review", name) for name in COUNTED}
        for view in ("hidden", "approved", "rejected"):  # the user can choose other websites there
            counts[view] = self._total(by_site, view, view)
        counts["framing"] = len(self._unframed())
        found = {view: {name: self._total(by_site, view, name) for name in FOUND} for view in ("review", "hidden")}
        filtering = self._filtering(by_site)
        settings = self.library.settings()
        existing, update, skipped = settings["existing"], settings.pop("update"), settings.pop("skipped_update")
        settings.pop("restored", None)
        without, key = settings.pop("without"), settings.pop("alphacoders_key")
        screen = {"chosen": settings["screen"] is not None, "largest": settings.pop("largest_screen"), "page": self.page_screen}
        return {
            "counts": counts | self.library.saving(),
            "found": found,  # by the filters
            "brands": self.library.brands(),
            "settings": settings | {"folder": str(self.folder), "existing": str(self._find(existing)) if existing else "", "has_alphacoders_key": bool(key),
                                    "screen": self.screen,
                                    "only_photos": bool(settings["only_photos"])},
            "screen": screen,
            "websites": [{"name": site.name, "title": site.title, "mixed": site.mixed, "ready": site.ready}
                         for site in self.sites.values()],
            "without": {view: without.get(view, []) for view in VIEWS},
            "filtering": filtering,
            "loading": "ready" if counts["review"] >= BATCH else filtering,
            "trouble": " ".join(dict.fromkeys(site.trouble if site.rest_left() else site.changed for site in self._chosen("review")
                                              if site.rest_left() or site.changed_left()))
            or next(iter(self.problems.values()), None),
            "existing": {"known": len(self.existing.looks), "left": len(self.to_look_at)},
            "model": {"state": self.model.state, "detail": self.model.detail, "wanted": self._model_wanted(),
                      "unloaded": self.unloaded, "borrowed": self.model.borrowed},
            "setup": self.setup.state(),
            "filters": self._filters(),
            "batch": BATCH,
            "ahead": self.ahead,
            "unattended": UNATTENDED,
            "version": __version__,
            "update": ({"version": update["version"], "link": updates.link(update["version"])} | self.updater.state()
                       if self.updater and settings["updates"] and update and update["version"] not in (None, skipped)
                       and updates.is_newer(update["version"], __version__) else None),
            "choosing": self.library.likely_first(),  # whether the order is by what the user likes
            "slideshow": slideshow.AVAILABLE,
            "restoring": self.restoring,
            "usual_cut": USUAL_CUT,
            "own_folder": self.home and str(self.home / "Wallpapers"),  # offered in Settings
        }

    def _filters(self) -> list[dict]:
        filters = self.library.filters()
        hidden = self.library.hidden_by_filter(self._names("review")) if any(one["used"] for one in filters) else {}
        return [one | {"keep": bool(one["keep"]), "used": bool(one["used"]), "hidden": hidden.get(one["id"], 0)} for one in filters]

    def _total(self, by_site: dict, view: str, *names: str) -> int:
        return sum(by_site.get(site, {}).get(name, 0) for site in self._names(view) for name in names)

    def statistics(self) -> dict:
        found = self.library.statistics(FEWEST_DECISIONS)
        for website in found["websites"]:
            website["name"] = self.sites[website["name"]].title
        return found | {"least": FEWEST_DECISIONS}

    def _filtering(self, by_site: dict) -> str:
        """What loading and filtering are doing: working, or why not."""
        if self._total(by_site, "review", "review") >= self.ahead:
            return "resting"
        unscored = self._total(by_site, "review", "unscored")
        if unscored and self.model.state == "starting":
            return "waiting"
        unfinished = [site for site in self._chosen("review") if not self._is_finished(site, by_site)]
        if not unfinished and not unscored and not self._total(by_site, "review", "unlooked"):
            return "finished"
        if self.loaded >= UNATTENDED and not unscored:
            return "paused"
        return "working" if unscored or any(
            not site.rest_left() and (not site.changed_left() or by_site.get(site.name, {}).get("unseen")) for site in unfinished) else "waiting"

    def _is_finished(self, site: Site, by_site: dict) -> bool:
        lists = [self.library.progress(site.name, brand) for brand in self._brands()]
        return all(one and one["finished"] for one in lists) and not by_site.get(site.name, {}).get("unseen")

    def _brands(self) -> list[int]:
        """The brands whose lists are read."""
        return self.library.settings()["brands"] or [ALL_BRANDS]

    def gallery(self, view: str, car: int, upcoming: list[int] | None = None) -> dict:
        """The undecided photos of the car in the middle of the full-screen view, which stay together there. They are
        loaded before anything else. `coming` says how many are worth waiting for. `upcoming` are the cars after it: while
        one website has a long gallery to deliver, the others can get theirs ready. `next` are the photos of the first of
        them, which show below the last one of this car."""
        found = self._photos(view, car)
        if view == "review":
            before, self.watched, self.upcoming = (self._watched(), self.upcoming), (car, time.monotonic()), upcoming or []
            if before != (car, self.upcoming):
                self.carry_on()
        return found | ({"next": {"car": upcoming[0]} | self._photos(view, upcoming[0])} if upcoming else {})

    def _photos(self, view: str, car: int) -> dict:
        found = self.library.gallery(car, self.model_in_use)
        site = self.sites.get(found["site"])
        coming = found["coming"] if view == "review" and site in self._chosen("review") and not site.rest_left() else 0
        return {"cards": self.cards(view, MOST_IN_GALLERY, car), "coming": coming, "rest": found["rest"] if coming else None}

    def _watched(self) -> int | None:
        car, when = self.watched
        return car if car and time.monotonic() - when < WATCHED else None

    def cards(self, view: str, limit: int, car: int | None = None) -> list[dict]:
        screen, settings = self.screen, self.library.settings()
        own = {one["id"]: _own_reason(one) for one in self.library.filters()}
        cards = []
        only = self._unframed() if view == "framing" else ()
        for w in self.library.cards(view, limit, self._names(view), self.model_in_use, car, only):
            if view == "framing" and self._is_gone(w):
                continue
            size, site = _saved_size(w) or best_first(w["sizes"], screen, settings["highest"], settings["only_wide"])[0], self.sites[w["site"]]
            cut, centered = w["cut"], None
            if view == "framing":  # this list is about what the app chose
                cut, centered = None, cut
            if cut is None and centered is None and w["middle"] and settings["center"] and (not w["file"] or view == "framing"):
                centered = cut_around(tuple(map(float, w["middle"].split())), tuple(map(int, size.split("x"))), screen)
            automatic = view == "rejected" and w["decision"] == "new"  # a clear duplicate
            cards.append({
                "id": w["id"], "title": w["title"], "link": site.page_of(w["link"]),
                "decision": "rejected" if automatic else w["decision"], "automatic": automatic,
                "reason": (COPIES[w["copy_of"]] if w["reason"] == "copy" else own.get(w["own"]) if w["reason"] == "own"
                           else REASONS.get(w["reason"])),
                "car": w["car"], "opened": bool(w["opened"]), "others": w["others"], "site": site.title, "group": site.group,
                "size": size, "small": sharpness(size, screen) < 1, "saved": bool(w["file"]), "problem": w["problem"], "cut": cut,
                "centered": centered, "looking": view == "framing" and centered is None and w["middle"] is None and self._centers,
            })
        return cards

    def thumbnail(self, wallpaper: int) -> bytes:
        return self._thumbnail_file(wallpaper).read_bytes()

    def full_picture(self, wallpaper: int) -> tuple[str, bytes]:
        """The picture that approving would save, and its size, or the file that was saved. Approving it then does not download
        it again, because the website keeps the last few."""
        w = self.library.wallpaper(wallpaper)
        if not w:
            raise NotFound("The app does not know this wallpaper.")
        self.carry_on()
        if w["file"]:
            try:
                data = self._find(w["file"]).read_bytes()
                return _saved_size(w) or next(iter(w["sizes"])), data
            except OSError:  # the user moved or deleted it
                pass
        size, _, data = self._best_picture(self.sites[w["photo"].partition(":")[0]], w)
        return size, data

    def center(self, wallpaper: int, data: bytes, framing: bool = False) -> float | None:
        """Which part of this full picture approving would save, or did save, unless the user chooses another one. None: all of it."""
        w = self.library.wallpaper(wallpaper)
        if framing and w["cut"] is not None:
            return w["cut"]
        return self._center(data) if w and (framing or not w["file"]) else None

    # ---------- Framing: which part of a saved wallpaper shows, if it has another shape than the screen ----------

    def _unframed(self) -> list[int]:
        """Those that do not fit the screen, and of which the user has not seen yet which part shows."""
        screen, sites = self.screen, self._names("framing")

        def find():
            return [(w["id"], w["site"]) for w in self.library.unframed()
                    if cut_around((0.5, 0.5), tuple(map(int, (_saved_size(w) or next(iter(w["sizes"]))).split("x"))), screen) is not None]
        return [number for number, site in self.library._remember("unframed", (self.library.db.total_changes, screen), find) if site in sites]

    def _is_gone(self, w: dict) -> bool:
        """Whether the user deleted this file, so there is nothing to frame. A whole folder that is missing may come back."""
        file = self._find(w["file"])
        if file.exists() or not file.parent.exists():
            return False
        self.library.set_framed([w["id"]])
        return True

    def _original(self, wallpaper: int) -> Path:
        return self.originals / str(int(wallpaper))

    def _tidy_originals(self) -> None:
        """The user can still go back to a wallpaper after checking it, so these are only deleted at the next start."""
        restored = self.library.settings().get("restored")  # then the same numbers are other wallpapers
        needed = set() if restored else {str(w["id"]) for w in self.library.unframed()}
        for file in self.originals.iterdir():
            if file.name not in needed:
                file.unlink(missing_ok=True)

    def whole_picture(self, wallpaper: int) -> tuple[str, bytes]:
        """All of a saved wallpaper, also if only a part of it was saved, and its size. That only needs the website if it is not here any more."""
        w = self.library.wallpaper(wallpaper)
        if not w or not w["file"]:
            raise NotFound("This one is not saved yet.")
        file = self._find(w["file"])
        for place in (self._original(wallpaper), *(() if CUT.search(file.stem) else (file,))):
            try:
                return _saved_size(w) or next(iter(w["sizes"])), place.read_bytes()
            except OSError:
                pass
        size, _, data = self._best_picture(self.sites[w["photo"].partition(":")[0]], w)
        self._original(wallpaper).write_bytes(data)
        return size, data

    def frame(self, wallpapers: dict[int, float | None]) -> dict:
        """The user has checked these: which part to keep of each, or None for all of it. Says which ones did not work, and why."""
        if not all(cut is None or type(cut) in (int, float) and 0 <= cut <= 1 for cut in wallpapers.values()):
            raise ValueError("Unknown part.")
        failed, messages = [], {}
        for wallpaper, cut in wallpapers.items():
            try:
                self._frame(wallpaper, cut)
            except (SiteError, NotFound) as error:
                failed.append(wallpaper)
                messages[str(error)] = None
            except OSError as error:
                failed.append(wallpaper)
                messages[f"A wallpaper could not be changed: {error.strerror}. Is it open in another program?"] = None
        return {"failed": failed, "messages": list(messages)}

    def _frame(self, wallpaper: int, cut: float | None) -> None:
        w = self.library.wallpaper(wallpaper)
        if not w or not w["file"] or w["was_there"]:
            raise NotFound("This one is not saved, so there is nothing to frame.")
        before = self._find(w["file"])
        if w["cut"] == cut and (cut is None or self._fits(before)):
            return self.library.set_framed([wallpaper])
        _, whole = self.whole_picture(wallpaper)
        if not self._original(wallpaper).exists():
            self._original(wallpaper).write_bytes(whole)  # the user may go back to it
        name = CUT.sub("", before.stem) + ("" if cut is None else "-cut") + before.suffix
        data = whole if cut is None else _cut(whole, self.screen, cut)
        if name == before.name or CUT.search(before.stem) and cut is not None:  # another part of the same picture
            part = before.with_name(before.name + ".part")
            part.write_bytes(data)
            part.replace(before)
            after, was_there = before, False
        else:
            after, was_there = _write(before.parent, name, data)
        if not self.library.saved(wallpaper, self._remember(after), was_there, cut):
            if not was_there:
                after.unlink(missing_ok=True)
            return
        self.library.set_framed([wallpaper])
        if after != before:
            before.unlink(missing_ok=True)

    def _fits(self, file: Path) -> bool:
        with open_picture(file) as picture:  # the screen may be another one than when this was saved
            return cut_around((0.5, 0.5), picture.size, self.screen) is None

    def unframe(self, wallpapers: list[int]) -> None:
        """Put these back in the list of those to check."""
        self.library.set_framed(wallpapers, False)

    def set_cut(self, wallpaper: int, cut: float | None) -> None:
        """The user has seen the whole picture. Which part to keep of a picture with another shape than the screen. None: the one with the car in the middle,
        or else the whole file, and Windows cuts it."""
        if cut is not None and not (type(cut) in (int, float) and 0 <= cut <= 1):
            raise ValueError("Unknown part.")
        if not self.library.set_cut(wallpaper, cut):
            raise ValueError("This one is approved already. Undo that first, and then choose the part to keep.")

    # ---------- Slideshow ----------

    def slideshow(self) -> dict:
        """What the desktop shows now, and whether that is the folder of approved wallpapers."""
        now = slideshow.status()
        ours = bool(now.get("folder")) and os.path.normcase(now["folder"]) == os.path.normcase(self.folder)
        return now | {"ours": ours, "intervals": slideshow.INTERVALS}

    def start_slideshow(self, minutes: int) -> None:
        if minutes not in slideshow.INTERVALS:
            raise ValueError("Unknown interval.")
        if not self.folder.is_dir() or not any(file.suffix.lower() in PICTURES for file in self.folder.iterdir()):
            raise ValueError(f"There are no wallpapers in {self.folder} yet. Approve one first.")
        slideshow.start(self.folder, minutes)

    # ---------- Backup ----------

    def make_backup(self) -> Path:
        """The caller deletes this file when it has been sent."""
        target = self.data / f"backup-{time.time_ns()}.zip"
        backup.make(self.library, self.thumbs, target)
        return target

    def check_backup(self, file: Path) -> dict:
        """What is in the backup that the user chose, next to what is here now."""
        done = self.library.counts().values()
        return backup.check(file) | {"here": sum(site["approved"] + site["rejected"] for site in done)}

    def restore(self, file: Path) -> None:
        """Have the next start of the app use this backup."""
        file.replace(self.data / backup.WAITING)
        self.restoring = True

    def _folder_here(self, folder: str) -> str | None:
        return folder if self._find(folder).is_dir() else None

    def _picture_here(self, file: str) -> str | None:
        """Where a saved wallpaper from a backup is on this computer, if it is here."""
        path = self._find(file)
        for place in (path, self.folder / path.name):
            if place.suffix.lower() in PICTURES and place.is_file():
                return self._remember(place)
        return None

    # ---------- New versions ----------

    def look_for_update(self) -> bool:
        """Ask GitHub for the number of the newest version, at the start and now and then. That is all the app does about it, besides telling."""
        if self.updater and self.library.settings()["updates"] and time.monotonic() >= self.next_look:
            version = updates.newest(self.updater.session, self.updater.api)
            self.next_look = time.monotonic() + (UPDATES_AFTER if version else UPDATES_RETRY)
            if version:
                self.library.change_settings({"update": {"version": version}})
        return False

    def decide(self, decisions: dict[int, str]) -> list[str]:
        """Record decisions and delete files that are no longer approved. Returns messages about files that stay."""
        messages = []
        self.decided.extend(time.monotonic() for decision in decisions.values() if decision != "new")
        for wallpaper in decisions:
            self._original(wallpaper).unlink(missing_ok=True)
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
            if name in ("hide_white", "hide_renders", "only_photos", "only_wide", "highest", "center", "likely_first", "updates"):
                valid = isinstance(value, bool)
            elif name == "without":  # {list: [websites to leave out of it]}, only for the lists that change
                valid = (isinstance(value, dict) and set(value) <= set(VIEWS)
                         and all(isinstance(names, list) and all(name in self.sites for name in names) for names in value.values()))
            elif name == "alphacoders_key":
                valid = value is None or isinstance(value, str) and re.fullmatch(r"[\x21-\x7e]{8,200}", value)
            elif name in ("brands", "hidden_brands"):
                known = {brand["id"] for brand in self.library.brands()}
                valid = isinstance(value, list) and all(type(brand) is int and brand in known for brand in value)
            elif name == "existing":
                valid = value is None or isinstance(value, str) and Path(value).is_absolute() and Path(value).is_dir()
            elif name == "screen":
                valid = value is None or _is_resolution(value)
            elif name == "zoom":
                valid = type(value) in (int, float) and 0.5 <= value <= 10
            elif name == "skipped_update":
                valid = isinstance(value, str) and re.fullmatch(r"\d+\.\d+\.\d+", value)
            elif name == "folder":
                valid = isinstance(value, str) and Path(value).is_absolute()
            else:
                valid = False
            if not valid:
                raise ValueError({"folder": "Enter the full path of a folder.",
                                  "existing": "There is no such folder. Enter the full path of a folder with wallpapers, or leave this empty.",
                                  "screen": "Enter the width and height of your screen in pixels.",
                                  "alphacoders_key": "That does not look like a key of Alpha Coders."}.get(name, "Unknown setting."))
        if "folder" in changes:
            try:
                Path(changes["folder"]).mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise ValueError(f"That folder cannot be used: {error.strerror}.") from error
            folder = Path(changes["folder"])
            changes["folder"] = None if folder == self.default_folder else self._remember(folder)
        if changes.get("existing"):
            changes["existing"] = self._remember(Path(changes["existing"]))
        if "without" in changes:
            changes["without"] = self.library.settings()["without"] | changes["without"]
        screen = self.screen
        self.library.change_settings(changes)
        self._set_up_sites()
        self._if_new_screen(screen)
        if changes.get("hide_renders") or changes.get("only_photos"):
            self.unloaded = False
        if {"hide_renders", "only_photos", "without"} & set(changes):
            self._use_model()
        if {"folder", "existing"} & set(changes):
            self.search_folders = True
        self.carry_on()

    def change_filters(self, change: dict) -> None:
        """One change to the user's own filters. Raises ValueError with a message for the user."""
        numbers = [one["id"] for one in self.library.filters()]
        if set(change) == {"add"} and isinstance(change["add"], dict):
            kind, text, keep = (change["add"].get(name) for name in ("kind", "text", "keep"))
            if kind not in ("title", "picture") or not isinstance(keep, bool) or not isinstance(text, str):
                raise ValueError("Unknown filter.")
            text = " ".join(text.split()).strip(" ,.?!")
            if not 2 <= len(text) <= 100:
                raise ValueError("Enter a few words, up to 100 characters.")
            if kind == "picture" and not self.model.installed:
                raise ValueError("Only the AI model can tell what a picture shows. Set it up first, under AI model.")
            if len(numbers) >= MOST_FILTERS:
                raise ValueError(f"There can be up to {MOST_FILTERS} filters. Remove one first.")
            self.library.add_filter(kind, text, keep)
        elif set(change) == {"id", "used"} and change["id"] in numbers and isinstance(change["used"], bool):
            self.library.use_filter(change["id"], change["used"])
        elif set(change) == {"remove"} and change["remove"] in numbers:
            self.library.remove_filter(change["remove"])
        else:
            raise ValueError("Unknown filter.")
        switched_on = self.library.filters()[-1:] if "add" in change else [
            one for one in self.library.filters() if change.get("used") and one["id"] == change["id"]]
        if any(one["kind"] == "picture" for one in switched_on):
            self.unloaded = False
        self._use_model()
        self.carry_on()

    def change_model(self, action: str) -> None:
        """Set up the model or remove it, or take it out of the memory for a while."""
        if action in ("start", "anyway"):
            self.setup.start(anyway=action == "anyway")
        elif action == "pause":
            self.setup.pause()
        elif action == "test":
            self.setup.test()
        elif action in ("unload", "load"):
            if self.setup.busy:
                raise ValueError("The model is being set up or tested. Wait until that is done, or pause it.")
            self.unloaded = action == "unload"
            if self.unloaded:
                self.model.stop()
            else:
                self._use_model()
        elif action == "remove":
            if self.setup.busy:
                raise ValueError("Pause the setup first.")
            self.library.change_settings({"hide_renders": False, "only_photos": None})
            self.setup.remove()
        else:
            raise ValueError("Unknown action.")
        self.carry_on()

    def _tested(self, first: bool) -> None:
        """The model works. If the user has just set it up, use it for what it is there for."""
        if first:
            self.library.change_settings({"hide_renders": True, "only_photos": True})
            self.unloaded = False
        if self._model_wanted() and not self.unloaded:
            self.model.start()  # it usually still runs after the test
        else:
            self.model.stop()
        self.carry_on()

    def _set_up_sites(self) -> None:
        settings = self.library.settings() | {"screen": self.screen}
        for site in self.sites.values():
            site.set_up(settings)

    def retry_saving(self) -> None:
        self.failures.clear()
        self.library.retry_saving()
        self.carry_on()

    def carry_on(self) -> None:
        """The user did something, so loading ahead may continue."""
        self.loaded = 0
        self._tell()

    def _use_model(self) -> None:
        if self._model_wanted():
            if self.unloaded or self.setup.busy and not self.model.installed:
                return
            self.model.start()
            if self.model.state == "missing":
                self.library.change_settings({"hide_renders": False, "only_photos": None})
        elif self.model.state != "missing" and not self.setup.busy:  # that message stays, because it explains why the box
            self.model.stop()                                        # cannot be ticked. And the setup may be testing the model

    # ---------- The background work ----------

    def _run(self, name: str, step: Callable[[], bool], rest: Callable[[], float | None]) -> None:
        """One worker. It goes on while `step` has something to do, and then waits for news, or for as long as `rest` says."""
        while not self.stopping:
            seen, busy = self.news, False
            try:
                busy = step()
                self.problems.pop(name, None)
            except ModelError:
                busy = True  # the model keeps its own message for the page
            except Exception as error:  # keep the app alive, but do not hide what happened
                traceback.print_exc()
                self.problems[name] = f"Something went wrong: {error}"
            if busy:
                self._tell()  # what one has done can be work for another
                continue
            with self.changed:
                self.changed.wait_for(lambda: self.stopping or self.news != seen, 5 if name in self.problems else rest())

    def _tell(self) -> None:
        with self.changed:
            self.news += 1
            self.changed.notify_all()

    def _until_model(self) -> float | None:
        return 0.5 if self.model.state == "starting" else None

    def step(self) -> bool:
        """A bit of everything, one after the other, for the tests. False if there is nothing to do."""
        sites = sorted(self.sites.values(), key=lambda site: self.last_turn.get(site.name, 0))
        return self.look_at_existing() or self.check() or any(self.load(site) for site in sites)

    def check(self) -> bool:
        """Compare a new thumbnail with the earlier ones, or find the cars in some, or else ask the model about one. The model
        goes last, because it can be busy for as long as the user goes on."""
        return self._recognise_one() or self._find_some() or self._score_one()

    def load(self, site: Site) -> bool:
        """Do the next useful thing with a website, at most one request. False if there is nothing to do."""
        if site.rest_left():
            return False
        sites = self._chosen("review")
        chosen = site in sites
        if chosen and self._try(site, self._load_watched) or chosen and self._try(site, self._refresh_lists):
            return True
        by_site = self.library.counts(self.model_in_use)

        def ready(*sites):  # with those that are still to be checked, or on their way
            return sum(by_site.get(one.name, {}).get(name, 0) for one in sites for name in ("review", "unscored", "unlooked")) + sum(
                self.loading[one.name] for one in sites)
        if chosen and self._total(by_site, "review", "following") < FOLLOWING and self._try(site, self._load, opened=True):
            return True
        # Each has a share of the page ready, also if another one has a long queue
        if chosen and (ready(site) < BATCH // len(sites) or ready(*sites) < BATCH) and self._try(site, self._load):
            return True
        if chosen and self._try(site, self._load_upcoming):
            return True
        return self._save_one(site) or chosen and ready(*sites) < self.ahead and self._try(site, self._load)

    def _try(self, site: Site, action, *arguments, **options) -> bool:
        """Do something that may need a website. If that fails, the site rests for a while and the others go on."""
        try:
            return action(site, *arguments, **options)
        except NotFound:
            site._rest(60 * 60, f"{site.title} no longer has the list that the app reads.")
        except SiteError:
            pass  # the site keeps its own message for the page
        return True

    def _recognise_one(self) -> bool:
        """Take the fingerprint of a new thumbnail, and look for the same photo among all earlier ones and the user's own."""
        with self.matching:
            wallpaper = self.library.next_without_look()
            if not wallpaper:
                return False
            number = wallpaper["id"]
            picture = self._thumbnail_picture(number)
            look = looks.fingerprint(picture) if picture else []
            same, clear = self._most_alike(picture, look, self.looks, self._thumbnail_picture, number)
            middle, have = self._middle(picture), None
            if same is None:
                have, clear = self._most_alike(picture, look, self.existing, lambda other: _open_small(self._find(self.library.existing_path(other))))
                self.looks.add(number, look)
            if middle is not None:
                self.library.set_middles({number: middle})
            self.library.set_look(number, looks.to_text(look), same, have, clear)
            return True

    def _find_some(self) -> bool:
        """Find the car in thumbnails from before the app did that. A few at once, because everything is counted again after each time."""
        wallpapers = self.library.without_middle(5) if self._centers else []
        middles = {number: self._middle(self._thumbnail_picture(number)) for number in wallpapers}
        if not middles or None in middles.values():
            return False
        self.library.set_middles(middles)
        return True

    @property
    def _centers(self) -> bool:
        return bool(self.cars and not self.cars.broken and self.library.settings()["center"])

    def _middle(self, picture: Image.Image | None) -> str | None:
        """Where the middle of the car is, in the words of the library. None if the app cannot or need not find it."""
        if not self._centers:
            return None
        car = self.cars.find(picture) if picture else None
        if self.cars.broken:
            return None
        return f"{(car[0] + car[2]) / 2:.4f} {(car[1] + car[3]) / 2:.4f}" if car else ""

    def _center(self, data: bytes) -> float | None:
        """The part of a full picture that has the car in the middle. None if it fits the screen or there is no car."""
        try:
            with open_picture(data) as picture:
                size = picture.size
                if cut_around((0.5, 0.5), size, self.screen) is None:
                    return None
                picture.draft("RGB", (800, 800))  # for a JPEG, much faster than decoding all of it
                middle = self._middle(picture)
        except (OSError, SyntaxError, Image.DecompressionBombError):
            return None
        return cut_around(tuple(map(float, middle.split())), size, self.screen) if middle else None

    @staticmethod
    def _most_alike(picture: Image.Image | None, look: list[int], album: looks.Album, open_: Callable[[int], Image.Image | None],
                    itself: int | None = None) -> tuple[int | None, bool]:
        """Which picture of the album shows the same photo, and whether that is beyond doubt."""
        found, least = None, 1.0
        for other in album.like(look):
            other_picture = open_(other) if other != itself else None
            difference = looks.difference(picture, look, other_picture, album.looks[other]) if other_picture else float("inf")
            if difference <= looks.CLEAR:
                return other, True
            if difference <= least:
                found, least = other, difference
        return found, False

    def look_at_existing(self) -> bool:
        """Take the fingerprint of one picture in the user's own folders, so that they are not asked about it on a website."""
        if self.search_folders:
            self.search_folders = False
            self._search_folders()
            return True
        if not self.to_look_at:
            return False
        file = self.to_look_at.popleft()
        try:
            about = file.stat()
        except OSError:  # it is gone
            return True
        picture = _open_small(file)
        look = looks.fingerprint(picture) if picture else []
        with self.matching:
            number = self.library.add_existing(self._remember(file), about.st_size, int(about.st_mtime), looks.to_text(look))
            self.existing.add(number, look)
            for other in self.looks.like(look):
                thumbnail = self._thumbnail_picture(other)
                difference = looks.difference(picture, look, thumbnail, self.looks.looks[other]) if thumbnail else float("inf")
                if difference <= 1:
                    self.library.set_have(other, number, difference <= looks.CLEAR)
        return True

    def _search_folders(self) -> None:
        """Find out which pictures are new in the user's folders, and forget those of a folder that is no longer chosen."""
        other = self.library.settings()["existing"]
        folders = [self.folder, *([self._find(other)] if other else [])]
        known = self.library.existing()
        gone = [one["id"] for path, one in known.items() if not any(self._find(path).is_relative_to(folder) for folder in folders)]
        ours = self.library.saved_files()
        found: dict[Path, None] = {}
        for folder in folders:
            for place, inside, files in os.walk(folder):
                if "library.db" in files:  # the app's own thumbnails, or those of another copy of it
                    inside.clear()
                    continue
                for name in files:
                    path = Path(place, name)
                    if not name.lower().endswith(PICTURES) or self._remember(path) in ours:
                        continue
                    before = known.get(self._remember(path))
                    try:
                        about = path.stat()
                    except OSError:
                        continue
                    if getattr(about, "st_file_attributes", 0) & IN_THE_CLOUD:
                        continue
                    if before and (before["size"], before["modified"]) != (about.st_size, int(about.st_mtime)):
                        gone.append(before["id"])  # there is another picture in this file now
                    elif before:
                        continue
                    found[path] = None
                if len(found) >= MOST_EXISTING or self.stopping:
                    break
        with self.matching:
            for number in gone:
                self.existing.remove(number)
            self.library.forget_existing(gone)
        self.to_look_at = deque(found)

    def _score_one(self) -> bool:
        """Ask the model about one thumbnail. As soon as one answer sets it aside, the other questions are not needed."""
        if not self.model_in_use or self.model.refresh() != "on":
            return False
        watched, sites = self._watched(), self._names("review")
        wallpaper = watched and self.library.next_unscored(sites, watched) or self.library.next_unscored(sites)
        if not wallpaper:
            return False
        picture = self.thumbnail(wallpaper["id"])
        answers = {}
        if wallpaper["ask_photo"]:
            answers["is_car"] = self.model.ask(CAR, picture)
            answers["art"] = self.model.ask(ART, picture)
        if wallpaper["ask_render"] and answers.get("is_car", 1) >= THRESHOLD > answers.get("art", 0):
            answers["render"] = self.model.ask(RENDER, picture)
        fine = answers.get("is_car", 1) >= THRESHOLD > max(answers.get("art", 0), answers.get("render", 0))
        for own in self.library.unanswered(wallpaper["id"]) if fine else ():
            chance = self.model.ask(OWN.format(own["text"]), picture)
            self.library.set_answer(wallpaper["id"], own["id"], chance)
            if (chance >= THRESHOLD) != own["keep"]:
                break
        if answers:
            self.library.set_answers(wallpaper["id"], **answers)
        return True

    def _refresh_lists(self, site: Site) -> bool:
        """Now and then, look for new brands and for new cars at the top of the lists."""
        if site.changed_left():
            return False
        if isinstance(site, WSupercars) and time.time() - self.library.settings().get("brands_read", 0) > BRANDS_AFTER:
            self.library.set_brands(site.read(site.brands))
            self.library.change_settings({"brands_read": time.time()})
            return True
        for brand in self._brands():
            progress = self.library.progress(site.name, brand)
            if progress and progress["newest"] and (time.time() - progress["checked"] >= NEW_CARS_AFTER or progress["checking"]):
                page = site.read(site.newer, self._brand(brand), progress, self.library.cars_on(site.name, brand, progress["newest"]))
                self.library.add_newer(site.name, brand, page.cars, page.last, in_order=isinstance(site, WSupercars))
                return True
        return False

    def _brand(self, brand: int) -> dict | None:
        """The brands are those of wsupercars. Other websites are searched for the same name."""
        return next((one for one in self.library.brands() if one["id"] == brand), None)

    def _load_watched(self, site: Site) -> bool:
        """The next photo of the car that the user looks at: only a few, and more once the user has decided about one."""
        return self._load_of_car(site, self._watched(), FIRST_FEW)

    def _load_upcoming(self, site: Site) -> bool:
        """The first photos of the next cars, and then some more of the very next ones."""
        cars = self.upcoming if self._watched() else []
        return (any(self._load_of_car(site, car, FIRST_FEW) for car in cars)
                or any(self._load_of_car(site, car, NEXT_FEW) for car in cars[:VERY_NEXT]))

    def _load_of_car(self, site: Site, car: int | None, enough: int) -> bool:
        wallpaper = car and self.loaded < UNATTENDED and self.library.next_of_car(car, [site.name])
        if not wallpaper:
            return False
        found = self.library.gallery(car, self.model_in_use)
        if found["here"] + found["unlooked"] >= (WATCHED_AHEAD if found["opened"] else enough):
            return False
        self._fetch_thumbnail(site, wallpaper)
        with self.changed:
            self.loaded += 1
        return True

    def _load(self, site: Site, opened: bool = False) -> bool:
        """One request for the review page: a missing thumbnail, or else the next cars on a list.

        `opened`: only a thumbnail, and only of a car that the user is deciding about.
        """
        if self.loaded >= UNATTENDED:
            return False
        self.last_turn[site.name] = 1 + max(self.last_turn.values(), default=0)
        wallpaper = self.library.next_without_thumbnail([site.name], opened)
        if opened and not wallpaper:
            return False
        lists = {} if opened or site.changed_left() else {brand: self.library.progress(site.name, brand) for brand in self._brands()}
        unread = [brand for brand, progress in lists.items() if not progress]
        more = bool(unread) and self.turns[site.name] % 4 == 0  # with several brands, every list gets started soon
        if not opened and self.turns[site.name] % 2 and self.library.likely_first():  # there should be some cars to choose from
            known = self.library.counts(self.model_in_use).get(site.name, {}).get("unseen_cars", 0)
            more |= known < TO_CHOOSE_FROM and any(not one or not one["finished"] for one in lists.values())
        if wallpaper and not more:
            self._fetch_thumbnail(site, wallpaper)
        else:
            left = [brand for brand, progress in lists.items() if progress and not progress["finished"]]
            if not unread and not left:
                return False
            self._read_list(site, unread[0] if unread else min(left, key=lambda brand: lists[brand]["pages"]))
        self.turns[site.name] += 1
        with self.changed:
            self.loaded += 1
        return True

    def _read_list(self, site: Site, brand: int) -> None:
        """The next cars on the list of one brand."""
        progress = self.library.progress(site.name, brand)
        page = site.read(site.older, self._brand(brand), progress, progress and self.library.cars_on(site.name, brand, progress["oldest"]))
        self.library.add_older(site.name, brand, page.cars, page.last, in_order=isinstance(site, WSupercars))

    def _fetch_thumbnail(self, site: Site, wallpaper: dict) -> None:
        """Fetch the thumbnail once. The same copy is used for the filters and on the page."""
        self.loading[site.name] = 1
        try:
            data = site.thumbnail(wallpaper["thumb_url"])
        except NotFound:
            return self._no_thumbnail(site, wallpaper["id"])
        except SiteError:
            if self._failed_too_often(wallpaper["id"]):
                self.library.no_thumbnail(wallpaper["id"], for_now=True)
            raise
        finally:
            self.loading[site.name] = 0
        picture = _open(data)
        if not picture:
            return self._no_thumbnail(site, wallpaper["id"])
        self.missing[site.name].clear()
        self._thumbnail_file(wallpaper["id"]).write_bytes(data)
        self.library.set_thumbnail(wallpaper["id"], white=is_very_white(picture))

    def _no_thumbnail(self, site: Site, wallpaper: int) -> None:
        """The website no longer has this photo. If that happens again and again, it keeps its previews somewhere else now."""
        self.library.no_thumbnail(wallpaper)
        missing = self.missing[site.name]
        missing.append(wallpaper)
        if len(missing) >= MISSING:
            for one in missing:
                self.library.no_thumbnail(one, for_now=True)
            missing.clear()
            raise site._rest(60 * 60, f"The previews of {site.title} are not where they were, so it may have changed. Trying again in an hour. "
                                      "If this lasts, please report it in Settings, under About.")

    def _save_one(self, site: Site) -> bool:
        """Download one approved wallpaper, in the best size for the user's screen or the highest there is."""
        wallpaper = self.library.next_to_save([site.name])
        return bool(wallpaper) and self._try(site, self._save, wallpaper)

    def _best_picture(self, site: Site, wallpaper: dict) -> tuple[str, str, bytes]:
        """The size, address and contents of the best version that the website really has."""
        settings = self.library.settings()
        for size in best_first(wallpaper["sizes"], self.screen, settings["highest"], settings["only_wide"]):
            address = wallpaper["sizes"][size]
            try:
                data = site.picture(address)
            except NotFound:
                continue
            if _open(data):
                return size, address, data
        raise NotFound(f"{site.title} no longer has this wallpaper.")

    def _save(self, site: Site, wallpaper: dict) -> bool:
        try:
            _, address, data = self._best_picture(site, wallpaper)
            name = _file_name(address)
            cut = self._center(data) if wallpaper["cut"] is None else wallpaper["cut"]
            if cut is not None:
                if not wallpaper["framed"]:  # so that the user can still choose another part
                    self._original(wallpaper["id"]).write_bytes(data)
                name, data = f"{Path(name).stem}-cut{Path(name).suffix}", _cut(data, self.screen, cut)
        except NotFound as error:
            self.library.not_saved(wallpaper["id"], str(error))
            return True
        except SiteError as error:
            if self._failed_too_often(wallpaper["id"]):
                self.library.not_saved(wallpaper["id"], str(error))
            raise
        try:
            file, was_there = _write(self.folder, name, data)
        except OSError as error:
            self.library.not_saved(wallpaper["id"], f"Could not write to {self.folder}: {error.strerror}.")
            return True
        if not self.library.saved(wallpaper["id"], self._remember(file), was_there, cut) and not was_there:
            file.unlink()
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


def _is_resolution(value) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(type(side) is int and 300 <= side <= 20000 for side in value)


def _own_reason(own: dict) -> str:
    """Why one of the user's own filters set a wallpaper aside."""
    if own["kind"] == "title":
        return f"Title without {own['text']}" if own["keep"] else f"Title with {own['text']}"
    return f"Does not show {own['text']}" if own["keep"] else f"Shows {own['text']}"


def _open(data: bytes) -> Image.Image | None:
    """The decoded picture, or None if this is not a complete picture."""
    try:
        picture = open_picture(data)
        picture.load()
        return picture
    except (OSError, SyntaxError, Image.DecompressionBombError):
        return None


def _open_small(file: Path) -> Image.Image | None:
    """A wallpaper from the user's folder, made small. For a JPEG that is much faster than decoding all of it."""
    try:
        with open_picture(file, IN_FOLDERS) as picture:
            if picture.width < SMALLEST_EXISTING:
                return None
            picture.draft("RGB", (800, 450))
            picture.thumbnail((800, 800))
            return picture.convert("RGB")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None


def _cut(data: bytes, screen: tuple[int, int], cut: float) -> bytes:
    """This part of the picture, in the shape of the screen. It is as sharp as before, only smaller."""
    picture = _open(data)
    part = part_for(picture.size, screen, cut)
    if part == (0, 0, *picture.size):
        return data
    file, kept = io.BytesIO(), {"icc_profile": picture.info["icc_profile"]} if picture.info.get("icc_profile") else {}
    better = {} if picture.format == "PNG" else {"quality": 95, "subsampling": 0}
    picture.crop(part).save(file, "PNG" if picture.format == "PNG" else "JPEG", **kept, **better)
    return file.getvalue()


def _saved_size(wallpaper: dict) -> str | None:
    """The size that was really saved, which the settings may no longer choose. Each size has its own file name."""
    if not wallpaper["file"]:
        return None
    saved = Path(wallpaper["file"]).stem
    sizes = {Path(_file_name(address)).stem: size for size, address in wallpaper["sizes"].items()}
    return sizes.get(saved) or sizes.get(CUT.sub("", saved)) or sizes.get(re.sub(r"-\d+$", "", saved))  # without the number of a second copy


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
