# One-click launcher for the live assistant (non-admin).
# ASCII-only (PowerShell 5.1 mangles BOM-less UTF-8 non-ASCII text).
#
# Usage:
#   right-click -> Run with PowerShell
#   or:  powershell -ExecutionPolicy Bypass -File run_live_assistant.ps1
#   or:  powershell -ExecutionPolicy Bypass -File run_live_assistant.ps1 -Once
param(
    [string]$Dir = 'C:\pkttail\out',
    [int]$Port = 1201,
    [switch]$Once
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$tools = Split-Path -Parent $here
$env:PYTHONPATH = $tools
$env:PYTHONIOENCODING = 'utf-8'

$py = 'C:\pvp-train\venv\Scripts\python.exe'
if (-not (Test-Path $py)) { Write-Host "python not found: $py" -ForegroundColor Red; exit 1 }
if (-not (Test-Path $Dir)) {
    Write-Host "No capture segments at $Dir" -ForegroundColor Yellow
    Write-Host "Start the collector first (admin, one UAC):" -ForegroundColor Yellow
    Write-Host "  powershell -ExecutionPolicy Bypass -File tools\collect\start_live.ps1" -ForegroundColor Yellow
    exit 2
}

$args2 = @("$here\live_assistant.py", '--dir', $Dir, '--port', "$Port")
$snap = Join-Path $here '..\..\capture\live_view.txt'
$args2 += @('--snapshot', $snap)
if ($Once) { $args2 += '--once' }
Write-Host "Running: $py $($args2 -join ' ')" -ForegroundColor DarkGray
Write-Host "Snapshot file: $snap" -ForegroundColor DarkGray
& $py @args2
