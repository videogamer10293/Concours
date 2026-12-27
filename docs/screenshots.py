"""Makes the pictures for the README, with drawn cars, so that nobody's photos are in them.

    python docs/screenshots.py

It needs the app's own requirements, `pip install playwright`, and Microsoft Edge. No website is contacted.
"""

import json
import random
import re
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.fake_site import box  # noqa: E402
from wallpaper_picker.alphacoders import AlphaCoders  # noqa: E402
from wallpaper_picker.model import Model  # noqa: E402
from wallpaper_picker.picker import Picker  # noqa: E402
from wallpaper_picker.server import Server  # noqa: E402
from wallpaper_picker.supercars_net import SupercarsNet  # noqa: E402
from wallpaper_picker.wallhaven import Wallhaven  # noqa: E402
from wallpaper_picker.wsupercars import BASE, WSupercars  # noqa: E402

NAMES = ["Aurora GT", "Vento S", "Corsaro 12", "Meridian Coupé", "Falke RS", "Lumen E", "Tramonto Spider", "Nordwind 90", "Costa Rally",
         "Silverline V8", "Kestrel Turbo", "Marea Prototype", "Zephyr 300", "Bora Classic", "Alpenglow GT"]
PAINTS = ["#c8202c", "#e8a317", "#1f6fb8", "#e9ecef", "#2f9e64", "#22262b", "#e2571e", "#7a4fb5", "#6fa8c9", "#a9adb3", "#8e1b2f", "#18807c"]
# sky above, sky below, ground near the horizon, ground in front, hills
PLACES = [("#1b2440", "#e98a5b", "#3a3036", "#1c181c", "#33283d"), ("#0b1020", "#26365e", "#1a2130", "#0c1018", "#141c33"),
          ("#7fb2dd", "#dcebf5", "#6d7278", "#4b4f55", "#5d7f6a"), ("#2b2f36", "#4a515c", "#30343b", "#191c20", ""),
          ("#f0a35c", "#f7d9a0", "#a0764d", "#6d4c33", "#b56f45"), ("#3f5c56", "#a9c3b2", "#3d4a42", "#222b26", "#2c443b"),
          ("#5a1f3d", "#f0785a", "#40262f", "#1f1318", "#4b1c35"), ("#9fb4c4", "#e4eaee", "#c4ccd2", "#8b959d", "#7f93a3")]
BODIES = [  # outline and windows of a car from the side, 1000 wide
    ("M20 262 C22 222 60 205 150 192 C250 178 300 168 372 126 C430 92 560 82 650 104 C730 124 800 160 880 172 C950 182 980 205 982 250 L980 285 L20 285 Z",
     "M330 172 C385 136 430 118 505 114 L512 168 Z M530 114 C610 112 680 128 742 166 L536 168 Z"),
    ("M18 255 C30 215 90 200 190 186 C270 176 300 150 350 112 C400 78 600 72 690 96 C760 116 800 150 850 168 C930 176 975 190 984 245 L980 285 L20 285 Z",
     "M312 170 C355 128 395 108 480 104 L486 166 Z M506 104 C600 100 670 112 730 164 L510 166 Z"),
    ("M22 258 C26 230 70 214 200 200 C300 190 340 186 400 150 C450 120 540 112 600 126 C650 140 690 176 760 182 C880 188 970 200 982 252 L978 285 L22 285 Z",
     "M372 186 C420 152 455 140 500 138 L504 184 Z M522 138 C575 138 615 150 655 184 L526 184 Z"),
]


def drawing(number: int, position: int) -> str:
    """One scene. The cars of one number have the same shape and paint, in different places."""
    chance = random.Random(f"{number}/{position}")
    (outline, windows), paint = BODIES[number % 3], PAINTS[number * 7 % len(PAINTS)]
    sky, glow, far, near, hills = PLACES[(number + 3 * position) % len(PLACES)]
    wide, left, turned = chance.uniform(1000, 1500), chance.uniform(0.2, 0.8), chance.random() < 0.5
    scale, x = wide / 1000, left * (1920 - wide)
    horizon, y = chance.uniform(560, 700), 850 - 285 * wide / 1000
    points = [(at, horizon - chance.uniform(20, 190)) for at in range(-100, 2100, 170)]
    ridge = "M-100 1080 L" + " L".join(f"{a} {b:.0f}" for a, b in points) + " L2100 1080 Z" if hills else ""
    lights = "".join(f'<circle cx="{chance.uniform(0, 1920):.0f}" cy="{chance.uniform(0, horizon - 200):.0f}" r="{chance.uniform(1, 3):.1f}" fill="#fff" opacity=".7"/>'
                     for _ in range(60)) if number % len(PLACES) == 1 else ""
    wheels = "".join(f'<circle cx="{c}" cy="272" r="66" fill="#0d0e10"/><circle cx="{c}" cy="272" r="46" fill="#b9bec5"/><circle cx="{c}" cy="272" r="38" fill="#33383f"/>'
                     + "".join(f'<rect x="{c - 4}" y="234" width="8" height="76" fill="#c9ced4" transform="rotate({spoke} {c} 272)"/>' for spoke in range(0, 180, 36))
                     + f'<circle cx="{c}" cy="272" r="9" fill="#e6e8eb"/>' for c in (205, 790))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
      <defs><linearGradient id="s" x2="0" y2="1"><stop stop-color="{sky}"/><stop offset="1" stop-color="{glow}"/></linearGradient>
      <linearGradient id="g" x2="0" y2="1"><stop stop-color="{far}"/><stop offset="1" stop-color="{near}"/></linearGradient>
      <linearGradient id="p" x2="0" y2="1"><stop stop-color="#fff" stop-opacity=".5"/><stop offset=".45" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-opacity=".55"/></linearGradient>
      <filter id="b"><feGaussianBlur stdDeviation="14"/></filter></defs>
      <rect width="1920" height="{horizon + 2:.0f}" fill="url(#s)"/>{lights}<path d="{ridge}" fill="{hills or far}"/>
      <rect y="{horizon:.0f}" width="1920" height="{1080 - horizon:.0f}" fill="url(#g)"/>
      <ellipse cx="{x + wide / 2:.0f}" cy="{y + 338 * scale:.0f}" rx="{wide * 0.52:.0f}" ry="{26 * scale:.0f}" fill="#000" opacity=".6" filter="url(#b)"/>
      <g transform="translate({x + (wide if turned else 0):.0f} {y:.0f}) scale({-scale if turned else scale} {scale})">
      <path d="{outline}" fill="{paint}"/><path d="{outline}" fill="url(#p)"/><path d="{windows}" fill="#10151b"/><path d="{windows}" fill="url(#p)" opacity=".5"/>
      <path d="M120 268 H885" stroke="#000" stroke-opacity=".45" stroke-width="22"/><path d="M515 190 L520 262" stroke="#000" stroke-opacity=".3" stroke-width="3"/>
      <path d="M150 218 C350 200 650 200 860 204" stroke="#fff" stroke-opacity=".28" stroke-width="4" fill="none"/>
      <path d="M34 222 L118 206 L104 226 L36 236 Z" fill="#fff8dc"/><path d="M968 204 L900 194 L908 208 L974 220 Z" fill="#ff3b30"/>{wheels}</g></svg>"""


class DrawnCars:
    """Answers like wsupercars.com does, with these cars."""

    def __init__(self, page):
        self.headers, self.drawn = {}, {}
        for number in range(1, len(NAMES) + 1):
            for position in range(4):
                page.set_content(f"<style>body{{margin:0}}svg{{display:block}}</style>{drawing(number, position)}")
                self.drawn[number, position] = page.screenshot(type="jpeg", quality=88)

    def get(self, url, params=None, **_):
        reply = requests.Response()
        reply.status_code, reply.url, reply._content_consumed, body = 200, url, True, b"[]"
        if url.endswith("/robots.txt"):
            body = b"User-agent: *\nAllow: /\n"
        elif url.endswith("/categories"):
            body = json.dumps([{"id": 1, "name": "Aurora", "slug": "aurora"}]).encode()
        elif url.endswith("/wallpapers"):
            body = json.dumps([] if "before" in params or "after" in params else [{
                "id": n, "date": (datetime(2026, 12, 1) - timedelta(days=n)).isoformat(), "title": {"rendered": name}, "link": f"{BASE}/", "categories": [1],
                "content": {"rendered": "".join(box("thumbnails", "wallpapers-regular", {"id": n}, p, ["1920x1080", "3840x2160"]) for p in range(4))},
            } for n, name in enumerate(NAMES, 1)]).encode()
        elif url.endswith(".jpg"):
            body = self.drawn[tuple(map(int, re.findall(r"\d+", url.rsplit("/", 1)[1])[:2]))]
        reply._content = body
        return reply


class Nothing(DrawnCars):
    """The other websites, which are there but have nothing."""

    def __init__(self):
        self.headers = {}

    def get(self, url, params=None, **_):
        reply = super().get(url, {"before": ""})
        reply.headers["X-WP-Total"] = "0"
        if "wallhaven" in url and "/api/" in url:
            reply._content = b'{"data": [], "meta": {"last_page": 1}}'
        return reply


def start(folder: Path, page, welcome: bool = False) -> Server:
    """The app with the drawn cars."""
    server, others = Server(0), Nothing()
    sites = [WSupercars(DrawnCars(page), pause=0), Wallhaven(others, pause=0), AlphaCoders(others, pause=0), SupercarsNet(others, pause=0)]
    server.picker = Picker(folder / "data", sites, Model(folder / "model", folder / "model.log", port=1), Path("C:/Users/You/Pictures/Car Wallpapers")
                           if welcome else folder / "Pictures/Car Wallpapers", screens=lambda: [(2560, 1440)], welcome=welcome)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.picker.start()
    return server


def main() -> None:
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        edge = playwright.chromium.launch(channel="msedge")
        server = start(Path(folder), edge.new_page(viewport={"width": 1920, "height": 1080}))
        page = edge.new_page(viewport={"width": 1320, "height": 800}, color_scheme="dark")
        page.goto(server.address)
        while page.evaluate("cards.length") < 15 or page.evaluate("[...document.images].some((image) => !image.complete)"):
            time.sleep(0.2)
        page.screenshot(path=ROOT / "docs/review.jpg", type="jpeg", quality=85)
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Space")
        time.sleep(1.5)
        page.keyboard.press("ArrowUp")
        time.sleep(1.5)
        page.screenshot(path=ROOT / "docs/one-at-a-time.jpg", type="jpeg", quality=85)
        edge.close()
        server.shutdown()
        server.picker.stop()


if __name__ == "__main__":
    main()
