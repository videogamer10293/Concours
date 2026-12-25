# Checks that the app can set up the AI model on a computer that has nothing for it: no program, no model, no graphics card
# and none of Microsoft's C++ files. It downloads 6 GB. Only for a machine that is thrown away afterwards, because it takes
# files away from Windows and changes its hosts file:
#   powershell -ExecutionPolicy Bypass -File tests/check_model.ps1 -Zip dist/car-wallpaper-picker-<version>-portable.zip
param([Parameter(Mandatory)] [string]$Zip, [Parameter(Mandatory)] [string]$Output, [int]$Port = 8792)

. "$PSScriptRoot\check_tools.ps1"
if (-not $env:CI) { throw "This check changes Windows itself. Run it only on GitHub's machines." }
New-Item -ItemType Directory -Force $Output | Out-Null
$runtime = "msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"

foreach ($site in "www.wsupercars.com", "wsupercars.com", "wallhaven.cc", "www.supercars.net", "supercars.net") {
    Add-Content "$env:SystemRoot\System32\drivers\etc\hosts" "127.0.0.1 $site"  # these are left alone
}
foreach ($file in $runtime) {
    $path = "$env:SystemRoot\System32\$file"
    takeown /f $path | Out-Null
    icacls $path /grant "*S-1-5-32-544:F" | Out-Null
    Rename-Item $path "$file.away"
}
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"  # GitHub's has more copies of them
Check "Windows has none of Microsoft's C++ files" (-not ($runtime | Where-Object { Test-Path "$env:SystemRoot\System32\$_" }))

function Ask-Model($action) {
    (Invoke-RestMethod "http://127.0.0.1:$Port/api/model" -Method Post -ContentType "application/json" -Body "{`"action`": `"$action`"}").setup
}
function Wait-ForSetup($minutes) {
    $until = (Get-Date).AddMinutes($minutes)
    $last, $setup = "", $null
    do {
        Start-Sleep 2
        if ($app.HasExited) { throw "The app has stopped with exit code $($app.ExitCode)." }
        $state = State
        if (-not $state) { $script:late++; continue }  # without a graphics card, the model keeps the whole processor busy
        $setup = $state.setup
        $loaded = Get-Process llama-server -ErrorAction SilentlyContinue | ForEach-Object { $_.Modules } | Where-Object ModuleName -in $runtime
        if ($loaded) { $script:used = $loaded.FileName | Sort-Object -Unique }
        $now = "$($setup.step) $([math]::Floor(4 * $setup.there / $setup.size) * 25)%"
        if ($now -ne $last) { Write-Host "      $(Get-Date -Format HH:mm:ss) $now" }
        $last = $now
    } while ((-not $setup -or $setup.state -eq "working") -and (Get-Date) -lt $until)
    $setup
}

$late = 0
Expand-Archive $Zip $Output
$model = "$Output\$name\model"
$app = Start-Process "$Output\$name\$name.exe" "--no-browser --port $Port" -PassThru
[void]$app.Handle
for ($i = 0; $i -lt 60 -and -not ($state = State); $i++) { Start-Sleep 1 }
Check "the app opens without a model" ($state.setup.state -eq "none" -and -not (Test-Path $model))

Ask-Model "start" | Out-Null
$setup = Wait-ForSetup 5
Check "warns before the large download: $($setup.weak)" ($setup.weak -and $setup.state -eq "partly" -and -not $setup.problem)
Check "and has only downloaded the program" (-not (Get-ChildItem $model -Filter *.gguf*))
$server = "$model\program\llama-server.exe"
Rename-Item "$model\program\msvcp140.dll" "msvcp140.away"
$bare = Run $server "--version"
Rename-Item "$model\program\msvcp140.away" "msvcp140.dll"
Check "the program does need the C++ files that the app added: error $('{0:X}' -f $bare) without them" ($bare -ne 0)

$start = Get-Date
Ask-Model "anyway" | Out-Null
$setup = Wait-ForSetup 20
Check "sets up the model in $([math]::Round(((Get-Date) - $start).TotalMinutes, 1)) minutes $($setup.problem)" ($setup.state -eq "ready" -and -not $setup.problem)
"      The app answered late $late times. Its model used: $($used -join ", ")"
Check "the model uses the C++ files that the app added" ($used -and -not ($used | Where-Object { $_ -notlike "$model\program\*" }))
Check "which gives right answers, in $($setup.tried.seconds) seconds without a graphics card" $setup.tried
$settings = (State).settings
Check "and turns its filters on" ($settings.hide_renders -and $settings.only_photos)
Get-Content "$Output\$name\data\model.log" -Tail 5 -ErrorAction SilentlyContinue | Out-File "$Output\model.txt"

Ask-Model "remove" | Out-Null
$setup = Wait-ForSetup 1
Check "removes it again $($setup.problem)" ($setup.state -eq "none" -and -not (Get-ChildItem $model -Recurse -File))
Stop-Process $app
Finish
