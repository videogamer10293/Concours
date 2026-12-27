"""Make the packages for people without Python: python package.py

It builds the app with PyInstaller into dist/, and makes a portable zip file and an installer from it. Windows only.
The first run downloads what they need into tools/.
"""

import hashlib
import importlib.metadata
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import requests

from wallpaper_picker import PROJECT, __version__
from wallpaper_picker.model_setup import RUNTIME

ROOT = Path(__file__).resolve().parent
TOOLS = ROOT / "tools"
INNO = "https://github.com/jrsoftware/issrc/releases/download/is-6_7_3/innosetup-6.7.3.exe"
INNO_SHA256 = "9c73c3bae7ed48d44112a0f48e66742c00090bdb5bef71d9d3c056c66e97b732"
WEBVIEW2 = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"  # always Microsoft's newest, so it has no fixed checksum
OLDEST_RUNTIME = 14, 40  # programs made with a newer compiler crash with older files
NAME = "Concours"
START = "import wallpaper_picker.__main__ as app; app.main(); app.end()\n"
READ_ME = f"""{NAME} {__version__}

Unpack the whole zip file, for example into Documents, and open "{NAME}.exe" there. Nothing is installed.
Windows may warn about an unknown publisher, because the app is not signed.

Keep everything in this folder together. The app adds a folder named "data" for your choices, settings
and thumbnails. To move the app, move this whole folder. To remove it, delete this folder.
The wallpapers you approve are saved in Pictures, unless you choose another folder in Settings.

To update: close the app, and drag the folder "{NAME}" from the new zip file to where this one is.
Choose to replace the files. Do not delete the old folder first, because your choices are in it.

The app can set up an optional AI model for more filters: see "AI model" in the app. It goes in a folder named
"model" in this folder.

{NAME} is free software under the GNU General Public License, version 3, and comes without any warranty. The folder
"licences" has its text, and the licences of everything else in here. The source code of this version:
https://github.com/{PROJECT}/tree/v{__version__}
"""
# Windows marks what comes out of a downloaded zip file, and .NET, which the window needs, does not load marked files without this
CONFIG = """<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <runtime>
    <loadFromRemoteSources enabled="true"/>
  </runtime>
</configuration>
"""
INSTALLED = "The installer adds this file. It tells the app to keep your choices in %LOCALAPPDATA% and not in this folder.\n"


def main() -> None:
    build, dist = ROOT / "build", ROOT / "dist"
    build.mkdir(exist_ok=True)
    (build / "start.py").write_text(START, encoding="utf-8")
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--log-level", "WARN",
        "--name", NAME, "--icon", str(ROOT / "wallpaper_picker/icon.ico"), "--paths", str(ROOT),
        "--add-data", f"{ROOT / 'wallpaper_picker/page'};wallpaper_picker/page",
        "--add-data", f"{ROOT / 'wallpaper_picker/icon.ico'};wallpaper_picker",
        "--add-data", f"{ROOT / 'wallpaper_picker/cars.onnx'};wallpaper_picker",
        *(f"--exclude-module=onnxruntime.{part}" for part in ("transformers", "quantization", "tools", "datasets", "backend")),
        *(f"--exclude-module=PIL.{part}" for part in ("_avif", "_imagingtk")),  # not needed, see pictures.py
        "--distpath", str(dist), "--workpath", str(build), "--specpath", str(build), str(build / "start.py"),
    ], check=True)
    app = dist / NAME
    (app / f"{NAME}.exe.config").write_text(CONFIG, encoding="utf-8")
    (app / "Read me first.txt").write_text(READ_ME, encoding="utf-8")
    _add_licences(app / "licences")
    shutil.copy(_webview2(), app / "_internal")
    _add_runtime(app / "_internal/runtime")
    (build / "installed.txt").write_text(INSTALLED, encoding="utf-8")
    subprocess.run([_inno(), "/Q", f"/DVersion={__version__}", str(ROOT / "installer.iss")], check=True)
    print(dist / f"concours-{__version__}-setup.exe")
    print(shutil.make_archive(str(dist / f"concours-{__version__}-portable"), "zip", dist, NAME))


def _webview2() -> Path:
    """Microsoft's setup file for the part that shows the window, for computers that lack it."""
    webview2 = TOOLS / "MicrosoftEdgeWebview2Setup.exe"
    TOOLS.mkdir(exist_ok=True)
    if not webview2.exists():
        _download(WEBVIEW2, webview2)
        signature = _ask_windows(webview2, "$s = Get-AuthenticodeSignature -LiteralPath $env:FILE; $s.Status; $s.SignerCertificate.Subject")
        if not signature.startswith("Valid") or "O=Microsoft Corporation" not in signature:
            webview2.unlink()
            sys.exit(f"The WebView2 setup file is not signed by Microsoft: {signature}")
    return webview2


def _add_runtime(folder: Path) -> None:
    """Microsoft's files that llama.cpp needs and a new Windows lacks. The app puts them next to it when it sets up the model."""
    folder.mkdir()
    for name in RUNTIME:
        file = Path(os.environ["SystemRoot"]) / "System32" / name
        about = _ask_windows(file, "$s = Get-AuthenticodeSignature -LiteralPath $env:FILE; $v = (Get-Item -LiteralPath $env:FILE).VersionInfo; "
                                   "$s.Status; $s.SignerCertificate.Subject; \"$($v.FileMajorPart).$($v.FileMinorPart)\"").split("\n")
        version = tuple(map(int, about[-1].split(".")))
        if about[0] != "Valid" or "O=Microsoft Corporation" not in about[1] or version < OLDEST_RUNTIME:
            sys.exit(f"{file} is too old or not signed by Microsoft: {about}. Install the newest Visual C++ Redistributable (x64).")
        shutil.copy(file, folder)
        print(f"{name} {about[-1]}")


def _ask_windows(file: Path, question: str) -> str:
    settings = {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}  # may be PowerShell 7's
    return subprocess.run(["powershell", "-NoProfile", "-Command", question], capture_output=True, text=True,
                          env=settings | {"FILE": str(file)}).stdout.strip()


def _inno() -> Path:
    """Inno Setup's compiler, kept in tools/ and not installed on this computer."""
    compiler = TOOLS / "inno/ISCC.exe"
    TOOLS.mkdir(exist_ok=True)
    if not compiler.exists():
        setup = TOOLS / "innosetup.exe"
        _download(INNO, setup)
        if hashlib.sha256(setup.read_bytes()).hexdigest() != INNO_SHA256:
            setup.unlink()
            sys.exit("Inno Setup is not the file that was expected.")
        subprocess.run([setup, "/PORTABLE=1", "/CURRENTUSER", "/VERYSILENT", "/SUPPRESSMSGBOXES", f"/DIR={compiler.parent}"],
                       check=True)
        setup.unlink()
    return compiler


def _download(address: str, file: Path) -> None:
    reply = requests.get(address, timeout=120)
    reply.raise_for_status()
    file.write_bytes(reply.content)


def _add_licences(folder: Path) -> None:
    """The licences of everything in the package ask to be passed on with it."""
    folder.mkdir()
    shutil.copy(Path(sys.base_prefix) / "LICENSE.txt", folder / "Python.txt")
    shutil.copy(ROOT / "wallpaper_picker/cars LICENSE.txt", folder / "YOLOX LICENSE.txt")
    shutil.copy(ROOT / "LICENSE", folder / "Concours LICENSE.txt")
    for file in (ROOT / "licences").iterdir():
        shutil.copy(file, folder)
    detector = Path(importlib.util.find_spec("onnxruntime").origin).parent
    for name in ("LICENSE", "ThirdPartyNotices.txt"):
        shutil.copy(detector / name, folder / f"onnxruntime {Path(name).stem}.txt")
    for package in importlib.metadata.distributions():
        for file in package.files or []:
            if file.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE")) and ".dist-info" in str(file):
                shutil.copy(file.locate(), folder / f"{package.metadata['Name']} {file.name}")


if __name__ == "__main__":
    main()
