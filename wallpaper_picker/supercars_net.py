"""supercars.net: its photo galleries, wallpapers, motorsport reports, and other posts with a gallery. Each is one entry."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from .site import Car, Page, Site

API = "https://www.supercars.net/blog/wp-json/wp/v2"
# The site's own categories: Photo Galleries, Wallpapers, Motorsport & Racing, Vintage Races & Rallies, Motorsport Moments
WITH_PHOTOS = (13, 2335, 261, 13063, 12314)
BRANDS = 5            # the category that has a category for each brand in it
MEMBERS_ONLY = 11272
FOR_MEMBERS = re.compile(r"\b(subscribers?|members?)[ -]only\b", re.I)  # not all of them are in that category
POSTS = 5             # to read at a time from each list. Some galleries have over 200 photos
GALLERY = 5           # a post outside the photo categories counts as a gallery from this many photos
NARROWEST = 1400      # older galleries have pictures of 1024 pixels wide, which is too little for any screen
THUMBNAIL = 360       # the narrowest version that is still used as a thumbnail


class SupercarsNet(Site):
    name = "supercars.net"
    title = "Supercars.net"
    domain = "supercars.net"
    group = "gallery"
    most_empty = 30       # in 230 posts there were 4 at most

    def __init__(self, *arguments, **options):
        super().__init__(*arguments, **options)
        self.brand_numbers: dict[str, int | None] = {}

    # The site's firewall refuses every address with "order=" in it. Newest first is the usual order anyway.

    def page(self, brand, number):
        """Some posts of its photo categories, which have the motorsport galleries, and some of all its posts.

        Most of the newer posts with a gallery are not in a photo category, and the motorsport is far down in the list of all.
        """
        lists = [self._posts(which, number) for which in (self._with_photos(brand), self._everything(brand)) if which is not None]
        posts = {post["id"]: post for posts, _ in lists for post in posts}  # some are in both
        return Page([self._gallery(post) for post in posts.values() if self._is_about(brand, post)], last=all(last for _, last in lists))

    def newer(self, brand, place, seen):
        """Everything new is in the list of all posts, so there is no need to read the other one."""
        everything = self._everything(brand)
        posts, last = self._posts(self._with_photos(brand) if everything is None else everything, place["checking"] + 1)
        return Page([self._gallery(post) for post in posts if self._is_about(brand, post)],
                    last or any(post["date"] <= place["newest"] for post in posts))

    def _with_photos(self, brand: dict | None) -> dict:
        return {"categories": ",".join(map(str, WITH_PHOTOS))} | ({"search": brand["name"]} if brand else {})

    def _everything(self, brand: dict | None) -> dict | None:
        if not brand:
            return {}
        number = self._brand_number(brand["name"])
        return {"categories": number} if number else None

    def _posts(self, which: dict, number: int) -> tuple[list[dict], bool]:
        """One page of a list, and whether it is the last. After the end a list is empty, where asking by page is an error."""
        start = (number - 1) * POSTS
        posts, headers = self._get_json(API + "/posts", which | {
            "per_page": POSTS, "offset": start, "categories_exclude": MEMBERS_ONLY, "_fields": "id,date,title,link,content,categories"})
        return posts, start + POSTS >= int(headers.get("X-WP-Total", 0))

    def _is_about(self, brand: dict | None, post: dict) -> bool:
        """A search also finds every report that only mentions the brand."""
        return (not brand or self._brand_number(brand["name"]) in post["categories"]
                or brand["name"].lower() in html.unescape(post["title"]["rendered"]).lower())

    def _brand_number(self, name: str) -> int | None:
        if name not in self.brand_numbers:
            found, _ = self._get_json(API + "/categories", {"parent": BRANDS, "search": name, "per_page": 100, "_fields": "id,name"})
            self.brand_numbers[name] = next((c["id"] for c in found if html.unescape(c["name"]).lower() == name.lower()), None)
        return self.brand_numbers[name]

    def _gallery(self, post: dict) -> Car:
        title = html.unescape(post["title"]["rendered"])
        photos = _Photos(self._ours)
        if not FOR_MEMBERS.search(title):
            photos.feed(post["content"]["rendered"])
            self._expect_pictures(photos.any)
        if len(photos.found) < GALLERY and not set(post["categories"]) & set(WITH_PHOTOS):
            photos.found.clear()
        return Car(number=str(post["id"]), date=post["date"], title=title, link=post["link"],
                   wallpapers=[(f"{self.name}:{name}", thumb, sizes) for name, (thumb, sizes) in photos.found.items()])


class _Photos(HTMLParser):
    """Finds the pictures in a post that could be a wallpaper, and the sizes in which the site has them."""

    def __init__(self, ours):
        super().__init__()
        self.ours = ours
        self.found: dict[str, tuple[str, dict[str, str]]] = {}  # name: (thumbnail, {size: address})
        self.any = False  # also if they are too small for a wallpaper

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag != "img" or not re.fullmatch(r"\d+", attrs.get("width") or "") or not re.fullmatch(r"\d+", attrs.get("height") or ""):
            return
        width, height = int(attrs["width"]), int(attrs["height"])
        if not height or not 1.2 <= width / height <= 2.4:
            return
        versions = {width: attrs.get("src") or ""}  # width: address
        for version in (attrs.get("srcset") or "").split(", "):
            address, _, wide = version.strip().rpartition(" ")
            if re.fullmatch(r"[1-9]\d*w", wide):
                versions[int(wide[:-1])] = address
        versions = {wide: address for wide, address in versions.items()
                    if self.ours(address) and re.search(r"/uploads/.+\.(jpe?g|png)$", address, re.I)}
        self.any |= bool(versions)
        sizes = {f"{wide}x{round(wide * height / width)}": address for wide, address in versions.items() if wide >= NARROWEST}
        if sizes:
            thumb = versions[min(wide for wide in versions if wide >= THUMBNAIL)]
            self.found.setdefault(_name(versions[max(versions)]), (thumb, sizes))


def _name(address: str) -> str:
    """The site's own name for the picture, such as 2026/10/Porsche_Mission_S-31, without what differs between its sizes."""
    name = unquote(urlsplit(address).path).partition("/uploads/")[2].rsplit(".", 1)[0]
    return re.sub(r"-(scaled|\d+x\d+)$", "", name)
