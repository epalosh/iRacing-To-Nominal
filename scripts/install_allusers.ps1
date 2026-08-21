# Installs the streamer for EVERY account on this PC, in one shot.
#
# Unlike install_desktop_shortcut.ps1 / install_autostart.ps1 (which are per-user
# and need no admin), this writes to the machine-wide Public Desktop, All Users
# Start Menu, and All Users Startup folders — so accounts that have never logged
# in yet also get the app. Those folders are Administrators-only, so this script
# needs elevation and will prompt for it (UAC) if not already elevated.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_allusers.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\install_allusers.ps1 -Remove
#
# The app itself must live on a path every account can read AND write (it keeps
# config.toml, roster.json, connection_state.json and its log next to the code).
# C:\ProgramData\iRacingNominal is the intended home; see README "Multi-user".
#
param([switch]$Remove, [switch]$NoElevate)

$ErrorActionPreference = "Stop"

$isAdmin = ([Security.Principal.WindowsPrincipal] `
    [Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    if ($NoElevate) { throw "Needs an elevated PowerShell (Run as administrator)." }
    Write-Host "Machine-wide install needs admin rights - requesting elevation..."
    $argList = @(
        "-ExecutionPolicy", "Bypass", "-NoProfile",
        "-File", "`"$PSCommandPath`"", "-NoElevate"
    )
    if ($Remove) { $argList += "-Remove" }
    Start-Process powershell -Verb RunAs -ArgumentList $argList -Wait
    return
}

$proj    = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $proj ".venv\Scripts\pythonw.exe"
$script  = Join-Path $proj "run.pyw"
$icon    = Join-Path $proj "assets\iracing_nominal.ico"

# Machine-wide shell folders. Read them from the registry rather than hardcoding,
# so a relocated ProgramData / Public profile still resolves correctly.
$shellFolders = Get-ItemProperty `
    "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
$targets = @(
    @{ Name = "iRacing to Nominal.lnk";        Dir = $shellFolders.'Common Desktop';   Style = 1 }
    @{ Name = "iRacing to Nominal.lnk";        Dir = $shellFolders.'Common Programs';  Style = 1 }
    @{ Name = "iRacingNominalStreamer.lnk";    Dir = $shellFolders.'Common Startup';   Style = 7 }
)

if ($Remove) {
    foreach ($t in $targets) {
        $lnk = Join-Path $t.Dir $t.Name
        if (Test-Path $lnk) { Remove-Item $lnk -Force; Write-Host "Removed $lnk" }
    }
    Write-Host "Machine-wide shortcuts removed. Per-user copies (if any) are untouched."
    return
}

if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found at $pythonw - create the venv first." }
if (-not (Test-Path $script))  { throw "run.pyw not found at $script." }

# Warn loudly if the app sits somewhere other accounts cannot use. A per-profile
# path (C:\Users\<someone>\...) is readable only by that user and Administrators,
# so the shortcuts would exist for everyone but fail for everyone else.
if ($proj -like "$env:SystemDrive\Users\*" -and $proj -notlike "$env:PUBLIC\*") {
    Write-Warning "The app lives in a user profile ($proj)."
    Write-Warning "Other accounts cannot read it. Move it to C:\ProgramData\iRacingNominal first."
}

$ws = New-Object -ComObject WScript.Shell
foreach ($t in $targets) {
    if (-not (Test-Path $t.Dir)) { New-Item -ItemType Directory $t.Dir -Force | Out-Null }
    $lnk = Join-Path $t.Dir $t.Name
    $sc = $ws.CreateShortcut($lnk)
    $sc.TargetPath = $pythonw
    $sc.Arguments = '"' + $script + '"'
    $sc.WorkingDirectory = $proj
    $sc.WindowStyle = $t.Style
    $sc.Description = "iRacing to Nominal telemetry streamer"
    if (Test-Path $icon) { $sc.IconLocation = "$icon,0" }
    $sc.Save()
    Write-Host "Created $lnk"
}

Write-Host ""
Write-Host "Installed for all accounts on this PC:"
Write-Host "  * Desktop + Start Menu shortcut (every user, including new ones)"
Write-Host "  * Launches windowless at every logon"
Write-Host "Remove with:  scripts\install_allusers.ps1 -Remove"
