"""wsupercars.com: one entry for each car, with several wallpapers in several sizes."""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlsplit

from .site import Car, Page, Site

BASE = "https://www.wsupercars.com"
API = BASE + "/wp-json/wp/v2"
CARS_PER_PAGE = 10
# Site categories that are not car brands or collections
NOT_BRANDS = {"main-page", "manufacturer", "no-home", "sort", "uncategorized", "wallpaper"}


class WSupercars(Site):
    name = "wsupercars"
    title = "wsupercars"
    domain = "wsupercars.com"
    most_empty = CARS_PER_PAGE

    def brands(self) -> list[tuple[int, str]]:
        """The brands that the user can choose from, for all websites."""
        found, page, pages = [], 1, 1
        while page <= pages:
            answer, headers = self._get_json(API + "/categories", {"per_page": 100, "page": page, "_fields": "id,name,slug"})
            found += [(c["id"], html.unescape(c["name"])) for c in answer if c["slug"] not in NOT_BRANDS]
            pages = int(headers.get("X-WP-TotalPages", 1))
            page += 1
        return sorted(found, key=lambda brand: brand[1].lower())

    # Many car pages share the same timestamp. So the date itself is included in the search, and the cars
    # already `seen` on that date are left out by number. Searching strictly before or after the date, or
    # asking for page 2, would silently skip some.

    def older(self, brand, place, seen):
        return self._cars(brand, seen, before=_shift(place["oldest"], 1)) if place else self._cars(brand, [])

    def newer(self, brand, place, seen):
        return self._cars(brand, seen, after=_shift(place["newest"], -1), order="asc")

    def _cars(self, brand: dict | None, seen: list[str], **where) -> Page:
        params = {"per_page": CARS_PER_PAGE, "orderby": "date", "order": "desc",
                  "_fields": "id,date,title,link,content,categories", **where}
        if brand:
            params["categories"] = brand["id"]
        if seen:
            params["exclude"] = ",".join(seen)
        cars = [self._car(post) for post in self._get_json(API + "/wallpapers", params)[0]]
        return Page(cars, last=len(cars) < CARS_PER_PAGE)

    def _car(self, post: dict) -> Car:
        page = _DesktopWallpapers(self._ours)
        page.feed(post["content"]["rendered"])
        self._expect_pictures(any(sizes for _, sizes in page.found))
        return Car(
            number=str(post["id"]), date=post["date"], title=html.unescape(post["title"]["rendered"]), link=post["link"],
            brands=post["categories"], wallpapers=[(photo_id(thumb), thumb, sizes) for thumb, sizes in page.found if sizes],
        )


class _DesktopWallpapers(HTMLParser):
    """Finds each desktop wallpaper on a car page: its thumbnail and its download sizes.

    Ultrawide and phone versions are on the same page but in other folders, and are skipped.
    """

    def __init__(self, ours):
        super().__init__()
        self.ours = ours
        self.found: list[tuple[str, dict[str, str]]] = []
        self.sizes: dict[str, str] | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        source, target = attrs.get("src") or "", attrs.get("href") or ""
        if tag == "img" and "/thumbnails" in source:
            self.sizes = None
            if "/thumbnails/" in source and self.ours(source):
                self.sizes = {}
                self.found.append((source, self.sizes))
        elif tag == "a" and self.sizes is not None and "car-wallpaper-download" in target:
            query = parse_qs(urlsplit(target).query)
            size = re.sub(r"\s", "", query.get("res", [""])[0].lower())
            picture = query.get("pic", [""])[0]
            if re.fullmatch(r"[1-9]\d{2,4}x[1-9]\d{2,4}", size) and "/wallpapers-regular/" in picture and self.ours(picture):
                self.sizes[size] = picture


def photo_id(thumb: str) -> str:
    """The ID of a photo: the website, and the name that the website itself uses. It stays the same if addresses change.

    For example wsupercars:Ferrari/2026-Ferrari-CZ26-001. Other websites start with their own name.
    """
    return f"{WSupercars.name}:{unquote(urlsplit(thumb).path).partition('/thumbnails/')[2].rsplit('.', 1)[0]}"


def _shift(date: str, seconds: int) -> str:
    return (datetime.fromisoformat(date) + timedelta(seconds=seconds)).isoformat()
