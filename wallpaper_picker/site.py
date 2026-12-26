"""What all websites have in common, above all good manners.

All requests to a website go through Site._get(): one at a time, with a pause after each, so the app
asks for less than a person browsing the same pages would. A browser gets all previews of a page at once.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests

from . import PROJECT, __version__

USER_AGENT = f"concours/{__version__} (+https://github.com/{PROJECT})"  # so a website can see who asks
PAUSE = 0.25           # seconds of quiet after every request
PREVIEW_PAUSE = 0.1    # but these are enough after a small preview...
PREVIEW_EVERY = 0.3    # ...if this long has passed since it was asked for: the time that a slow website takes counts as well
DAY = 24 * 60 * 60


class SiteError(Exception):
    """The site cannot be used right now. The message is shown to the user."""


class NotFound(SiteError):
    """The site no longer has this file."""


@dataclass
class Car:
    """One entry on a website with the photos that belong together: a car, a gallery, or a single photo."""
    number: str  # the website's own number for it
    date: str
    title: str
    link: str
    wallpapers: list[tuple[str, str, dict[str, str]]]  # (photo ID, thumbnail address, {"3840x2160": address})
    brands: list[int] = field(default_factory=list)


@dataclass
class Page:
    cars: list[Car]
    last: bool  # there is nothing after it


class Site:
    name = ""             # the first part of the ID of every photo from this website. It must never change
    title = ""            # for the user
    domain = ""           # pictures and answers may only come from here
    group = "car"         # what the photos that belong together are: a car, a gallery or a single photo
    mixed = False         # it also has art and pictures of other things, which the model can set aside
    api = ""              # requests that start with this...
    api_pause = PAUSE     # ...are followed by a longer pause

    def __init__(self, session: requests.Session | None = None, pause: float | None = None):
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.pause = PAUSE if pause is None else pause
        self.preview_pause, self.preview_every = PREVIEW_PAUSE, PREVIEW_EVERY
        if pause is not None:
            self.api_pause = self.preview_pause = self.preview_every = pause
        self.lock = threading.RLock()
        self.next_request = 0.0
        self.rest_until = 0.0
        self.trouble: str | None = None
        self.rules: dict[str, tuple[float, RobotFileParser]] = {}  # by host: when they were read, and robots.txt itself
        self.memory = None  # the library, which keeps them until the next start
        self.recent: OrderedDict[str, bytes] = OrderedDict()

    # ---------- What the app needs ----------

    @property
    def ready(self) -> bool:
        """False if the user has to do something first, such as entering a key."""
        return True

    def set_up(self, settings: dict) -> None:
        """Take what this website needs from the user's settings."""

    def page(self, brand: dict | None, number: int) -> Page:
        """One page of the website's list, newest first. The first page has number 1."""
        raise NotImplementedError

    def older(self, brand: dict | None, place: dict | None, seen: list[str]) -> Page:
        """The next cars after those that were read. `place` is how far that is, `seen` are the cars on its last date.

        If new cars were added at the top meanwhile, the pages overlap, so nothing is missed.
        """
        return self.page(brand, (place["pages"] if place else 0) + 1)

    def newer(self, brand: dict | None, place: dict, seen: list[str]) -> Page:
        """Cars that are new on the site. After the last page of them, the list is up to date again."""
        page = self.page(brand, place["checking"] + 1)
        page.last |= any(car.date <= place["newest"] for car in page.cars)
        return page

    def thumbnail(self, url: str) -> bytes:
        return self._get(url, preview=True).content

    def picture(self, url: str) -> bytes:
        """A full-size file. The last few are kept, so undoing and approving again is not a second download."""
        with self.lock:
            if url not in self.recent:
                self.recent[url] = self._get(url).content
                while len(self.recent) > 5:
                    self.recent.popitem(last=False)
            return self.recent[url]

    def rest_left(self) -> float:
        """Seconds until the app may contact the site again."""
        return max(0.0, self.rest_until - time.monotonic())

    # ---------- Good manners ----------

    def _get(self, url: str, params: dict | None = None, preview: bool = False) -> requests.Response:
        with self.lock:
            if self.rest_left():
                raise SiteError(self.trouble)
            if not self._ours(url):
                raise NotFound(f"This address does not belong to {self.title}.")
            self._check_robots_txt(url)
            return self._ask(url, params, preview)

    def _get_json(self, url: str, params: dict | None = None) -> tuple:
        """The answer, and the headers it came with."""
        reply = self._get(url, params)
        try:
            return reply.json(), reply.headers
        except ValueError as error:
            raise self._rest(30, f"{self.title} sent an answer the app does not understand.") from error

    def _check_robots_txt(self, url: str) -> None:
        host = urlsplit(url).netloc
        read, rules = self.rules.get(host, (0.0, None))
        if rules is None or not 0 <= time.time() - read < DAY:
            read, text = self.memory and self.memory.robots(host) or (0.0, "")
            if not 0 <= time.time() - read < DAY:
                try:
                    text = self._ask(f"https://{host}/robots.txt").text
                except NotFound:
                    text = ""
                read = time.time()
                if self.memory:
                    self.memory.keep_robots(host, read, text)
            rules = RobotFileParser()
            rules.parse(text.splitlines())
            self.rules[host] = read, rules
        if not rules.can_fetch(USER_AGENT, url):
            raise self._rest(DAY, f"{self.title} no longer allows apps like this one (robots.txt), so it has stopped there.")

    def _ask(self, url: str, params: dict | None = None, preview: bool = False) -> requests.Response:
        time.sleep(max(0.0, self.next_request - time.monotonic()))
        asked = time.monotonic()
        try:
            reply = self.session.get(url, params=params, timeout=30)
        except requests.RequestException:
            # Without the original error, because its text has the whole address, and that can have the user's key
            raise self._rest(30, f"Could not reach {self.title}. Trying again in a moment.") from None
        finally:
            answered = time.monotonic()
            if preview:
                self.next_request = max(answered + self.preview_pause, asked + self.preview_every)
            else:
                self.next_request = answered + (self.api_pause if self.api and url.startswith(self.api) else self.pause)

        if reply.status_code == 404:
            raise NotFound(f"{self.title} no longer has this file.")
        if reply.status_code in (429, 503):
            raise self._rest(_retry_after(reply), f"{self.title} asked for a break. The app will carry on after it.")
        if reply.status_code in (401, 403):
            raise self._rest(60 * 60, self._refused())
        if not reply.ok:
            raise self._rest(30, f"{self.title} had a problem (error {reply.status_code}). Trying again in a moment.")
        if not self._ours(reply.url):
            raise self._rest(60 * 60, f"{self.title} redirected to another website, so the app has stopped there for now.")
        self.trouble = None
        return reply

    def _refused(self) -> str:
        return f"{self.title} refused a request, so the app is leaving it alone for an hour."

    def _rest(self, seconds: float, message: str) -> SiteError:
        self.rest_until = time.monotonic() + seconds
        self.trouble = message
        return SiteError(message)

    def _ours(self, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.hostname or ""
        return parts.scheme == "https" and (host == self.domain or host.endswith("." + self.domain))


def _retry_after(reply: requests.Response) -> float:
    try:
        return min(max(float(reply.headers.get("Retry-After", 60)), 5), DAY)
    except ValueError:  # the header can also be a date
        return 60
