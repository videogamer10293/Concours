# Checks the finished zip file: unpack, open, move, update, and folders where the app cannot stay.
#   powershell -ExecutionPolicy Bypass -File tests/check_portable.ps1 -Zip dist/concours-<version>-portable.zip
# The app gets no internet here, so the website is left alone. If WebView2 is missing, the app offers to install it.
param([Parameter(Mandatory)] [string]$Zip, [string]$Output = "$env:TEMP\check-portable", [int]$Port = 8794)

. "$PSScriptRoot\check_tools.ps1"
if (Test-Path "$Output\first") { throw "$Output\first already exists." }
$apart = "$env:LOCALAPPDATA\$name"
$wasThere = Test-Path $apart
$first, $second = "$Output\first", "$Output\moved, with $([char]0xE9) and spaces"
New-Item -ItemType Directory -Force $first, $second, "$Output\temp" | Out-Null
$usual = $env:TEMP, $env:TMP
$env:TEMP = $env:TMP = "$Output\temp"  # these folders are usually inside the real one, where the app refuses to stay
$options = "--port $Port"

function Wait-ForWindow {
    for ($i = 0; $i -lt 60 -and -not $app.HasExited -and $app.MainWindowHandle -eq 0; $i++) { Start-Sleep 1; $app.Refresh() }
}
function Close-App {
    Wait-ForWindow  # settings from an earlier start are there before the window is
    Start-Sleep 2
    [void]$app.CloseMainWindow()
    [void]$app.WaitForExit(40000)
    $app.HasExited -and $app.ExitCode -eq 0
}
function Message($what, $picture) {  # the app must show a message instead of its page. Its window's title is the same
    Start-App $options
    Wait-ForWindow
    Check $what (-not $app.HasExited -and $app.MainWindowHandle -ne 0 -and -not (State))
    if ($picture) { Screenshot $picture }
    [void]$app.CloseMainWindow()
    if (-not $app.WaitForExit(10000)) { $app.Kill() }
}
function Set-Folder($folder) {
    $body = [Text.Encoding]::UTF8.GetBytes((@{ folder = $folder } | ConvertTo-Json))
    Invoke-RestMethod "http://127.0.0.1:$Port/api/settings" -Method Post -ContentType "application/json" -Body $body | Out-Null
}

Computer
$version = [regex]::Match($Zip, "-(\d+\.\d+\.\d+)-portable\.zip$").Groups[1].Value
Expand-Archive $Zip $first
# File Explorer marks what it unpacks from a downloaded zip file like this, and .NET does not load marked files by itself. For the program, Windows would ask first
Get-ChildItem $first -Recurse -File -Exclude "$name.exe" | ForEach-Object { Set-Content -LiteralPath $_.FullName -Stream Zone.Identifier -Value "[ZoneTransfer]", "ZoneId=3" }
$program = "$first\$name\$name.exe"
$answer = "$Output\find-car.txt"
[void](Run $program "--find-car `"$PSScriptRoot\drawn_car.png`" `"$answer`"")
$found = Get-Content $answer -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
Check "finds the car in a picture: $($found.car -join ', ')" ($found.works -and $found.car[1] -gt 0.5)
if (WebView2Version) {
    $state = Open $options
} else {
    Start-App $options
    Start-Sleep 15
    Screenshot "webview2-question"
    $keys = New-Object -ComObject WScript.Shell
    [void]$keys.AppActivate($name)
    $keys.SendKeys("%y")
    Start-Sleep 4
    Screenshot "webview2-progress"
    $state = Wait-ForPage
    Check "adds WebView2 when it is missing: $(WebView2Version)" (WebView2Version)
}
Check "opens as version $($state.version), with files that are marked as downloaded" ($state.version -eq $version)
Check "its window shows the page, which is on a screen of $($state.screen.page -join ' x ')" $state.screen.page
Check "keeps its data in its own folder" (Test-Path "$first\$name\data\library.db")
Check "and nowhere else" ((Test-Path $apart) -eq $wasThere)
if ($env:CI) {  # it changes the desktop. Windows does not let anyone move the folder that it shows, so this is another one
    New-Item -ItemType Directory -Force "$Output\shown" | Out-Null
    Set-Folder "$Output\shown"
    Add-Type -AssemblyName System.Drawing
    $picture = New-Object Drawing.Bitmap 1920, 1080
    $picture.Save("$Output\shown\car.jpg", [Drawing.Imaging.ImageFormat]::Jpeg)
    $now = Invoke-RestMethod "http://127.0.0.1:$Port/api/slideshow" -Method Post -ContentType "application/json" -Body '{"minutes": 30}'
    Check "starts the slideshow of Windows: $($now | ConvertTo-Json -Compress)" ($now.running -and $now.ours -and $now.shuffle -and $now.minutes -eq 30)
}
Set-Folder $state.own_folder
Check "closes" (Close-App)

for ($i = 0; Test-Path "$first\$name"; $i++) {  # a virus scanner may still be reading the new files
    try { Move-Item "$first\$name" $second } catch { if ($i -ge 20) { throw }; Start-Sleep 1 }
}
$program = "$second\$name\$name.exe"
$state = Open $options
Check "opens after it was moved" ($state.version -eq $version)
Check "the folder for wallpapers moved along: $($state.settings.folder)" ($state.settings.folder -eq "$second\$name\Wallpapers")
Check "closes" (Close-App)
Expand-Archive $Zip $second -Force
$state = Open $options
Check "keeps its settings when a new version is put over it" ($state.settings.folder -eq "$second\$name\Wallpapers")
Check "closes" (Close-App)

$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls "$second\$name\data" /deny "*${me}:(OI)(CI)(W,D,DC)" | Out-Null
Message "says so when it cannot write to its folder" $(if ($env:CI) { "cannot-write" })
icacls "$second\$name\data" /remove:d "*$me" | Out-Null
$env:TEMP = $env:TMP = $second
Message "says so in a temporary folder" $(if ($env:CI) { "temporary" })
$env:TEMP, $env:TMP = $usual
Finish
