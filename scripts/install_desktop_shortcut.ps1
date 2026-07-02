# Creates (or removes) a Desktop shortcut that launches the windowless tray app.
# No admin rights needed. Run from the project root:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_desktop_shortcut.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\install_desktop_shortcut.ps1 -Remove
#
param([switch]$Remove)

$ErrorActionPreference = "Stop"
$proj = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath('Desktop')
$lnk = Join-Path $desktop "iRacing to Nominal.lnk"

if ($Remove) {
    if (Test-Path $lnk) {
        Remove-Item $lnk -Force
        Write-Host "Removed desktop shortcut: $lnk"
    } else {
        Write-Host "No desktop shortcut found."
    }
    return
}

$pythonw = Join-Path $proj ".venv\Scripts\pythonw.exe"
$script  = Join-Path $proj "run.pyw"
$icon    = Join-Path $proj "assets\iracing_nominal.ico"
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found at $pythonw - create the venv first." }
if (-not (Test-Path $script))  { throw "run.pyw not found at $script." }
if (-not (Test-Path $icon)) {
    Write-Host "Icon not found at $icon - generating it..."
    & $pythonw (Join-Path $proj "scripts\make_icon.py")
}

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = $pythonw
$sc.Arguments = '"' + $script + '"'
$sc.WorkingDirectory = $proj
$sc.WindowStyle = 1          # normal (the app opens its dashboard window)
$sc.Description = "iRacing to Nominal telemetry streamer"
if (Test-Path $icon) { $sc.IconLocation = "$icon,0" }
$sc.Save()

Write-Host "Created desktop shortcut: $lnk"
Write-Host "Double-click it to launch the streamer (also lives in the system tray)."
Write-Host "Remove it with:  scripts\install_desktop_shortcut.ps1 -Remove"
