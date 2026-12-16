# Start a long-running elevated python script via a scheduled task (survives the caller).
# ASCII-ONLY. Do not add non-ASCII text: PowerShell 5.1 reads BOM-less UTF-8 as ANSI and
# mangles it, which silently swallows the following line (this bug cost us two runs).
param(
    [string]$Script = '',
    [string]$ScriptArgs = '',
    [string]$TaskName = 'SeerAutopilot',
    [string]$Py = 'C:\pvp-train\venv\Scripts\python.exe'
)

if (-not (Test-Path $Script)) { throw "missing script: $Script" }
New-Item -ItemType Directory -Force -Path 'C:\pktcap' | Out-Null
$log = 'C:\pktcap\autopilot_launcher.log'
function Log($m) { Add-Content -Path $log -Value ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m) -Encoding ascii }

Set-Content -Path $log -Value ("=== autopilot launcher " + (Get-Date -Format 'HH:mm:ss') + " ===") -Encoding ascii

# step 1: stop and delete old task
(& schtasks /end /tn $TaskName 2>&1) | ForEach-Object { Log ("end: " + $_) }
(& schtasks /delete /tn $TaskName /f 2>&1) | ForEach-Object { Log ("delete: " + $_) }

# step 2: kill leftover instances of this tool
Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match '(battle|bp)_autopilot' } |
    ForEach-Object {
        Log ("kill stale python " + $_.ProcessId)
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
Start-Sleep -Seconds 2

# step 3: create task and run it
$tr = '"' + $Py + '" "' + $Script + '" ' + $ScriptArgs
Log ("tr: " + $tr)
(& schtasks /create /f /tn $TaskName /tr $tr /sc once /st 23:59 /rl highest 2>&1) |
    ForEach-Object { Log ("create: " + $_) }
(& schtasks /run /tn $TaskName 2>&1) | ForEach-Object { Log ("run: " + $_) }
Start-Sleep -Seconds 4
(& schtasks /query /tn $TaskName /fo LIST 2>&1) | ForEach-Object { Log ("query: " + $_) }
Log "=== done ==="
