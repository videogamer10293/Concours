@echo off
rem Sets the app up, adds a shortcut to it in this folder, and opens it. The first time takes about a minute.
rem With options, such as --help, the app stays in this terminal instead.
setlocal
cd /d "%~dp0"
set "APP=.venv\Scripts\python.exe"

if exist "%APP%" goto packages

set "FOUND="
for %%P in ("py -3" "python" "python3") do if not defined FOUND (
    %%~P -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && set "FOUND=%%~P"
)
if not defined FOUND (
    echo This app needs Python 3.9 or newer. You can get it from https://www.python.org/downloads/
    pause
    exit /b 1
)
echo First start: setting things up. This takes about a minute.
%FOUND% -m venv .venv || goto failed

:packages
"%APP%" -c "import onnxruntime, PIL, requests, webview" >nul 2>nul && goto run
echo Getting what the app needs...
"%APP%" -m pip install --quiet --disable-pip-version-check -r requirements.txt || goto failed

:run
if not "%~1"=="" (
    "%APP%" -m wallpaper_picker %*
    exit /b
)
powershell -NoProfile -Command "$here = (Get-Location).ProviderPath; $s = (New-Object -ComObject WScript.Shell).CreateShortcut(\"$here\Concours.lnk\"); $s.TargetPath = \"$here\.venv\Scripts\pythonw.exe\"; $s.Arguments = '-m wallpaper_picker'; $s.WorkingDirectory = $here; $s.IconLocation = \"$here\wallpaper_picker\icon.ico\"; $s.Save()"
if exist "Car wallpaper picker.lnk" del "Car wallpaper picker.lnk"
start "" ".venv\Scripts\pythonw.exe" -m wallpaper_picker
exit /b

:failed
echo.
echo Setting up did not work. The lines above say why.
pause
exit /b 1
