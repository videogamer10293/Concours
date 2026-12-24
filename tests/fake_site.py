"""A stand-in for wsupercars.com, so the tests never touch the real site."""

import io
import json
import random
import re
from collections import Counter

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


DARK, WHITE = picture((40, 45, 50)), picture((250, 250, 250))


def car(number, date, brand=FERRARI, wallpapers=3, white=(), sizes=SIZES):
    return {"id": number, "date": date, "brand": brand, "wallpapers": wallpapers, "white": set(white), "sizes": sizes}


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

    def count(self, part) -> int:
        return sum(part in url for url in self.asked)

    def repeated(self, part) -> list:
        return [url for url, times in Counter(self.asked).items() if part in url and times > 1]

    def get(self, url, params=None, timeout=None):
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
                body = WHITE if position in found["white"] else DARK
        reply = requests.Response()
        reply.status_code, reply._content, reply.url = status, body, url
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
