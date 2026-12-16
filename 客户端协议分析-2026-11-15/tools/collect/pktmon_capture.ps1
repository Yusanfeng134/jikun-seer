# 用 Windows 自带的 pktmon 被动抓包（需要管理员权限）
#
# 为什么不用 Frida：本机 Frida 17 注入失败（Unable to allocate target memory），
# 且客户端由提权的 SeerLauncher 启动，非管理员无法附加。
# pktmon 是内核级被动抓包，不注入进程、不改网络配置，最稳。
#
# 特性：
#   * 最多抓 $Seconds 秒
#   * 出现 <OutDir>\stop.flag 时提前停止（便于从普通权限侧控制）
#   * 全过程写 <OutDir>\capture.log，便于事后排查
#
param(
    [int]$Seconds = 1800,
    [string]$OutDir = 'C:\pvp-train\cap'
)

$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$log = Join-Path $OutDir 'capture.log'
$flag = Join-Path $OutDir 'stop.flag'
$etl = Join-Path $OutDir 'seer.etl'
$pcapng = Join-Path $OutDir 'seer.pcapng'

function Log($msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg
    Write-Host $line
    Add-Content -Path $log -Value $line -Encoding utf8
}

Set-Content -Path $log -Value "=== pktmon capture start $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" -Encoding utf8
if (Test-Path $flag) { Remove-Item $flag -Force }

try {
    Log "清理旧过滤器"
    & pktmon filter remove 2>&1 | Out-Null

    Log "添加 TCP 过滤器"
    & pktmon filter add -t TCP 2>&1 | Out-Null
    (& pktmon filter list 2>&1) | ForEach-Object { Log "  filter: $_" }

    if (Test-Path $etl) { Remove-Item $etl -Force }
    Log "开始抓包 -> $etl （最多 $Seconds 秒，或出现 stop.flag 即停）"
    & pktmon start --capture --pkt-size 0 --file-name $etl 2>&1 | ForEach-Object { Log "  start: $_" }
    if ($LASTEXITCODE -ne 0) { Log "pktmon start 失败 exit=$LASTEXITCODE"; throw "start failed" }

    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 800
        if (Test-Path $flag) { Log "检测到 stop.flag，提前停止"; break }
    }
} finally {
    Log "停止抓包"
    & pktmon stop 2>&1 | ForEach-Object { Log "  stop: $_" }
    & pktmon filter remove 2>&1 | Out-Null

    if (Test-Path $etl) {
        $sz = (Get-Item $etl).Length
        Log "etl 大小 $sz 字节"
        if ($sz -gt 0) {
            Log "转换为 pcapng -> $pcapng"
            & pktmon etl2pcap $etl --out $pcapng 2>&1 | ForEach-Object { Log "  etl2pcap: $_" }
            if (Test-Path $pcapng) {
                Log ("pcapng 大小 {0} 字节" -f (Get-Item $pcapng).Length)
            } else {
                Log "pcapng 未生成"
            }
        }
    } else {
        Log "etl 不存在（可能启动失败）"
    }
    Log "=== 完成 ==="
}
