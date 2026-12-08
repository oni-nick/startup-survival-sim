# Read-only status: log tail, PID alive, FINISHED present, counts by status.
$R = Split-Path -Parent $PSScriptRoot
$log = Join-Path $R "ops\logs\runner.log"
$pidv = (Get-Content (Join-Path $R "ops\runner.pid") -Raw -ErrorAction SilentlyContinue)
$alive = $false
if ($pidv) { $pr = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $pidv.Trim()) -ErrorAction SilentlyContinue; $alive = [bool]($pr -and $pr.CommandLine -match 'runner\.ps1') }
$fin = Select-String -Path $log -Pattern '=== FINISHED' -ErrorAction SilentlyContinue | Select-Object -Last 1
$s = Get-Content (Join-Path $R "plan\state.json") -Raw -Encoding UTF8 | ConvertFrom-Json
$counts = ($s.items | Group-Object status | ForEach-Object { "$($_.Name)=$($_.Count)" }) -join ' '
"pid=$($pidv) alive=$alive finished=$([bool]$fin) $counts"
if ($fin) { $fin.Line }
Get-Content $log -Tail 15 -Encoding UTF8
