"""The app's own window. It shows the same page as a browser would, and closing it stops the app."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

TITLE = "Concours"
EARLIER_TITLE = "Car wallpaper picker"  # until version 0.11
ICON = Path(__file__).parent / "icon.ico"
WEBVIEW2_SETUP = Path(__file__).parent.parent / "MicrosoftEdgeWebview2Setup.exe"  # only in the packages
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

    def save_as(name):  # downloads stop working in this window after the user cancels one, so the app asks by itself
        chosen = window.create_file_dialog(webview.FileDialog.SAVE, save_filename=name, file_types=("Backup (*.zip)",))
        return Path(chosen if isinstance(chosen, str) else chosen[0]) if chosen else None

    server.full_screen, server.close_window, server.save_as = _full_screen(window), window.destroy, save_as
    try:
        webview.start(icon=str(ICON), private_mode=False, storage_path=str(storage))  # private mode leaves folders behind
    except WebViewException as error:
        raise NoWindow(str(error)) from error
    finally:
        server.full_screen = server.close_window = server.save_as = None
    if too_old:
        raise NoWindow(f"The window needs Microsoft Edge WebView2, which is free: {WEBVIEW2}")


def webview2_is_missing() -> bool:
    """As described at https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution"""
    import winreg
    client = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, folder in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"), (winreg.HKEY_CURRENT_USER, "Software")):
        try:
            with winreg.OpenKey(root, rf"{folder}\{client}", access=winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return False
        except OSError:
            pass
    return True


def add_webview2() -> bool:
    """Offer to install WebView2 with Microsoft's own setup, which shows its progress. False if it is still missing."""
    question = ("This computer does not have Microsoft Edge WebView2, which shows the app's window.\n\n"
                "Install it now? It is free, comes from Microsoft and needs the internet once.")
    if ctypes.WinDLL("user32").MessageBoxW(None, question, TITLE, 0x10024) != 6:  # yes or no, in front; 6 is yes
        return False
    try:
        subprocess.run([str(WEBVIEW2_SETUP), "/install"], check=False)
    except OSError as error:
        print(f"WebView2 setup did not start: {error}")
    if webview2_is_missing():
        tell(f"WebView2 was not installed. Check your internet connection and open the app again, or get it here: {WEBVIEW2}")
        return False
    return True


def screens() -> list[tuple[int, int]]:
    """The resolution of every screen that is in use, as Windows has it set. Other systems: none, so the page has to tell."""
    if sys.platform != "win32":
        return []
    user32, found = ctypes.WinDLL("user32"), []
    device = _DisplayDevice(size=ctypes.sizeof(_DisplayDevice))
    for number in range(100):
        if not user32.EnumDisplayDevicesW(None, number, ctypes.byref(device), 0):
            break
        if not device.flags & 1:  # not part of the desktop
            continue
        mode = (ctypes.c_uint32 * 55)()  # a DEVMODEW: its own size is at byte 68, the width at 172 and the height at 176
        ctypes.c_uint16.from_buffer(mode, 68).value = ctypes.sizeof(mode)
        if user32.EnumDisplaySettingsW(device.name, -1, ctypes.byref(mode)) and mode[43] and mode[44]:
            found.append((mode[43], mode[44]))
    return found


class _DisplayDevice(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("name", ctypes.c_wchar * 32), ("text", ctypes.c_wchar * 128),
                ("flags", ctypes.c_uint32), ("id", ctypes.c_wchar * 128), ("key", ctypes.c_wchar * 128)]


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
    found, kind = [], ctypes.create_unicode_buffer(256)
    for title in (TITLE, EARLIER_TITLE):
        window = None
        while window := user32.FindWindowExW(None, window and ctypes.c_void_p(window), None, title):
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
