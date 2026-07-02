# Adds (or removes) a per-user logon autostart entry for the streamer.
# Uses a Startup-folder shortcut, which needs NO admin rights and is easy to
# remove. Run from the project root:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1 -Remove
#
param([switch]$Remove)

$ErrorActionPreference = "Stop"
$proj = Split-Path -Parent $PSScriptRoot
$startup = [Environment]::GetFolderPath('Startup')
$lnk = Join-Path $startup "iRacingNominalStreamer.lnk"

if ($Remove) {
    if (Test-Path $lnk) {
        Remove-Item $lnk -Force
        Write-Host "Removed autostart shortcut: $lnk"
    } else {
        Write-Host "No autostart shortcut found."
    }
    return
}

$pythonw = Join-Path $proj ".venv\Scripts\pythonw.exe"
$script  = Join-Path $proj "run.pyw"
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found at $pythonw - create the venv first." }
if (-not (Test-Path $script))  { throw "run.pyw not found at $script." }

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = $pythonw
$sc.Arguments = '"' + $script + '"'
$sc.WorkingDirectory = $proj
$sc.WindowStyle = 7          # minimized / no window
$sc.Description = "iRacing to Nominal telemetry streamer"
$sc.Save()

Write-Host "Created autostart shortcut: $lnk"
Write-Host "It launches the windowless tray app at every logon."
Write-Host "Remove it with:  scripts\install_autostart.ps1 -Remove"
