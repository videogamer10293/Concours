# Checks that the app can update itself, from the packages of this version to those of a newer one.
#   powershell -ExecutionPolicy Bypass -File tests/check_update.ps1 -Now dist -Newer <folder with packages of a later version>
# It needs Python for tests/fake_github.py, which stands in for GitHub. The app gets no internet here.
# With -PortableOnly it leaves out the installer, which would change the computer.
param([Parameter(Mandatory)] [string]$Now, [Parameter(Mandatory)] [string]$Newer, [switch]$PortableOnly, [string]$Python = "python",
      [string]$Output = "$env:TEMP\check-update", [int]$Port = 8787)

. "$PSScriptRoot\check_tools.ps1"
if (Test-Path $Output) { throw "$Output already exists." }
New-Item -ItemType Directory -Force "$Output\portable", "$Output\temp" | Out-Null
$options = "--port $Port --updates-from http://127.0.0.1:$($Port + 1)"

function Package($folder, $kind) { (Get-Item "$folder\concours-*-$kind").FullName }
function Version($folder) { [regex]::Match((Package $folder "portable.zip"), "-(\d+\.\d+\.\d+)-").Groups[1].Value }
function Ask($path, $body) { Invoke-RestMethod "http://127.0.0.1:$Port$path" -Method Post -ContentType "application/json" -Body $body | Out-Null }
function Copies { @(Get-Process $name -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $program }) }
function Check-Update($folder) {  # `$folder` has the data
    $state = Open $options
    Check "version $($state.version) opens" ($state.version -eq (Version $Now))
    Ask "/api/settings" '{"hide_white": false}'
    for ($i = 0; $i -lt 40 -and -not $state.update; $i++) { Start-Sleep -Milliseconds 500; $state = State }
    Check "it tells about version $($state.update.version) and can update to it" ($state.update.version -eq (Version $Newer) -and $state.update.possible)
    $started = Get-Date
    Ask "/api/update" "{}"
    for ($i = 0; $i -lt 180; $i++) {
        Start-Sleep -Milliseconds 500
        $state = State
        if ($state.update.problem -or ($state.version -eq (Version $Newer) -and $state.window -and $state.screen.page)) { break }
    }
    Check "after $([int]((Get-Date) - $started).TotalSeconds) seconds version $($state.version) is open $($state.update.problem)" ($state.version -eq (Version $Newer))
    Check "with the same choices" ($state.settings.hide_white -eq $false)
    Check "the old one ended by itself (code $($app.ExitCode))" ($app.HasExited -and $app.ExitCode -eq 0)
    $copies = Copies
    Check "one copy is running" ($copies.Count -eq 1)
    for ($i = 0; $i -lt 60 -and (Test-Path "$folder\update"); $i++) { Start-Sleep -Milliseconds 500 }
    Check "nothing is left of the download" (-not (Test-Path "$folder\update"))
    [void]$copies[0].Handle
    [void]$copies[0].CloseMainWindow()
    Check "closes" ($copies[0].WaitForExit(40000) -and $copies[0].ExitCode -eq 0)
}

Computer
$github = Start-Process $Python "`"$PSScriptRoot\fake_github.py`" `"$((Get-Item $Newer).FullName)`" $($Port + 1)" -PassThru -WindowStyle Hidden
try {
    "-- the zip file"
    $usual = $env:TEMP, $env:TMP
    $env:TEMP = $env:TMP = "$Output\temp"  # these folders are usually inside the real one, where the app refuses to stay
    Expand-Archive (Package $Now "portable.zip") "$Output\portable"
    $place = "$Output\portable\$name"
    $program = "$place\$name.exe"
    New-Item -ItemType Directory "$place\Wallpapers" | Out-Null
    Set-Content "$place\Wallpapers\car.jpg" "x"
    Set-Content "$place\_internal\old.txt" "x"
    Check-Update "$place\data"
    Check "the user's wallpapers are still there" (Test-Path "$place\Wallpapers\car.jpg")
    Check "files that the new version does not have are gone" (-not (Test-Path "$place\_internal\old.txt"))
    $env:TEMP, $env:TMP = $usual
    if ($PortableOnly) { Finish }

    "-- the installer"
    $place = "$env:LOCALAPPDATA\Programs\$name"
    $program = "$place\$name.exe"
    if ((Test-Path $place) -or (Test-Path "$env:LOCALAPPDATA\$name")) { throw "The app is or was installed here. This check would remove it." }
    Check "installs" ((Run (Package $Now "setup.exe") "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART") -eq 0)
    Check-Update "$env:LOCALAPPDATA\$name\data"
    Check "is removed" ((Run "$place\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART") -eq 0)
    Remove-Item -Recurse "$env:LOCALAPPDATA\$name"  # or it would not be a new computer for the checks that follow
} finally {
    Stop-Process $github -ErrorAction SilentlyContinue
}
Finish
