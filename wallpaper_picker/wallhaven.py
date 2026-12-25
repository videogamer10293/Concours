"""wallhaven.cc: wallpapers that its users uploaded, through its official API (https://wallhaven.cc/help/api)."""

from __future__ import annotations

from .site import Car, Page, Site

API = "https://wallhaven.cc/api/"
# Tags of pictures that are not photos of real cars. Leaving them out here saves loading them at all
NOT_PHOTOS = ("render", "CGI", "digital art", "artwork", "AI art", "video games", "Forza", "Gran Turismo", "Need for Speed",
              "Grand Theft Auto", "model cars", "toys")


class Wallhaven(Site):
    name = "wallhaven"
    title = "Wallhaven"
    domain = "wallhaven.cc"
    group = "photo"
    mixed = True
    api = API
    api_pause = 1.5  # it allows 45 of these requests a minute
    smallest = "1920x1080"

    def set_up(self, settings):
        self.smallest = "x".join(map(str, settings["screen"] or (1920, 1080)))

    def page(self, brand, number):
        answer, _ = self._get_json(API + "v1/search", {
            "q": " ".join(["+car", *([f'+"{brand["name"]}"'] if brand else []), *(f'-"{tag}"' for tag in NOT_PHOTOS)]),
            "categories": "100", "purity": "100",  # general pictures, and only those that are safe for work
            "atleast": self.smallest, "ratios": "16x9,16x10,3x2", "sorting": "date_added", "order": "desc", "page": number,
        })
        cars = [Car(
            number=found["id"], date=found["created_at"].replace(" ", "T"), title=f"Photo {found['id']}", link=found["url"],
            wallpapers=[(f"{self.name}:{found['id']}", found["thumbs"]["large"], {found["resolution"]: found["path"]})],
        ) for found in answer["data"] if found["file_type"] in ("image/jpeg", "image/png")]
        return Page(cars, last=number >= answer["meta"]["last_page"])
