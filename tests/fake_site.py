"""Stand-ins for the websites, so the tests never touch the real ones."""

import io
import json
import random
import re
from collections import Counter
from functools import lru_cache

import requests
from PIL import Image, ImageDraw

from wallpaper_picker.wsupercars import BASE

SIZES = ("1920x1080", "2560x1600", "3840x2160")
FERRARI, PORSCHE = 11, 12


def picture(background, size=(390, 244), car=(150, 20, 20)) -> bytes:
    image = Image.new("RGB", size, background)
    width, height = size
    ImageDraw.Draw(image).rectangle([width * 0.3, height * 0.5, width * 0.7, height * 0.8], fill=car)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()


DARK = picture((40, 45, 50))


@lru_cache(maxsize=None)
def photo(number, position, size=(390, 244), quality=90) -> bytes:
    """A picture that looks different for every wallpaper."""
    blocks = Image.new("RGB", (8, 5))
    blocks.putdata([tuple(random.Random(f"{number}-{position}-{n}").choices(range(10, 190), k=3)) for n in range(40)])
    out = io.BytesIO()
    blocks.resize(size, Image.BICUBIC).save(out, "JPEG", quality=quality)
    return out.getvalue()


@lru_cache(maxsize=None)
def white_photo(number, position) -> bytes:
    image = Image.new("RGB", (390, 244), (250, 250, 250))
    place = random.Random(f"{number}-{position}")
    car_size = place.randrange(110, 180), place.randrange(50, 100)
    corner = place.randrange(45, 345 - car_size[0]), place.randrange(35, 210 - car_size[1])
    image.paste(Image.open(io.BytesIO(photo(number, position))).resize(car_size), corner)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()


def car(number, date, brand=FERRARI, wallpapers=3, white=(), sizes=SIZES, copies=None):
    """`copies` says which wallpapers show the photo of another one: {position: (car number, position)}."""
    return {"id": number, "date": date, "brand": brand, "wallpapers": wallpapers, "white": set(white), "sizes": sizes,
            "copies": copies or {}}


class FakeSession:
    """Answers like the site does and keeps a list of everything that was asked."""

    def __init__(self, cars, robots="User-agent: *\nContent-Signal: search=yes,ai-train=no,use=reference\nAllow: /\n"):
        self.headers = {}
        self.cars = list(cars)
        random.Random(1).shuffle(self.cars)  # cars with the same date come in no useful order
        self.robots = robots
        self.asked = []
        self.broken = {}  # part of an address -> status code to answer with
        self.answer_headers = {}
        self.real_sizes = False  # whether the large pictures are as large as they should be

    def count(self, part) -> int:
        return sum(part in url for url in self.asked)

    def repeated(self, part) -> list:
        return [url for url, times in Counter(self.asked).items() if part in url and times > 1]

    def get(self, url, params=None, timeout=None, stream=False):
        self.asked.append(url)
        status = next((code for part, code in self.broken.items() if part in url), 200)
        body, headers = b"", dict(self.answer_headers)
        if status == 200:
            if url.endswith("/robots.txt"):
                body = self.robots.encode()
            elif url.endswith("/categories"):
                headers["X-WP-TotalPages"] = "1"
                body = json.dumps([{"id": FERRARI, "name": "Ferrari", "slug": "ferrari"},
                                   {"id": PORSCHE, "name": "Porsche &amp; friends", "slug": "porsche"},
                                   {"id": 13, "name": "Sort", "slug": "sort"}]).encode()
            elif url.endswith("/wallpapers"):
                body = json.dumps([self._post(c) for c in self._search(params)]).encode()
            else:
                number, position = map(int, re.findall(r"\d+", url.rsplit("/", 1)[1])[:2])
                found = next(c for c in self.cars if c["id"] == number)
                if position in found["white"]:
                    body = white_photo(number, position)
                elif position in found["copies"]:  # the same photo, but not the same file
                    body = photo(*found["copies"][position], size=(300, 188), quality=70)
                elif self.real_sizes and "/wallpapers-" in url:
                    height = int(url.rsplit("-", 1)[1].split(".")[0])
                    body = photo(number, position, size=next(size for size in (tuple(map(int, one.split("x"))) for one in found["sizes"]) if size[1] == height))
                else:
                    body = photo(number, position)
        reply = requests.Response()
        reply.status_code, reply._content, reply._content_consumed, reply.url = status, body, True, url
        reply.headers.update(headers)
        return reply

    def _search(self, params):
        left_out = set(map(int, filter(None, params.get("exclude", "").split(","))))
        found = [c for c in self.cars if c["id"] not in left_out
                 and params.get("categories") in (None, c["brand"])
                 and c["date"] < params.get("before", "9")
                 and c["date"] > params.get("after", "0")]
        found.sort(key=lambda c: c["date"], reverse=params["order"] == "desc")
        return found[:params["per_page"]]

    def _post(self, c):
        boxes = "".join(box("thumbnails", "wallpapers-regular", c, n, c["sizes"]) for n in range(c["wallpapers"]))
        boxes += box("thumbnails-wide", "wallpapers-wide", c, 0, ["3440x1440"])
        boxes += box("thumbnails-phone", "wallpapers-phone", c, 0, ["1080x2400"])
        return {"id": c["id"], "date": c["date"], "title": {"rendered": f"Car {c['id']} &#8211; GT"},
                "link": f"{BASE}/wallpapers/car-{c['id']}/", "content": {"rendered": boxes}, "categories": [c["brand"], 141]}


def box(thumbs, pictures, c, n, sizes):
    links = "".join(
        f'<li><a class="R16by9" href="{BASE}/car-wallpaper-download/?title=Car%20{c["id"]}&#038;res={size.replace("x", "%20x%20")}'
        f'&#038;pic={BASE}/{pictures}/Brand/{c["id"]}-{n}-{size.split("x")[1]}.jpg">{size}</a></li>' for size in sizes)
    return (f'<div class="wallpaper-box ext"><div class="thumb"><img src="{BASE}/{thumbs}/Brand/{c["id"]}-{n}.jpg" width="390">'
            f'<a class="car-link" href="{BASE}/wallpapers/x/"></a></div><ul>{links}</ul></div>')


class FakeAnswers:
    """Answers the requests of the other websites. `pages` is what a subclass makes its answers from, newest first."""

    def __init__(self, photos=()):
        self.headers = {}
        self.photos = list(photos)  # (number, date)
        self.asked = []             # (address, parameters)
        self.status = 200
        self.down = False

    def get(self, url, params=None, timeout=None, stream=False):
        self.asked.append((url, params or {}))
        if self.down:
            raise requests.ConnectionError(f"could not reach {url} with {params}")
        reply = requests.Response()
        reply.url, reply.status_code, reply._content_consumed = url, self.status, True
        if url.endswith("/robots.txt"):
            reply.status_code, reply._content = 200, b"User-agent: *\nAllow: /\n"
        elif url.endswith((".jpg", ".webp")):
            reply._content = photo(url.rsplit("/", 1)[1].split(".")[0], type(self).__name__)
        else:
            reply._content = json.dumps(self.answer(url, params)).encode()
        return reply

    def lists(self):
        return [params for _, params in self.asked if params]

    def pictures(self):
        return [url for url, _ in self.asked if url.endswith((".jpg", ".webp"))]


class FakeWallhaven(FakeAnswers):
    def answer(self, url, params):
        start = 24 * (params["page"] - 1)
        return {"meta": {"last_page": max(1, -(-len(self.photos) // 24))}, "data": [{
            "id": number, "url": f"https://wallhaven.cc/w/{number}", "created_at": date.replace("T", " "),
            "resolution": "3840x2160", "file_type": "image/jpeg", "path": f"https://w.wallhaven.cc/full/xx/wallhaven-{number}.jpg",
            "thumbs": {"large": f"https://th.wallhaven.cc/lg/xx/{number}.jpg"}} for number, date in self.photos[start:start + 24]]}


class FakeAlphaCoders(FakeAnswers):
    def answer(self, url, params):
        if params["auth"] != "right-key":
            return {"error": "invalid_auth", "success": False}
        start = 30 * (params["page"] - 1)
        return {"success": True, "page": params["page"], "contents": [{
            "content_id": number, "created": date.replace("T", " "), "name": f"Photo {number}", "file_type": "jpg",
            "width": 3000, "height": 2000, "src": f"https://images8.alphacoders.com/1/{number}.jpg",
            "thumb": f"https://images8.alphacoders.com/1/thumb-350-{number}.webp",
            "url_page": f"https://wall.alphacoders.com/big.php?i={number}"} for number, date in self.photos[start:start + 30]]}


def gallery_picture(name, width=2560, height=1440, versions=(300, 770, 1536)):
    base = f"https://www.supercars.net/blog/wp-content/uploads/2026/10/{name}"
    versions = "".join(f", {base}-{wide}x{round(wide * height / width)}.jpg {wide}w" for wide in versions)
    return f'<img decoding="async" width="{width}" height="{height}" src="{base}-scaled.jpg" srcset="{base}-scaled.jpg {width}w{versions}">'
