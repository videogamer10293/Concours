"""Is there a newer version of the app? It asks GitHub once a day, and only for the number of the newest version."""

from __future__ import annotations

import re

import requests

from .site import USER_AGENT

PROJECT = "videogamer10293/Concours"
NEWEST = f"https://api.github.com/repos/{PROJECT}/releases/latest"


def newest(session: requests.Session) -> str | None:
    """Its number, such as 0.13.0, or None if there is no answer. Then the app just tries again later."""
    try:
        reply = session.get(NEWEST, timeout=20, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
        found = re.fullmatch(r"v?(\d+\.\d+\.\d+)", str(reply.json().get("tag_name"))) if reply.ok else None
    except (requests.RequestException, ValueError, AttributeError):
        return None
    return found and found[1]


def is_newer(version: str, than: str) -> bool:
    return _numbers(version) > _numbers(than)


def link(version: str) -> str:
    return f"https://github.com/{PROJECT}/releases/tag/v{version}"


def _numbers(version: str) -> list[int]:
    return [int(number) for number in version.split(".")]
