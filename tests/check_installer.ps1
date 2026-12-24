# Checks the finished installer from start to end: install, open, update and remove while the app is open.
#   powershell -ExecutionPolicy Bypass -File tests/check_installer.ps1 -Setup dist/car-wallpaper-picker-<version>-setup.exe
# With -Folder it installs there and adds no Start menu entry. The app gets no internet here, so the website is left alone.
param([Parameter(Mandatory)] [string]$Setup, [string]$Folder, [string]$Output = "$env:TEMP\check-installer", [int]$Port = 8793)

$ErrorActionPreference = "Stop"
$name = "Car wallpaper picker"
$target = if ($Folder) { $Folder } else { "$env:LOCALAPPDATA\Programs\$name" }
$program = "$target\$name.exe"
$shortcut = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\$name.lnk"
$entry = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{18AEB0A7-AEE6-43AC-9AF5-AADE6B9BD344}_is1"
$runtime = "EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
$data = "$Output\data"
$script:failed = 0
if (Test-Path $entry) { throw "The app is already installed here. This check would remove it." }
if (Test-Path $target) { throw "$target already exists." }
if (Test-Path $data) { throw "$data already exists." }
New-Item -ItemType Directory -Force $Output | Out-Null

function Check($what, $ok) {
    if ($ok) { "ok    $what" } else { "FAIL  $what"; $script:failed++ }
}
function Run($file, $arguments) {
    $process = Start-Process $file $arguments -PassThru
    [void]$process.Handle  # without this, Windows PowerShell forgets the exit code
    if (-not $process.WaitForExit(240000)) { throw "$file is still busy after 4 minutes" }
    $process.ExitCode
}
function WebView2Version {
    foreach ($key in "HKLM:\SOFTWARE\WOW6432Node\Microsoft\$runtime", "HKCU:\Software\Microsoft\$runtime") {
        $version = (Get-ItemProperty $key -ErrorAction SilentlyContinue).pv
        if ($version -and $version -ne "0.0.0.0") { return $version }
    }
}
function Install($log) {
    $arguments = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=`"$Output\$log.txt`""
    if ($Folder) { $arguments += " /NOICONS /DIR=`"$Folder`"" }
    Run $Setup $arguments
}
function State { try { Invoke-RestMethod "http://127.0.0.1:$Port/api/state" -TimeoutSec 5 } catch { } }
function Open {
    $env:HTTPS_PROXY = "http://127.0.0.1:9"
    $script:app = Start-Process $program "--port $Port --data `"$data`"" -PassThru
    [void]$app.Handle
    $env:HTTPS_PROXY = ""
    for ($i = 0; $i -lt 90; $i++) {
        $state = State
        if ($state.window) { break }
        Start-Sleep 1
    }
    $state
}
function Screenshot($file) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $area = [Windows.Forms.SystemInformation]::VirtualScreen
    $picture = New-Object Drawing.Bitmap $area.Width, $area.Height
    [Drawing.Graphics]::FromImage($picture).CopyFromScreen($area.Location, [Drawing.Point]::Empty, $area.Size)
    $picture.Save("$Output\$file.png")
}

"$((Get-CimInstance Win32_OperatingSystem).Caption) $([Environment]::OSVersion.Version), WebView2 before: $(WebView2Version)"
Check "installs" ((Install "install") -eq 0)
Check "the program is there" (Test-Path $program)
Check "WebView2 is there: $(WebView2Version)" (WebView2Version)
if (-not $Folder) { Check "Start menu entry" (Test-Path $shortcut) }
$installed = Get-ItemProperty $entry
Check "listed among the installed apps: $($installed.DisplayName)" ($Setup -like "*-$($installed.DisplayVersion)-setup.exe")

$state = Open
for ($i = 0; $i -lt 60 -and -not $state.settings.screen; $i++) { Start-Sleep 1; $state = State }
Check "the app opens as version $($state.version)" ($state.version -eq $installed.DisplayVersion)
Check "its window shows the page, which reports a screen of $($state.settings.screen -join ' x ')" $state.settings.screen
if (-not $Folder) { Start-Sleep 3; Screenshot "app" }

Check "updates while the app is open" ((Install "update") -eq 0)
Check "the app was closed for it, without force" ($app.HasExited -and $app.ExitCode -eq 0)
$again = Open
Check "opens again with the same settings" ($again.settings.screen -and "$($again.settings.screen)" -eq "$($state.settings.screen)")

Check "is removed while the app is open" ((Run "$target\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART") -eq 0)
for ($i = 0; $i -lt 30 -and (Test-Path $target); $i++) { Start-Sleep 1 }
Check "the app was closed for it, without force" ($app.HasExited -and $app.ExitCode -eq 0)
Check "nothing is left of the program" (-not (Test-Path $target) -and -not (Test-Path $entry) -and -not (Test-Path $shortcut))
Check "the user's library is still there" (Test-Path "$data\library.db")

if (-not $Folder) {  # pictures of what a person sees, to look at afterwards. Enter goes on, and Alt+Y says yes
    $keys = New-Object -ComObject WScript.Shell
    Start-Process $Setup
    foreach ($step in "folder", "tasks", "finished") {
        Start-Sleep $(if ($step -eq "finished") { 40 } else { 6 })
        Screenshot "setup-$step"
        if ($step -ne "finished") { [void]$keys.AppActivate("Setup - $name"); $keys.SendKeys("{ENTER}") }
    }
    Get-Process "car-wallpaper-picker-*" | Stop-Process -Force
    $there = Test-Path "$target\unins000.exe"
    if ($there) { Start-Process "$target\unins000.exe" } else { "No pictures of removing it: something covers the screen here." }
    foreach ($step in $(if ($there) { "question", "done" })) {
        Start-Sleep 10
        Screenshot "remove-$step"
        [void]$keys.AppActivate("$name Uninstall"); $keys.SendKeys($(if ($step -eq "question") { "%y" } else { "{ENTER}" }))
    }
}
if ($failed) { "$failed failed"; exit 1 }
"All fine."
