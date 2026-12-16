# Start the live capture loop as admin (single UAC), detached via a scheduled task.
# ASCII-only.
param(
    [string]$WorkDir = 'C:\pkttail',
    [int]$Port = 1201,
    [string]$PortList = '',
    [string]$PortRange = '',
    [switch]$AllTcp,
    [int]$IntervalSec = 3,
    [int]$MaxSegments = 0,
    [string]$TaskName = 'SeerLiveCap'
)

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$collector = Join-Path $here 'live_collector.ps1'
if (-not (Test-Path $collector)) { throw "missing $collector" }

New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
$log = Join-Path $WorkDir 'launcher.log'
function Log($m) { Add-Content -Path $log -Value ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m) -Encoding ascii }

$capDir = Join-Path $WorkDir 'bin'
New-Item -ItemType Directory -Force -Path $capDir | Out-Null
$capScript = Join-Path $capDir 'live_collector.ps1'
Copy-Item $collector $capScript -Force

# Archive existing segments so the new run can restart numbering without overwriting them.
$outDir = Join-Path $WorkDir 'out'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$old = Get-ChildItem $outDir -Filter 'seg_*.pcapng' -ErrorAction SilentlyContinue
if ($old -and $old.Count -gt 0) {
    $arch = Join-Path $outDir ("archive_" + (Get-Date -Format 'HHmmss'))
    New-Item -ItemType Directory -Force -Path $arch | Out-Null
    $old | Move-Item -Destination $arch -Force
    Log ("archived {0} old segments -> {1}" -f $old.Count, $arch)
}

Set-Content -Path $log -Value ("=== live launcher " + (Get-Date -Format 'HH:mm:ss') + " ===") -Encoding ascii
Log "stop stray pktmon"
(& pktmon stop 2>&1) | ForEach-Object { Log ("  " + $_) }

(& schtasks /delete /tn $TaskName /f 2>&1) | ForEach-Object { Log ("  delete: " + $_) }

$inner = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File ' + $capScript +
         ' -WorkDir ' + $WorkDir + ' -Port ' + $Port +
         ' -IntervalSec ' + $IntervalSec + ' -MaxSegments ' + $MaxSegments
if ($PortList -ne '') { $inner = $inner + ' -PortList ' + $PortList }
if ($PortRange -ne '') { $inner = $inner + ' -PortRange ' + $PortRange }
if ($AllTcp) { $inner = $inner + ' -AllTcp' }
Log ("create tr: " + $inner)
(& schtasks /create /f /tn $TaskName /tr $inner /sc once /st 23:59 /rl highest 2>&1) |
    ForEach-Object { Log ("  create: " + $_) }

Log "run task"
(& schtasks /run /tn $TaskName 2>&1) | ForEach-Object { Log ("  run: " + $_) }

Start-Sleep -Seconds 8
$colLog = Join-Path $WorkDir 'collector.log'
if (Test-Path $colLog) {
    Log "collector.log present"
    (Get-Content $colLog -Encoding ascii) | ForEach-Object { Log ("  col: " + $_) }
    Get-ChildItem (Join-Path $WorkDir 'out') -File -ErrorAction SilentlyContinue |
        ForEach-Object { Log ("  out: " + $_.Name + " " + $_.Length) }
} else {
    Log "collector.log NOT present"
}
Log "=== launcher done ==="
