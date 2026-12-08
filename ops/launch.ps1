# Idempotent launcher: starts ops/runner.ps1 detached unless a live runner already exists.
$R = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $R "ops\runner.pid"
$runner = Join-Path $R "ops\runner.ps1"
$log = Join-Path $R "ops\logs\runner.log"
New-Item -ItemType Directory -Force (Join-Path $R "ops\logs") | Out-Null
function L([string]$m) { Add-Content -Path $log -Value ((Get-Date -Format "yyyy-MM-dd HH:mm:ss") + " KST | launch | " + $m) -Encoding UTF8 }
if (Test-Path $pidFile) {
  $old = (Get-Content $pidFile -Raw).Trim()
  if ($old) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$old" -ErrorAction SilentlyContinue
    if ($proc -and $proc.CommandLine -match 'runner\.ps1') { L "runner already alive pid=$old; nothing to do"; Write-Output "ALIVE $old"; exit 0 }
  }
}
$p = Start-Process powershell -WindowStyle Hidden -PassThru -WorkingDirectory $R `
  -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$runner`"" `
  -RedirectStandardOutput (Join-Path $R "ops\logs\runner_stdout.log") -RedirectStandardError (Join-Path $R "ops\logs\runner_stderr.log")
L "launched runner pid=$($p.Id)"
Write-Output "LAUNCHED $($p.Id)"
