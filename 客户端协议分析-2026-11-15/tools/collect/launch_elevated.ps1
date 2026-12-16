# 以管理员权限启动 pktmon 抓包（会弹 UAC）
#
# 用法：
#   pwsh -NoProfile -File tools\collect\launch_elevated.ps1 -OutDir <目录> -Seconds 1800
#
param(
    [Parameter(Mandatory = $true)][string]$OutDir,
    [int]$Seconds = 1800
)

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$cap = Join-Path $here 'pktmon_capture.ps1'
if (-not (Test-Path $cap)) { throw "missing $cap" }

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
# 用当前解释器（本机是 Windows PowerShell 5.1，没有 pwsh）
$exe = (Get-Process -Id $PID).Path
if (-not $exe) { $exe = 'C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe' }

$argList = @(
    '-NoProfile',
    '-ExecutionPolicy', 'Bypass',
    '-File', $cap,
    '-Seconds', "$Seconds",
    '-OutDir', $OutDir
)
$p = Start-Process -FilePath $exe -Verb RunAs -ArgumentList $argList -PassThru
Write-Output ("launched elevated pid=" + $p.Id)
Write-Output ("log will be: " + (Join-Path $OutDir 'capture.log'))
