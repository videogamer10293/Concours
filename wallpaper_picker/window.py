"""The app's own window. It shows the same page as a browser would, and closing it stops the app."""

from __future__ import annotations

import ctypes
import os
import sys
import time
from pathlib import Path

TITLE = "Car wallpaper picker"
ICON = Path(__file__).parent / "icon.ico"
WEBVIEW2 = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"


class NoWindow(Exception):
    """This computer lacks what is needed for a window. The message is for the user."""


def show(server, storage: Path) -> None:
    """Open the window and wait until it is closed. `storage` is for the files that its browser engine needs."""
    try:
        import webview
        from webview.errors import WebViewException
    except ImportError as error:
        raise NoWindow("The part that shows the window is not installed.") from error

    window = webview.create_window(TITLE, server.address, width=1400, height=900, min_size=(640, 480),
                                   maximized=True, background_color="#111315", text_select=True)
    too_old = []

    def check(renderer):
        if renderer == "mshtml":  # Internet Explorer, which cannot show the page
            too_old.append(renderer)
            return False

    window.events.initialized += check
    server.full_screen = _full_screen(window)
    try:
        webview.start(icon=str(ICON), private_mode=False, storage_path=str(storage))  # private mode leaves folders behind
    except WebViewException as error:
        raise NoWindow(str(error)) from error
    finally:
        server.full_screen = None
    if too_old:
        raise NoWindow(f"The window needs Microsoft Edge WebView2, which is free: {WEBVIEW2}")


def _full_screen(window):
    """A function that switches between the full screen and the window as it was."""
    before = {"maximized": True, "full": False}

    def remember(maximized):
        if not before["full"]:
            before["maximized"] = maximized

    window.events.maximized += lambda: remember(True)
    window.events.restored += lambda: remember(False)

    def switch():
        if not before["full"]:
            before["full"] = True
            window.toggle_fullscreen()
        else:
            window.toggle_fullscreen()
            if before["maximized"]:
                window.maximize()
            before["full"] = False

    return switch


def bring_to_front() -> bool:
    """Show the window of a copy that is already running. False if there is none."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.WinDLL("user32")
    found = _find(user32)
    if not found:
        return False
    if user32.IsIconic(found):
        user32.ShowWindow(found, 9)  # SW_RESTORE
    user32.SetForegroundWindow(found)
    return True


def close_running(program: str, patience: float = 30) -> None:
    """Close every other copy of this program file and wait until they are gone. They may still be opening or closing."""
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = ctypes.c_void_p
    running = _copies(kernel32, program)
    asked = set()
    until = time.monotonic() + patience
    while running and time.monotonic() < until:
        for found in _windows(user32):
            number = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(found, ctypes.byref(number))
            if number.value in running and found.value not in asked:
                asked.add(found.value)
                user32.PostMessageW(found, 0x10, None, None)  # WM_CLOSE, the same as its close button
        time.sleep(0.2)
        running = {number: process for number, process in running.items() if kernel32.WaitForSingleObject(process, 0)}
    for process in running.values():  # it hangs. The library is safe: every decision is written at once
        kernel32.TerminateProcess(process, 1)
        kernel32.WaitForSingleObject(process, 5000)


def _copies(kernel32, program: str) -> dict:
    """The processes that run this program file, except the current one: {number: handle}."""
    numbers, size = (ctypes.c_ulong * 8192)(), ctypes.c_ulong()
    kernel32.K32EnumProcesses(numbers, ctypes.sizeof(numbers), ctypes.byref(size))
    found = {}
    for number in numbers[:size.value // 4]:
        process = number != os.getpid() and kernel32.OpenProcess(0x101001, False, number)  # to wait for it, get its name, end it
        if not process:
            continue
        process = ctypes.c_void_p(process)
        name, length = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
        kernel32.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(length))
        if os.path.normcase(name.value) == os.path.normcase(program):
            found[number] = process
        else:
            kernel32.CloseHandle(process)
    return found


def _find(user32):
    return next(_windows(user32), None)


def _windows(user32):
    """The app's visible windows. Browsers and the taskbar can have hidden ones with the same title."""
    user32.FindWindowExW.restype = ctypes.c_void_p
    found, window, kind = [], None, ctypes.create_unicode_buffer(256)
    while window := user32.FindWindowExW(None, window and ctypes.c_void_p(window), None, TITLE):
        handle = ctypes.c_void_p(window)
        user32.GetClassNameW(handle, kind, len(kind))
        if kind.value.startswith("WindowsForms") and user32.IsWindowVisible(handle):
            found.append(handle)
    return iter(found)


def tell(message: str) -> None:
    """Show a message even when there is no terminal to print it in."""
    if sys.platform == "win32":
        ctypes.WinDLL("user32").MessageBoxW(None, message, TITLE, 0x10040)  # information, in front
    print(message, flush=True)
