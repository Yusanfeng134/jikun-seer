# Passive capture with built-in pktmon (requires admin).
# ASCII-only on purpose: Windows PowerShell 5.1 reads BOM-less UTF-8 as ANSI
# and mangles non-ASCII characters, which breaks script loading.
#
# Usage (elevated):
#   powershell -NoProfile -ExecutionPolicy Bypass -File pktmon_capture_ascii.ps1 -Seconds 1800 -OutDir <dir>
# Stops early when <dir>\stop.flag appears.
param(
    [int]$Seconds = 1800,
    [string]$OutDir = 'C:\pvp-train\cap',
    [string]$StopFlag = '',
    [string]$CopyTo = '',
    [switch]$NoProtoFilter,
    [int[]]$Ports = @()
)

$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$log = Join-Path $OutDir 'capture.log'
$flag = if ($StopFlag) { $StopFlag } else { Join-Path $OutDir 'stop.flag' }
$etl = Join-Path $OutDir 'seer.etl'
$pcapng = Join-Path $OutDir 'seer.pcapng'

function Log($msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg
    Add-Content -Path $log -Value $line -Encoding ascii
}

Set-Content -Path $log -Value ("=== pktmon capture start " + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + " ===") -Encoding ascii
if (Test-Path $flag) { Remove-Item $flag -Force }

try {
    Log "clear old filters"
    & pktmon filter remove 2>&1 | Out-Null

    if ($NoProtoFilter) {
        Log "no protocol filter (capture all: TCP + UDP + others)"
    } elseif ($Ports.Count -gt 0) {
        foreach ($pt in $Ports) {
            Log ("add tcp port filter: " + $pt)
            & pktmon filter add -t TCP -p $pt 2>&1 | Out-Null
        }
        (& pktmon filter list 2>&1) | ForEach-Object { Log ("  filter: " + $_) }
    } else {
        Log "add tcp filter"
        & pktmon filter add -t TCP 2>&1 | Out-Null
        (& pktmon filter list 2>&1) | ForEach-Object { Log ("  filter: " + $_) }
    }

    if (Test-Path $etl) { Remove-Item $etl -Force }
    Log ("start capture -> " + $etl + " (max " + $Seconds + "s, or stop.flag)")
    & pktmon start --capture --pkt-size 0 --file-name $etl 2>&1 | ForEach-Object { Log ("  start: " + $_) }
    $rc = $LASTEXITCODE
    if ($rc -ne 0) { Log ("pktmon start failed exit=" + $rc) }

    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 800
        if (Test-Path $flag) { Log "stop.flag detected, stopping early"; break }
    }
} finally {
    Log "stop capture"
    & pktmon stop 2>&1 | ForEach-Object { Log ("  stop: " + $_) }
    & pktmon filter remove 2>&1 | Out-Null

    if (Test-Path $etl) {
        $sz = (Get-Item $etl).Length
        Log ("etl size " + $sz)
        if ($sz -gt 0) {
            Log ("convert to pcapng -> " + $pcapng)
            & pktmon etl2pcap $etl --out $pcapng 2>&1 | ForEach-Object { Log ("  etl2pcap: " + $_) }
            if (Test-Path $pcapng) {
                Log ("pcapng size " + (Get-Item $pcapng).Length)
            } else {
                Log "pcapng not created"
            }
        }
    } else {
        Log "etl missing"
    }

    if ($CopyTo) {
        try {
            New-Item -ItemType Directory -Force -Path $CopyTo | Out-Null
            foreach ($f in @($log, $pcapng, $etl)) {
                if (Test-Path $f) {
                    Copy-Item $f -Destination $CopyTo -Force
                    Log ("copied " + (Split-Path $f -Leaf) + " -> " + $CopyTo)
                }
            }
        } catch {
            Log ("copy failed: " + $_.Exception.Message)
        }
    }
    Log "=== done ==="
}
