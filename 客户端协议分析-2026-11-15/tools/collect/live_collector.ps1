# Live capture loop (requires admin). Produces small pcapng segments for live_assistant.py.
#
# Gap-minimizing cycle:  stop -> START NEXT -> etl2pcap(previous) -> sleep
# (converting the previous ETL happens while the next capture is already running)
#
# ASCII-ONLY. Do not add non-ASCII text: PowerShell 5.1 reads BOM-less UTF-8 as ANSI
# and mangles it, which has already broken this script twice.
param(
    [string]$WorkDir = 'C:\pkttail',
    [int]$Port = 1201,
    [string]$PortList = '',
    [string]$PortRange = '',
    [int]$IntervalSec = 3,
    [int]$MaxSegments = 0,
    [int]$StartIndex = 1,
    [switch]$AllTcp
)

$ErrorActionPreference = 'Continue'
$outDir = Join-Path $WorkDir 'out'
$log = Join-Path $WorkDir 'collector.log'
$flag = Join-Path $WorkDir 'stop.flag'
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

function Log($m) {
    Add-Content -Path $log -Value ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m) -Encoding ascii
}

Set-Content -Path $log -Value ("=== live collector start " + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + " ===") -Encoding ascii
if (Test-Path $flag) { Remove-Item $flag -Force }

$filterPorts = @($Port)
if ($PortRange -match '^(\d+)-(\d+)$') {
    $lo = [int]$Matches[1]; $hi = [int]$Matches[2]
    if ($hi -lt $lo) { $t = $lo; $lo = $hi; $hi = $t }
    $filterPorts = @()
    for ($p = $lo; $p -le $hi -and $filterPorts.Count -lt 32; $p++) { $filterPorts += $p }
}
if ($PortList -ne '') {
    $filterPorts = @()
    foreach ($piece in ($PortList -split '[,; ]+')) {
        if ($piece -match '^\d+$') { $filterPorts += [int]$piece }
    }
    if ($filterPorts.Count -eq 0) { $filterPorts = @($Port) }
}
if ($AllTcp) {
    Log "AllTcp mode: no port filter (capture everything)"
    (& pktmon filter remove 2>&1) | Out-Null
} else {
    Log ("setup filter tcp ports: " + ($filterPorts -join ', '))
    (& pktmon filter remove 2>&1) | Out-Null
    foreach ($fp in $filterPorts) {
        (& pktmon filter add -t TCP -p $fp 2>&1) | Out-Null
    }
}

$seg = $StartIndex - 1
Log ("start segment index " + ($seg + 1))

$etlA = Join-Path $env:TEMP ("livsegA_" + $PID + ".etl")
$etlB = Join-Path $env:TEMP ("livsegB_" + $PID + ".etl")
if (Test-Path $etlA) { Remove-Item $etlA -Force }
if (Test-Path $etlB) { Remove-Item $etlB -Force }

$cur = $etlA
Log "start first capture"
(& pktmon start --capture --pkt-size 0 --file-name $cur 2>&1) | Out-Null

try {
    while ($true) {
        if (Test-Path $flag) { Log "stop.flag detected"; break }
        if ($MaxSegments -gt 0 -and $seg -ge ($StartIndex - 1 + $MaxSegments)) {
            Log "reached MaxSegments"; break
        }

        Start-Sleep -Seconds $IntervalSec
        $seg++

        & pktmon stop 2>&1 | Out-Null
        $next = $etlB
        if ($cur -eq $etlB) { $next = $etlA }
        if (Test-Path $next) { Remove-Item $next -Force }
        (& pktmon start --capture --pkt-size 0 --file-name $next 2>&1) | Out-Null
        Log ("seg {0} capture restarted" -f $seg)

        $pc = Join-Path $outDir ("seg_{0:D5}.pcapng" -f $seg)
        if (Test-Path $pc) { Remove-Item $pc -Force }
        $curLen = 0
        if (Test-Path $cur) { $curLen = (Get-Item $cur).Length }
        if ($curLen -gt 0) {
            $tmp = $pc + '.tmp'
            & pktmon etl2pcap $cur --out $tmp 2>&1 | Out-Null
            if ((Test-Path $tmp) -and (Get-Item $tmp).Length -gt 0) {
                Move-Item -Force $tmp $pc
                Log ("seg {0} ok {1} bytes (etl {2})" -f $seg, (Get-Item $pc).Length, $curLen)
            } else {
                Log ("seg {0} convert failed (etl {1})" -f $seg, $curLen)
                if (Test-Path $tmp) { Remove-Item $tmp -Force }
            }
        } else {
            Log ("seg {0} no etl data" -f $seg)
        }
        if (Test-Path $cur) { Remove-Item $cur -Force }
        $cur = $next
    }
} finally {
    & pktmon stop 2>&1 | Out-Null
    & pktmon filter remove 2>&1 | Out-Null
    Log ("=== done, last segment index {0} ===" -f $seg)
}
