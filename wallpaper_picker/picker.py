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
from .library import ALL_BRANDS, COUNTED, FOUND, Library
from .model import ART, CAR, OWN, RENDER, THRESHOLD, Model, ModelError
from .model_setup import ModelSetup
from .site import DAY, NotFound, Site, SiteError
from .sizes import best_first, sharpness
from .wsupercars import WSupercars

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
MOST_FILTERS = 20              # of the user's own
COPIES = {"approved": "Same photo as one you approved", "rejected": "Same photo as one you rejected",
          "skipped": "Same photo as one you rejected",
          "new": "Same photo as another one"}
REASONS = {"white": "White background", "no car": "No real car", "art": "Looks like art", "render": "Looks like a render"}


class Picker:
    def __init__(self, data: Path, sites: list[Site], model: Model, default_folder: Path, home: Path | None = None,
                 runtime: Path | None = None):
        """`home` is the app's folder, if it may be moved. Folders and files inside it are remembered from there."""
        self.home = home
        self.thumbs = data / "thumbs"
        self.thumbs.mkdir(parents=True, exist_ok=True)
        self.sites = {site.name: site for site in sites}
        self.library = Library(data / "library.db", mixed=" ".join(site.name for site in sites if site.mixed))
        self.looks = {wallpaper: looks.from_text(look) for wallpaper, look in self.library.looks().items()}
        self.model = model
        self.setup = ModelSetup(model, runtime, when_tested=self._tested)
        self.default_folder = default_folder
        self.loaded = 0            # requests made for the review page since the user last did something
        self.decided: deque[float] = deque(maxlen=AHEAD)  # when the last decisions were made
        self.last_turn: dict[str, float] = {}  # when something was last loaded from each website
        self.failures = Counter()  # failed tries per wallpaper since the app started
        self.problem: str | None = None
        self.stopping = False
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self._set_up_sites()
        if self.library.settings()["only_photos"] is None and model.installed:
            self.library.change_settings({"only_photos": True})

    def start(self) -> None:
        self._use_model()
        self.thread.start()

    def stop(self) -> None:
        self.stopping = True
        self.wake.set()
        self.setup.close()
        if self.thread.is_alive():
            self.thread.join(5)
        self.model.stop()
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
        return self._model_wanted() and self.model.state in ("starting", "on")

    def _model_wanted(self) -> bool:
        settings = self.library.settings()
        return (settings["hide_renders"] or bool(settings["only_photos"] and any(site.mixed for site in self._chosen("review")))
                or any(one["used"] and one["kind"] == "picture" for one in self.library.filters()))

    def _chosen(self, view: str) -> list[Site]:
        """The websites that the user wants to see in this list, without those that are not set up yet."""
        without = self.library.settings()["without"].get(view, [])
        return [site for site in self.sites.values()
                if site.name not in without and (site.ready or view in ("approved", "rejected"))]

    def _names(self, view: str) -> list[str]:
        return [site.name for site in self._chosen(view)]

    def state(self) -> dict:
        by_site = self.library.counts(self.model_in_use)
        counts = {name: self._total(by_site, "review", name) for name in COUNTED}
        for view in ("hidden", "approved", "rejected"):  # the user can choose other websites there
            counts[view] = self._total(by_site, view, view)
        found = {view: {name: self._total(by_site, view, name) for name in FOUND} for view in ("review", "hidden")}
        filtering = self._filtering(by_site)
        settings = self.library.settings()
        without, key = settings.pop("without"), settings.pop("alphacoders_key")
        return {
            "counts": counts | self.library.saving(),
            "found": found,  # by the filters
            "brands": self.library.brands(),
            "settings": settings | {"folder": str(self.folder), "has_alphacoders_key": bool(key),
                                    "only_photos": bool(settings["only_photos"])},
            "websites": [{"name": site.name, "title": site.title, "mixed": site.mixed, "ready": site.ready}
                         for site in self.sites.values()],
            "without": {view: without.get(view, []) for view in VIEWS},
            "filtering": filtering,
            "loading": "ready" if counts["review"] >= BATCH else filtering,
            "trouble": " ".join([site.trouble for site in self._chosen("review") if site.rest_left()]) or self.problem,
            "model": {"state": self.model.state, "detail": self.model.detail},
            "setup": self.setup.state(),
            "filters": self._filters(),
            "batch": BATCH,
            "ahead": self.ahead,
            "unattended": UNATTENDED,
            "version": __version__,
            "own_folder": self.home and str(self.home / "Wallpapers"),  # offered in Settings
        }

    def _filters(self) -> list[dict]:
        filters = self.library.filters()
        hidden = self.library.hidden_by_filter(self._names("review")) if any(one["used"] for one in filters) else {}
        return [one | {"keep": bool(one["keep"]), "used": bool(one["used"]), "hidden": hidden.get(one["id"], 0)} for one in filters]

    def _total(self, by_site: dict, view: str, *names: str) -> int:
        return sum(by_site.get(site, {}).get(name, 0) for site in self._names(view) for name in names)

    def _filtering(self, by_site: dict) -> str:
        """What loading and filtering are doing: working, or why not."""
        if self._total(by_site, "review", "review") >= self.ahead:
            return "resting"
        unscored = self._total(by_site, "review", "unscored")
        if unscored and self.model.state == "starting":
            return "waiting"
        unfinished = [site for site in self._chosen("review") if not self._is_finished(site, by_site)]
        if not unfinished and not unscored:
            return "finished"
        if self.loaded >= UNATTENDED and not unscored:
            return "paused"
        return "working" if unscored or any(not site.rest_left() for site in unfinished) else "waiting"

    def _is_finished(self, site: Site, by_site: dict) -> bool:
        progress = self.library.progress(site.name, self.library.settings()["brand"])
        return bool(progress and progress["finished"] and not by_site.get(site.name, {}).get("unseen"))

    def cards(self, view: str, limit: int) -> list[dict]:
        screen, settings = self.screen, self.library.settings()
        own = {one["id"]: _own_reason(one) for one in self.library.filters()}
        cards = []
        for w in self.library.cards(view, limit, self._names(view), self.model_in_use):
            size, site = _saved_size(w) or best_first(w["sizes"], screen, settings["highest"])[0], self.sites[w["site"]]
            cards.append({
                "id": w["id"], "title": w["title"], "link": w["link"], "decision": w["decision"],
                "reason": (COPIES[w["copy_of"]] if w["reason"] == "copy" else own.get(w["own"]) if w["reason"] == "own"
                           else REASONS.get(w["reason"])),
                "car": w["car"], "opened": bool(w["opened"]), "others": w["others"], "site": site.title, "group": site.group,
                "size": size, "small": sharpness(size, screen) < 1, "saved": bool(w["file"]), "problem": w["problem"],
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
            if name in ("hide_white", "hide_renders", "only_photos", "highest"):
                valid = isinstance(value, bool)
            elif name == "without":  # {list: [websites to leave out of it]}, only for the lists that change
                valid = (isinstance(value, dict) and set(value) <= set(VIEWS)
                         and all(isinstance(names, list) and all(name in self.sites for name in names) for names in value.values()))
            elif name == "alphacoders_key":
                valid = value is None or isinstance(value, str) and re.fullmatch(r"[\x21-\x7e]{8,200}", value)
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
                                  "screen": "Enter the width and height of your screen in pixels.",
                                  "alphacoders_key": "That does not look like a key of Alpha Coders."}.get(name, "Unknown setting."))
        if "folder" in changes:
            try:
                Path(changes["folder"]).mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise ValueError(f"That folder cannot be used: {error.strerror}.") from error
            folder = Path(changes["folder"])
            changes["folder"] = None if folder == self.default_folder else self._remember(folder)
        if "without" in changes:
            changes["without"] = self.library.settings()["without"] | changes["without"]
        new_screen = "screen" in changes and changes["screen"] != self.library.settings()["screen"]
        self.library.change_settings(changes)
        self._set_up_sites()
        if new_screen:
            for site in self.sites.values():
                if site.mixed:  # these are asked only for wallpapers that are large enough
                    self.library.read_again(site.name)
        if {"hide_renders", "only_photos", "without"} & set(changes):
            self._use_model()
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
        self._use_model()
        self.carry_on()

    def change_model(self, action: str) -> None:
        """Set up the model, or remove it."""
        if action in ("start", "anyway"):
            self.setup.start(anyway=action == "anyway")
        elif action == "pause":
            self.setup.pause()
        elif action == "test":
            self.setup.test()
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
        if self._model_wanted():
            self.model.start()  # it usually still runs after the test
        else:
            self.model.stop()
        self.carry_on()

    def _set_up_sites(self) -> None:
        settings = self.library.settings()
        for site in self.sites.values():
            site.set_up(settings)

    def retry_saving(self) -> None:
        self.failures.clear()
        self.library.retry_saving()
        self.carry_on()

    def carry_on(self) -> None:
        """The user did something, so loading ahead may continue."""
        self.loaded = 0
        self.wake.set()

    def _use_model(self) -> None:
        if self._model_wanted():
            if self.setup.busy and not self.model.installed:
                return
            self.model.start()
            if self.model.state == "missing":
                self.library.change_settings({"hide_renders": False, "only_photos": None})
        elif self.model.state != "missing" and not self.setup.busy:  # that message stays, because it explains why the box
            self.model.stop()                                        # cannot be ticked. And the setup may be testing the model

    # ---------- The background loop ----------

    def _run(self) -> None:
        while not self.stopping:
            busy = False
            try:
                busy = self.step()
                self.problem = None
            except ModelError:
                busy = True  # the model keeps its own message for the page
            except Exception as error:  # keep the app alive, but do not hide what happened
                traceback.print_exc()
                self.problem = f"Something went wrong: {error}"
            if not busy:
                self.wake.wait(self._nap())
                self.wake.clear()

    def _nap(self) -> float | None:
        """Seconds until there may be something to do. None: until the user does something."""
        if self.model.state == "starting":
            return 0.5
        return min(filter(None, (site.rest_left() for site in self.sites.values())), default=5 if self.problem else None)

    def step(self) -> bool:
        """Do the next useful thing, at most one request to a website. False if there is nothing to do."""
        if self._recognise_one() or self._score_one():
            return True
        brand = self.library.settings()["brand"]
        sites = [site for site in self._chosen("review") if not site.rest_left()]
        if any(self._try(site, self._refresh_lists, brand) for site in sites):
            return True
        by_site = self.library.counts(self.model_in_use)
        ready = self._total(by_site, "review", "review", "unscored")
        following = self._total(by_site, "review", "following")

        def ready_of(site):
            return sum(by_site.get(site.name, {}).get(name, 0) for name in ("review", "unscored"))
        # They take turns. Each has a share of the page ready, also if another one has a long queue
        sites.sort(key=lambda site: self.last_turn.get(site.name, 0))
        behind = [site for site in sites if ready_of(site) < BATCH // len(sites)]

        def load(which, **how):
            return any(self._try(site, self._load, brand, **how) for site in which)
        return ((following < FOLLOWING and load(sites, opened=True)) or load(behind) or (ready < BATCH and load(sites))
                or self._save_one() or (ready < self.ahead and load(sites)))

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
        """Ask the model about one thumbnail. As soon as one answer sets it aside, the other questions are not needed."""
        if not self.model_in_use or self.model.refresh() != "on":
            return False
        wallpaper = self.library.next_unscored(self._names("review"))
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

    def _refresh_lists(self, site: Site, brand: int) -> bool:
        """Now and then, look for new brands and for new cars at the top of the list."""
        if isinstance(site, WSupercars) and time.time() - self.library.settings().get("brands_read", 0) > BRANDS_AFTER:
            self.library.set_brands(site.brands())
            self.library.change_settings({"brands_read": time.time()})
            return True
        progress = self.library.progress(site.name, brand)
        if not progress or not progress["newest"] or (time.time() - progress["checked"] < NEW_CARS_AFTER and not progress["checking"]):
            return False
        page = site.newer(self._brand(brand), progress, self.library.cars_on(site.name, brand, progress["newest"]))
        self.library.add_newer(site.name, brand, page.cars, page.last, in_order=isinstance(site, WSupercars))
        return True

    def _brand(self, brand: int) -> dict | None:
        """The brands are those of wsupercars. Other websites are searched for the same name."""
        return next((one for one in self.library.brands() if one["id"] == brand), None)

    def _load(self, site: Site, brand: int, opened: bool = False) -> bool:
        """One request for the review page: a missing thumbnail, or else the next cars on the list.

        `opened`: only a thumbnail, and only of a car that the user is deciding about.
        """
        if self.loaded >= UNATTENDED:
            return False
        self.last_turn[site.name] = time.monotonic()
        wallpaper = self.library.next_without_thumbnail([site.name], opened)
        if wallpaper:
            self._fetch_thumbnail(site, wallpaper)
        elif opened:
            return False
        else:
            progress = self.library.progress(site.name, brand)
            if progress and progress["finished"]:
                return False
            page = site.older(self._brand(brand), progress, progress and self.library.cars_on(site.name, brand, progress["oldest"]))
            self.library.add_older(site.name, brand, page.cars, page.last, in_order=isinstance(site, WSupercars))
        self.loaded += 1
        return True

    def _fetch_thumbnail(self, site: Site, wallpaper: dict) -> None:
        """Fetch the thumbnail once. The same copy is used for the filters and on the page."""
        try:
            data = site.thumbnail(wallpaper["thumb_url"])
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
        wallpaper = self.library.next_to_save([site.name for site in self.sites.values() if not site.rest_left()])
        return bool(wallpaper) and self._try(self.sites[wallpaper["site"]], self._save, wallpaper)

    def _best_picture(self, site: Site, wallpaper: dict) -> tuple[str, str, bytes]:
        """The size, address and contents of the best version that the website really has."""
        for size in best_first(wallpaper["sizes"], self.screen, self.library.settings()["highest"]):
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
        except NotFound as error:
            self.library.not_saved(wallpaper["id"], str(error))
            return True
        except SiteError as error:
            if self._failed_too_often(wallpaper["id"]):
                self.library.not_saved(wallpaper["id"], str(error))
            raise
        try:
            file, was_there = _write(self.folder, _file_name(address), data)
        except OSError as error:
            self.library.not_saved(wallpaper["id"], f"Could not write to {self.folder}: {error.strerror}.")
            return True
        if not self.library.saved(wallpaper["id"], self._remember(file), was_there) and not was_there:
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


def _own_reason(own: dict) -> str:
    """Why one of the user's own filters set a wallpaper aside."""
    if own["kind"] == "title":
        return f"Title without {own['text']}" if own["keep"] else f"Title with {own['text']}"
    return f"Does not show {own['text']}" if own["keep"] else f"Shows {own['text']}"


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
    saved = Path(wallpaper["file"]).stem
    sizes = {Path(_file_name(address)).stem: size for size, address in wallpaper["sizes"].items()}
    return sizes.get(saved) or sizes.get(re.sub(r"-\d+$", "", saved))  # without the number of a second copy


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
