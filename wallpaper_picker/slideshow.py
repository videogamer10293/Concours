"""The desktop slideshow of Windows. The app only sets it up: Windows changes the pictures, also while the app is closed."""

from __future__ import annotations

import ctypes
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

AVAILABLE = sys.platform == "win32"
INTERVALS = (1, 10, 30, 60, 6 * 60, 24 * 60)  # minutes, the same ones that Windows offers
SHUFFLE = 1
FILL = 4

# Windows' own names and numbers, from shobjidl_core.h. The numbers of the functions are their places in each interface.
DESKTOP_WALLPAPER = "C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD"
IDESKTOP_WALLPAPER = "B92B56A9-8B55-4E14-9A89-0199BBB6F93B"
ISHELL_ITEM = "43826D1E-E718-42EE-BC55-A1E261C37BFE"
ISHELL_ITEM_ARRAY = "B63EA76D-1F85-456F-A19C-48159EFA858B"
RELEASE, GET_DISPLAY_NAME, GET_COUNT, GET_ITEM_AT = 2, 5, 7, 8
SET_POSITION, SET_SLIDESHOW, GET_SLIDESHOW, SET_OPTIONS, GET_OPTIONS, GET_STATUS = 10, 12, 13, 14, 15, 17
FILE_PATH = 0x80058000

BY_HAND = "You can also choose the folder yourself, in Windows Settings under Personalization, Background, Slideshow."


class SlideshowError(Exception):
    """Windows did not do it. The message is for the user."""


def status() -> dict:
    """What the desktop shows now: whether it is a slideshow, of which folder, how often it changes, and if it is shuffled."""
    with _desktop() as desktop:
        state, options, interval, items = ctypes.c_int(), ctypes.c_int(), ctypes.c_uint(), ctypes.c_void_p()
        _call(desktop, GET_STATUS, ctypes.byref(state))
        if not state.value & 2:
            return {"running": False}
        _call(desktop, GET_OPTIONS, ctypes.byref(options), ctypes.byref(interval))
        folder = None
        _call(desktop, GET_SLIDESHOW, ctypes.byref(items))
        with _released(items):
            count = ctypes.c_uint()
            _call(items, GET_COUNT, ctypes.byref(count))
            if count.value == 1:  # more are single pictures that someone selected
                item, name = ctypes.c_void_p(), ctypes.c_wchar_p()
                _call(items, GET_ITEM_AT, ctypes.c_uint(0), ctypes.byref(item))
                with _released(item):
                    _call(item, GET_DISPLAY_NAME, ctypes.c_uint(FILE_PATH), ctypes.byref(name))
                    folder = name.value
                    ctypes.windll.ole32.CoTaskMemFree(name)
        return {"running": True, "folder": folder, "minutes": round(interval.value / 60_000), "shuffle": bool(options.value & SHUFFLE)}


def start(folder: Path, minutes: int) -> None:
    """Have Windows shuffle the pictures of this folder, on every screen, each filling the screen."""
    with _desktop() as desktop:
        item, items = ctypes.c_void_p(), ctypes.c_void_p()
        shell = ctypes.WinDLL("shell32")
        _check(shell.SHCreateItemFromParsingName(ctypes.c_wchar_p(str(folder)), None, _guid(ISHELL_ITEM), ctypes.byref(item)))
        with _released(item):
            _check(shell.SHCreateShellItemArrayFromShellItem(item, _guid(ISHELL_ITEM_ARRAY), ctypes.byref(items)))
        with _released(items):
            _call(desktop, SET_POSITION, ctypes.c_int(FILL))
            _call(desktop, SET_SLIDESHOW, items)
            _call(desktop, SET_OPTIONS, ctypes.c_int(SHUFFLE), ctypes.c_uint(minutes * 60_000))
    _wait_until_it_runs()


def _wait_until_it_runs(patience: float = 10) -> None:
    """Windows starts it a moment after it was asked to, about 0.3 seconds in a trial."""
    until = time.monotonic() + patience
    while not status()["running"]:
        if time.monotonic() > until:
            raise SlideshowError(f"Windows did not start the slideshow. {BY_HAND}")
        time.sleep(0.05)


@contextmanager
def _desktop():
    ole = ctypes.WinDLL("ole32")
    started = ole.CoInitializeEx(None, 2)  # negative if this thread already uses COM in another way, which is fine
    try:
        desktop = ctypes.c_void_p()
        _check(ole.CoCreateInstance(_guid(DESKTOP_WALLPAPER), None, 4, _guid(IDESKTOP_WALLPAPER), ctypes.byref(desktop)))
        with _released(desktop):
            yield desktop
    finally:
        if started >= 0:
            ole.CoUninitialize()


@contextmanager
def _released(thing: ctypes.c_void_p):
    try:
        yield thing
    finally:
        if thing:
            _function(thing, RELEASE, ctypes.c_ulong)(thing)


def _function(thing: ctypes.c_void_p, place: int, result, *kinds):
    table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *kinds)(table[place])


def _call(thing: ctypes.c_void_p, place: int, *arguments) -> None:
    kinds = [ctypes.c_void_p if type(one).__name__ == "CArgObject" else type(one) for one in arguments]
    _check(_function(thing, place, ctypes.c_long, *kinds)(thing, *arguments))


def _check(result: int) -> None:
    if result < 0:
        raise SlideshowError(f"Windows did not accept this (error {result & 0xFFFFFFFF:08X}). {BY_HAND}")


def _guid(text: str):
    return ctypes.c_char_p(uuid.UUID(text).bytes_le)
