"""Make the packages for people without Python: python package.py

It builds the app with PyInstaller into dist/, and makes an installer and a zip file from it. Windows only.
The first run downloads what the installer needs into tools/.
"""

import hashlib
import importlib.metadata
import os
import shutil
import subprocess
import sys
from pathlib import Path

import requests

from wallpaper_picker import __version__

ROOT = Path(__file__).resolve().parent
TOOLS = ROOT / "tools"
INNO = "https://github.com/jrsoftware/issrc/releases/download/is-6_7_3/innosetup-6.7.3.exe"
INNO_SHA256 = "9c73c3bae7ed48d44112a0f48e66742c00090bdb5bef71d9d3c056c66e97b732"
WEBVIEW2 = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"  # always Microsoft's newest, so it has no fixed checksum
NAME = "Car wallpaper picker"
START = "import wallpaper_picker.__main__ as app; app.main()\n"
READ_ME = f"""{NAME} {__version__}

Open "{NAME}.exe". Windows may warn about an unknown publisher, because the app is not signed.
Keep the _internal folder next to it. To update, replace this whole folder with the new one.

Your choices are kept apart from it, in %LOCALAPPDATA%\\{NAME}, so a new version finds them again.
The optional render filter looks for its model in a folder named "model" there.
"""


def main() -> None:
    build, dist = ROOT / "build", ROOT / "dist"
    build.mkdir(exist_ok=True)
    (build / "start.py").write_text(START, encoding="utf-8")
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--log-level", "WARN",
        "--name", NAME, "--icon", str(ROOT / "wallpaper_picker/icon.ico"), "--paths", str(ROOT),
        "--add-data", f"{ROOT / 'wallpaper_picker/page'};wallpaper_picker/page",
        "--add-data", f"{ROOT / 'wallpaper_picker/icon.ico'};wallpaper_picker",
        "--distpath", str(dist), "--workpath", str(build), "--specpath", str(build), str(build / "start.py"),
    ], check=True)
    app = dist / NAME
    (app / "Read me first.txt").write_text(READ_ME, encoding="utf-8")
    _add_licences(app / "licences")
    subprocess.run([_inno(), "/Q", f"/DVersion={__version__}", str(ROOT / "installer.iss")], check=True)
    print(dist / f"car-wallpaper-picker-{__version__}-setup.exe")
    print(shutil.make_archive(str(dist / f"car-wallpaper-picker-{__version__}-windows"), "zip", dist, NAME))


def _inno() -> Path:
    """Inno Setup's compiler, kept in tools/ and not installed on this computer. Also fetches Microsoft's setup file."""
    compiler, webview2 = TOOLS / "inno/ISCC.exe", TOOLS / "MicrosoftEdgeWebview2Setup.exe"
    TOOLS.mkdir(exist_ok=True)
    if not webview2.exists():
        _download(WEBVIEW2, webview2)
        check = "$s = Get-AuthenticodeSignature -LiteralPath $env:FILE; $s.Status; $s.SignerCertificate.Subject"
        settings = {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}  # may be PowerShell 7's
        signature = subprocess.run(["powershell", "-NoProfile", "-Command", check], capture_output=True, text=True,
                                   env=settings | {"FILE": str(webview2)}).stdout
        if not signature.startswith("Valid") or "O=Microsoft Corporation" not in signature:
            webview2.unlink()
            sys.exit(f"The WebView2 setup file is not signed by Microsoft: {signature}")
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
    for package in importlib.metadata.distributions():
        for file in package.files or []:
            if file.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE")) and ".dist-info" in str(file):
                shutil.copy(file.locate(), folder / f"{package.metadata['Name']} {file.name}")


if __name__ == "__main__":
    main()
