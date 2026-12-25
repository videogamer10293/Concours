"""Alpha Coders (Wallpaper Abyss), through its official API (https://api.alphacoders.com/api/instructions).

Everyone needs a key of their own, which is free for personal use.
"""

from __future__ import annotations

from .site import Car, Page, Site

API = "https://api.alphacoders.com/"
PER_PAGE = 30
MOST_PAGES = 200  # for a personal key


class AlphaCoders(Site):
    name = "alphacoders"
    title = "Alpha Coders"
    domain = "alphacoders.com"
    group = "photo"
    mixed = True
    api = API
    api_pause = 2.1  # it allows 30 of these requests a minute, and 500 a day
    key: str | None = None
    smallest = (1920, 1080)

    @property
    def ready(self):
        return bool(self.key)

    def set_up(self, settings):
        if settings["alphacoders_key"] != self.key:
            self.key = settings["alphacoders_key"]
            self.rest_until, self.trouble = 0.0, None  # the old key may have been the trouble
        self.smallest = settings["screen"] or (1920, 1080)

    def page(self, brand, number):
        width, height = self.smallest
        answer, _ = self._get_json(API + "4.0/search", {
            "auth": self.key, "term": brand["name"] if brand else "car", "content_type": "wallpaper", "sort": "newest",
            "width": width, "height": height, "operator": "min", "min_ratio": 1.45, "max_ratio": 1.85, "page": number,
        })
        if not answer.get("success"):
            wrong_key = answer.get("error") == "invalid_auth"
            raise self._rest(60 * 60, self._refused() if wrong_key else "Alpha Coders could not answer. Trying again in an hour.")
        found = answer["contents"]
        cars = [Car(
            number=str(one["content_id"]), date=one["created"].replace(" ", "T"),
            title=one["name"] or f"Alpha Coders {one['content_id']}", link=one["url_page"],
            wallpapers=[(f"{self.name}:{one['content_id']}", one["thumb"], {f"{one['width']}x{one['height']}": one["src"]})],
        ) for one in found if one["file_type"] in ("jpg", "jpeg", "png")]
        return Page(cars, last=len(found) < PER_PAGE or number >= MOST_PAGES)

    def _refused(self):
        return "Alpha Coders did not accept your key. Check it in Settings."
