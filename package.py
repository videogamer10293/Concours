"""Make the package for people without Python: python package.py

It builds the app with PyInstaller into dist/, and puts everything in one zip file. Windows only.
"""

import importlib.metadata
import shutil
import subprocess
import sys
from pathlib import Path

from wallpaper_picker import __version__

ROOT = Path(__file__).resolve().parent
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
    print(shutil.make_archive(str(dist / f"car-wallpaper-picker-{__version__}-windows"), "zip", dist, NAME))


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
