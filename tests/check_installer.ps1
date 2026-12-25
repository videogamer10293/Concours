# Checks the finished installer from start to end: install, open, update and remove while the app is open.
#   powershell -ExecutionPolicy Bypass -File tests/check_installer.ps1 -Setup dist/car-wallpaper-picker-<version>-setup.exe
# With -Folder it installs there and adds no Start menu entry. The app gets no internet here, so the website is left alone.
param([Parameter(Mandatory)] [string]$Setup, [string]$Folder, [string]$Output = "$env:TEMP\check-installer", [int]$Port = 8793)

. "$PSScriptRoot\check_tools.ps1"
$target = if ($Folder) { $Folder } else { "$env:LOCALAPPDATA\Programs\$name" }
$program = "$target\$name.exe"
$shortcut = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\$name.lnk"
$entry = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{18AEB0A7-AEE6-43AC-9AF5-AADE6B9BD344}_is1"
$data = "$Output\data"
if (Test-Path $entry) { throw "The app is already installed here. This check would remove it." }
if (Test-Path $target) { throw "$target already exists." }
if (Test-Path $data) { throw "$data already exists." }
New-Item -ItemType Directory -Force $Output | Out-Null

function Install($log) {
    $arguments = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=`"$Output\$log.txt`""
    if ($Folder) { $arguments += " /NOICONS /DIR=`"$Folder`"" }
    Run $Setup $arguments
}
Computer
Check "installs" ((Install "install") -eq 0)
Check "the program is there" (Test-Path $program)
Check "WebView2 is there: $(WebView2Version)" (WebView2Version)
if (-not $Folder) { Check "Start menu entry" (Test-Path $shortcut) }
$installed = Get-ItemProperty $entry
Check "listed among the installed apps: $($installed.DisplayName)" ($Setup -like "*-$($installed.DisplayVersion)-setup.exe")

$options = "--port $Port --data `"$data`""
$state = Open $options
Check "the app opens as version $($state.version)" ($state.version -eq $installed.DisplayVersion)
Check "its window shows the page, which reports a screen of $($state.settings.screen -join ' x ')" $state.settings.screen
if (-not $Folder) { Start-Sleep 3; Screenshot "app" }

Check "updates while the app is open" ((Install "update") -eq 0)
Check "the app was closed for it, without force" ($app.HasExited -and $app.ExitCode -eq 0)
$again = Open $options
Check "opens again with the same settings" ($again.settings.screen -and "$($again.settings.screen)" -eq "$($state.settings.screen)")

$model = "$env:LOCALAPPDATA\$name\model"  # where the app would have put the model. These files only have its names
$pretend = -not (Test-Path $model)
if ($pretend) {
    New-Item -ItemType Directory -Force "$model\program" | Out-Null
    foreach ($file in "Qwen3VL-8B-Instruct-Q4_K_M.gguf", "mmproj-Qwen3VL-8B-Instruct-F16.gguf.part", "program\llama-server.exe", "their-own.gguf") {
        Set-Content "$model\$file" "x"
    }
}
Check "is removed while the app is open" ((Run "$target\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART") -eq 0)
for ($i = 0; $i -lt 30 -and (Test-Path $target); $i++) { Start-Sleep 1 }
Check "the app was closed for it, without force" ($app.HasExited -and $app.ExitCode -eq 0)
Check "nothing is left of the program" (-not (Test-Path $target) -and -not (Test-Path $entry) -and -not (Test-Path $shortcut))
if ($pretend) {
    Check "nor of the model, except what the app did not download" ("$(Get-ChildItem $model -Recurse -Name)" -eq "their-own.gguf")
    Remove-Item -Recurse $model
}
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
Finish
