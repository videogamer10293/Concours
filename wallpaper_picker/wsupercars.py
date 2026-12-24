"""Everything that talks to wsupercars.com.

All requests go through Site._get(): one at a time, with a pause after each, so the app
asks for less than a person browsing the same pages would.
"""

from __future__ import annotations

import html
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.robotparser import RobotFileParser

import requests

from . import __version__

NAME = "wsupercars"  # the first part of the ID of every photo from this website
BASE = "https://www.wsupercars.com"
API = BASE + "/wp-json/wp/v2"
HOSTS = {"www.wsupercars.com", "wsupercars.com"}
USER_AGENT = f"wallpaper-picker/{__version__}"
PAUSE = 0.25  # seconds of quiet after every request
CARS_PER_PAGE = 10
DAY = 24 * 60 * 60
# Site categories that are not car brands or collections
NOT_BRANDS = {"main-page", "manufacturer", "no-home", "sort", "uncategorized", "wallpaper"}


class SiteError(Exception):
    """The site cannot be used right now. The message is shown to the user."""


class NotFound(SiteError):
    """The site no longer has this file."""


@dataclass
class Car:
    id: int
    date: str
    title: str
    link: str
    brands: list[int]
    wallpapers: list[tuple[str, str, dict[str, str]]]  # (photo ID, thumbnail address, {"3840x2160": address})


class Site:
    def __init__(self, session: requests.Session | None = None, pause: float = PAUSE):
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.pause = pause
        self.lock = threading.RLock()
        self.next_request = 0.0
        self.rest_until = 0.0
        self.trouble: str | None = None
        self.rules: RobotFileParser | None = None
        self.rules_read = 0.0
        self.recent: OrderedDict[str, bytes] = OrderedDict()

    # ---------- What the app needs ----------

    def brands(self) -> list[tuple[int, str]]:
        found, page, pages = [], 1, 1
        while page <= pages:
            reply = self._get(API + "/categories", {"per_page": 100, "page": page, "_fields": "id,name,slug"})
            found += [(c["id"], html.unescape(c["name"])) for c in _json(reply) if c["slug"] not in NOT_BRANDS]
            pages = int(reply.headers.get("X-WP-TotalPages", 1))
            page += 1
        return sorted(found, key=lambda brand: brand[1].lower())

    def cars(self, brand: int = 0, older_than: str | None = None, newer_than: str | None = None,
             seen: list[int] | None = None) -> list[Car]:
        """One page of cars: the newest ones, or those next to a date already reached.

        Many car pages share the same timestamp. So the date itself is included in the
        search, and the cars already `seen` on that date are left out by id. Searching
        strictly before or after the date would silently skip the others.
        """
        params = {
            "per_page": CARS_PER_PAGE, "orderby": "date", "order": "desc",
            "_fields": "id,date,title,link,content,categories",
        }
        if brand:
            params["categories"] = brand
        if older_than:
            params["before"] = _shift(older_than, 1)
        if newer_than:
            params["after"] = _shift(newer_than, -1)
            params["order"] = "asc"
        if seen:
            params["exclude"] = ",".join(map(str, seen))
        return [_car(post) for post in _json(self._get(API + "/wallpapers", params))]

    def thumbnail(self, url: str) -> bytes:
        return self._get(url).content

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

    def _get(self, url: str, params: dict | None = None) -> requests.Response:
        with self.lock:
            if self.rest_left():
                raise SiteError(self.trouble)
            self._check_robots_txt(url)
            return self._ask(url, params)

    def _check_robots_txt(self, url: str) -> None:
        if self.rules is None or time.monotonic() - self.rules_read > DAY:
            rules = RobotFileParser()
            try:
                rules.parse(self._ask(BASE + "/robots.txt").text.splitlines())
            except NotFound:
                rules.parse([])
            self.rules, self.rules_read = rules, time.monotonic()
        if not self.rules.can_fetch(USER_AGENT, url):
            raise self._rest(DAY, "wsupercars.com no longer allows apps like this one (robots.txt), so it has stopped.")

    def _ask(self, url: str, params: dict | None = None) -> requests.Response:
        time.sleep(max(0.0, self.next_request - time.monotonic()))
        try:
            reply = self.session.get(url, params=params, timeout=30)
        except requests.RequestException as error:
            raise self._rest(30, "Could not reach wsupercars.com. Trying again in a moment.") from error
        finally:
            self.next_request = time.monotonic() + self.pause

        if reply.status_code == 404:
            raise NotFound("wsupercars.com no longer has this file.")
        if reply.status_code in (429, 503):
            raise self._rest(_retry_after(reply), "wsupercars.com asked for a break. The app will carry on after it.")
        if reply.status_code in (401, 403):
            raise self._rest(60 * 60, "wsupercars.com refused a request, so the app is leaving it alone for an hour.")
        if not reply.ok:
            raise self._rest(30, f"wsupercars.com had a problem (error {reply.status_code}). Trying again in a moment.")
        if not _ours(reply.url):
            raise self._rest(60 * 60, "wsupercars.com redirected to another website, so the app has stopped for now.")
        self.trouble = None
        return reply

    def _rest(self, seconds: float, message: str) -> SiteError:
        self.rest_until = time.monotonic() + seconds
        self.trouble = message
        return SiteError(message)


# ---------- Choosing a size ----------

def best_first(sizes, screen: tuple[int, int], highest: bool = False) -> list[str]:
    """Sizes in order of preference: sharp enough for the screen, then least cropped, then biggest.

    With `highest`, the one with the most pixels always comes first.
    """
    def score(size: str):
        width, height = _pixels(size)
        shape = (width / height) / (screen[0] / screen[1])
        fit = min(sharpness(size, screen), 1), min(shape, 1 / shape), width * height
        return (width * height, *fit) if highest else fit
    return sorted(sizes, key=score, reverse=True)


def sharpness(size: str, screen: tuple[int, int]) -> float:
    """1 or more means the picture fills the screen without being enlarged."""
    width, height = _pixels(size)
    return min(width / screen[0], height / screen[1])


def _pixels(size: str) -> tuple[int, int]:
    width, height = size.split("x")
    return int(width), int(height)


# ---------- Reading the site's answers ----------

class _DesktopWallpapers(HTMLParser):
    """Finds each desktop wallpaper on a car page: its thumbnail and its download sizes.

    Ultrawide and phone versions are on the same page but in other folders, and are skipped.
    """

    def __init__(self):
        super().__init__()
        self.found: list[tuple[str, dict[str, str]]] = []
        self.sizes: dict[str, str] | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        source, target = attrs.get("src") or "", attrs.get("href") or ""
        if tag == "img" and "/thumbnails" in source:
            self.sizes = None
            if "/thumbnails/" in source and _ours(source):
                self.sizes = {}
                self.found.append((source, self.sizes))
        elif tag == "a" and self.sizes is not None and "car-wallpaper-download" in target:
            query = parse_qs(urlsplit(target).query)
            size = re.sub(r"\s", "", query.get("res", [""])[0].lower())
            picture = query.get("pic", [""])[0]
            if re.fullmatch(r"[1-9]\d{2,4}x[1-9]\d{2,4}", size) and "/wallpapers-regular/" in picture and _ours(picture):
                self.sizes[size] = picture


def photo_id(thumb: str) -> str:
    """The ID of a photo: the website, and the name that the website itself uses. It stays the same if addresses change.

    For example wsupercars:Ferrari/2026-Ferrari-CZ26-001. Another website would start with its own name.
    """
    return f"{NAME}:{unquote(urlsplit(thumb).path).partition('/thumbnails/')[2].rsplit('.', 1)[0]}"


def _car(post: dict) -> Car:
    page = _DesktopWallpapers()
    page.feed(post["content"]["rendered"])
    return Car(
        id=post["id"], date=post["date"], title=html.unescape(post["title"]["rendered"]), link=post["link"],
        brands=post["categories"], wallpapers=[(photo_id(thumb), thumb, sizes) for thumb, sizes in page.found if sizes],
    )


def _json(reply: requests.Response) -> list:
    try:
        return reply.json()
    except ValueError as error:
        raise SiteError("wsupercars.com sent an answer the app does not understand.") from error


def _ours(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname in HOSTS


def _shift(date: str, seconds: int) -> str:
    return (datetime.fromisoformat(date) + timedelta(seconds=seconds)).isoformat()


def _retry_after(reply: requests.Response) -> float:
    try:
        return min(max(float(reply.headers.get("Retry-After", 60)), 5), DAY)
    except ValueError:  # the header can also be a date
        return 60
