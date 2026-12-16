# 停止抓包：提权创建 C:\pktcap\stop.flag，采集脚本检测到后会自己 stop + 转 pcapng
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\collect\stop_capture.ps1
#   powershell ... -File stop_capture.ps1 -WorkDir C:\pktcap
param(
    [string]$WorkDir = 'C:\pktcap'
)
$ErrorActionPreference = 'Continue'
$exe = 'C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe'
$flag = Join-Path $WorkDir 'stop.flag'
$inner = '/c echo stop > "' + $flag + '"'
$p = Start-Process -FilePath $exe -Verb RunAs -ArgumentList (
    '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command',
    ('New-Item -ItemType File -Force -Path "' + $flag + '" | Out-Null; '
     + 'Get-Date | Add-Content -Path "' + $flag + '" -Encoding ascii')
) -PassThru -Wait
Write-Output ("stop-flag exit=" + $p.ExitCode)
if (Test-Path $flag) { Write-Output "stop.flag created" } else { Write-Output "stop.flag NOT created" }
