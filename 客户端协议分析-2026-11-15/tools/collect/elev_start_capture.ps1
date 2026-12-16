# One-shot elevated launcher (ASCII-only).
#
# What it does:
#   1) stop any stray pktmon session
#   2) copy the capture script into an ASCII-only dir (C:\pktcap) so the
#      scheduled-task command line needs no nested quotes and no non-ASCII path
#   3) register + run a scheduled task so the capture survives the caller's
#      job object (an elevated child of the tool call gets killed on return,
#      which truncated the ETL before)
#
# Usage (elevated):
#   powershell -NoProfile -ExecutionPolicy Bypass -File elev_start_capture.ps1 `
#       -SourceScript <path> -WorkDir C:\pktcap -CopyTo <workspace capture dir> -Seconds 1200
param(
    [Parameter(Mandatory = $true)][string]$SourceScript,
    [string]$WorkDir = 'C:\pktcap',
    [string]$CopyTo = '',
    [int]$Seconds = 1200,
    [string]$TaskName = 'SeerPktCap',
    [switch]$NoProtoFilter,
    [int[]]$Ports = @()
)

$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
$log = Join-Path $WorkDir 'launcher.log'
function Log($m) {
    Add-Content -Path $log -Value ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m) -Encoding ascii
}

Set-Content -Path $log -Value ("=== launcher start " + (Get-Date -Format 'HH:mm:ss') + " ===") -Encoding ascii

Log "stop stray pktmon"
(& pktmon stop 2>&1) | ForEach-Object { Log ("  " + $_) }
(& pktmon filter remove 2>&1) | Out-Null

$capScript = Join-Path $WorkDir 'cap.ps1'
Copy-Item -Path $SourceScript -Destination $capScript -Force
Log ("copied capture script -> " + $capScript + " (" + (Get-Item $capScript).Length + " bytes)")

(& schtasks /delete /tn $TaskName /f 2>&1) | ForEach-Object { Log ("  delete: " + $_) }

# 注意：这里故意不加内层引号，路径全部是 ASCII 且无空格
$inner = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File ' + $capScript +
         ' -Seconds ' + $Seconds + ' -OutDir ' + $WorkDir
if ($CopyTo) { $inner = $inner + ' -CopyTo ' + $CopyTo }
if ($NoProtoFilter) { $inner = $inner + ' -NoProtoFilter' }
if ($Ports.Count -gt 0) { $inner = $inner + ' -Ports ' + ($Ports -join ',') }
# 计划任务的 /tr 只接受一项，且不能带内层引号；上面已保证路径为 ASCII 无空格

Log ("schtasks create tr: " + $inner)
(& schtasks /create /f /tn $TaskName /tr $inner /sc once /st 23:59 /rl highest 2>&1) |
    ForEach-Object { Log ("  create: " + $_) }

Log "schtasks run"
(& schtasks /run /tn $TaskName 2>&1) | ForEach-Object { Log ("  run: " + $_) }

Start-Sleep -Seconds 3
if (Test-Path (Join-Path $WorkDir 'capture.log')) {
    Log "capture.log present -> capture started"
    (Get-Content (Join-Path $WorkDir 'capture.log') -Encoding ascii) | ForEach-Object { Log ("  cap: " + $_) }
} else {
    Log "capture.log NOT present -> capture did not start"
}
Log "=== launcher done ==="
