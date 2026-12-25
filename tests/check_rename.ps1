# Checks that people who have version 0.11, which was called Car wallpaper picker, keep their choices when they update.
#   powershell -ExecutionPolicy Bypass -File tests/check_rename.ps1 -Earlier <folder with the packages of 0.11> -New dist
# With -PortableOnly it leaves out the installer, which would change the computer. The app gets no internet here.
param([Parameter(Mandatory)] [string]$Earlier, [Parameter(Mandatory)] [string]$New, [switch]$PortableOnly,
      [string]$Output = "$env:TEMP\check-rename", [int]$Port = 8791)

. "$PSScriptRoot\check_tools.ps1"
$old = "Car wallpaper picker"
$options = "--port $Port"
if (Test-Path $Output) { throw "$Output already exists." }
New-Item -ItemType Directory -Force "$Output\portable", "$Output\temp" | Out-Null

function Package($folder, $kind) { (Get-Item "$folder\*-$kind").FullName }
function Choose {  # something that is not the usual setting
    Invoke-RestMethod "http://127.0.0.1:$Port/api/settings" -Method Post -ContentType "application/json" -Body '{"hide_white": false}' | Out-Null
}
function Close-App {
    for ($i = 0; $i -lt 60 -and $app.MainWindowHandle -eq 0; $i++) { Start-Sleep 1; $app.Refresh() }
    Start-Sleep 2
    [void]$app.CloseMainWindow()
    $app.WaitForExit(40000)
}
Computer

"-- the zip file, unpacked beside the old folder"
$usual = $env:TEMP, $env:TMP
$env:TEMP = $env:TMP = "$Output\temp"  # these folders are usually inside the real one, where the app refuses to stay
Expand-Archive (Package $Earlier "portable.zip") "$Output\portable"
$program = "$Output\portable\$old\$old.exe"
if (-not (WebView2Version)) {  # or the app would ask about it. check_portable.ps1 checks that
    Check "adds WebView2" ((Run "$Output\portable\$old\_internal\MicrosoftEdgeWebview2Setup.exe" "/silent /install") -eq 0 -and (WebView2Version))
}
$before = Open $options
Check "version $($before.version) opens" ($before.settings.screen -and $before.version -ne "")
Choose
New-Item -ItemType Directory "$Output\portable\$old\Wallpapers" | Out-Null
Set-Content "$Output\portable\$old\Wallpapers\car.jpg" "x"
Check "closes" (Close-App)
Expand-Archive (Package $New "portable.zip") "$Output\portable"
$program = "$Output\portable\$name\$name.exe"
$after = Open $options
Check "$name opens with the earlier choices" ($after.settings.screen -and $after.settings.hide_white -eq $false)
Check "and with the wallpapers" (Test-Path "$Output\portable\$name\Wallpapers\car.jpg")
Check "the old folder has no choices any more" (-not (Test-Path "$Output\portable\$old\data"))
Check "closes" (Close-App)
$env:TEMP, $env:TMP = $usual
if ($PortableOnly) { Finish }

"-- the installer, while the old app is open"
$programs = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"
$target = "$env:LOCALAPPDATA\Programs\$old"  # an update stays where the app is
$entry = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{18AEB0A7-AEE6-43AC-9AF5-AADE6B9BD344}_is1"
if ((Test-Path $entry) -or (Test-Path "$env:LOCALAPPDATA\$old") -or (Test-Path "$env:LOCALAPPDATA\$name")) {
    throw "The app is or was installed here. This check would remove it."
}
$quiet = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /TASKS=desktopicon"
Check "installs the earlier version" ((Run (Package $Earlier "setup.exe") $quiet) -eq 0)
$program = "$target\$old.exe"
$before = Open $options
Check "version $($before.version) opens" $before.settings.screen
Choose
New-Item -ItemType Directory "$env:LOCALAPPDATA\$old\model" | Out-Null
Set-Content "$env:LOCALAPPDATA\$old\model\some.gguf" "x"
Check "updates to $name" ((Run (Package $New "setup.exe") $quiet.Replace(" /TASKS=desktopicon", "")) -eq 0)
Check "the old app was closed for it, without force" ($app.HasExited -and $app.ExitCode -eq 0)
Check "listed as $((Get-ItemProperty $entry).DisplayName)" ((Get-ItemProperty $entry).DisplayName -like "$name*")
foreach ($place in $programs, [Environment]::GetFolderPath("Desktop")) {
    Check "only the new shortcut is in $place" ((Test-Path "$place\$name - car wallpapers.lnk") -and -not (Test-Path "$place\$old.lnk"))
}
Check "the old program is gone" (-not (Test-Path $program))
$program = "$target\$name.exe"
$after = Open $options
Check "$name opens with the earlier choices" ($after.settings.screen -and $after.settings.hide_white -eq $false)
Check "the model came along" (Test-Path "$env:LOCALAPPDATA\$name\model\some.gguf")
Check "nothing is left under the old name" (-not (Test-Path "$env:LOCALAPPDATA\$old"))
Check "is removed" ((Run "$target\unins000.exe" $quiet) -eq 0)
for ($i = 0; $i -lt 30 -and (Test-Path $target); $i++) { Start-Sleep 1 }
Check "nothing is left of the program" (-not (Test-Path $target) -and -not (Test-Path $entry) -and -not (Test-Path "$programs\$name - car wallpapers.lnk"))
Remove-Item -Recurse "$env:LOCALAPPDATA\$name"  # so that the next check starts like on a new computer
Finish
