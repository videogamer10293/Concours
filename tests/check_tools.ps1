# What check_installer.ps1 and check_portable.ps1 have in common. They set $program, $Port and $Output.

$ErrorActionPreference = "Stop"
$name = "Concours"
$runtime = "EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
$script:failed = 0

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
function State { try { Invoke-RestMethod "http://127.0.0.1:$Port/api/state" -TimeoutSec 5 } catch { } }
function Start-App($options) {  # without internet, so that the website is left alone
    $env:HTTPS_PROXY = "http://127.0.0.1:9"
    $script:app = Start-Process $program $options -PassThru
    [void]$app.Handle
    $env:HTTPS_PROXY = ""
}
function Wait-ForPage {  # the page tells the app which screen it is on, so then the window really shows it
    for ($i = 0; $i -lt 120; $i++) {
        $state = State
        if ($state.window -and $(if ($state.screen) { $state.screen.page } else { $state.settings.screen })) { break }  # else: until 0.12.0
        Start-Sleep 1
    }
    $state
}
function Open($options) { Start-App $options; Wait-ForPage }
function Computer {
    "$((Get-CimInstance Win32_OperatingSystem).Caption) $([Environment]::OSVersion.Version), WebView2 before: $(WebView2Version)"
}
function Finish {
    if ($failed) { "$failed failed"; exit 1 }
    "All fine."
    exit 0
}
function Screenshot($file) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $area = [Windows.Forms.SystemInformation]::VirtualScreen
    $picture = New-Object Drawing.Bitmap $area.Width, $area.Height
    [Drawing.Graphics]::FromImage($picture).CopyFromScreen($area.Location, [Drawing.Point]::Empty, $area.Size)
    $picture.Save("$Output\$file.png")
}
