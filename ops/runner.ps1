# Overnight runner for startup-survival-sim. Run via ops/launch.ps1 (detached).
# Picks the next runnable item from plan/state.json, hands it to codex exec, runs the done-check,
# commits + pushes on branch overnight/run-20261209. A failed item never stops the run.
param(
  [switch]$DryRun,
  [string]$StateFile = ""
)
$ErrorActionPreference = "Continue"
$R      = Split-Path -Parent $PSScriptRoot
$Codex  = "C:\Users\nicho\AppData\Local\Programs\OpenAI\Codex\bin\codex.exe"
$Py     = Join-Path $R ".venv\Scripts\python.exe"
$Branch = "overnight/run-20261209"
$Logs   = Join-Path $R "ops\logs"
$Prompts= Join-Path $R "ops\prompts"
if (-not $StateFile) { $StateFile = Join-Path $R "plan\state.json" }
New-Item -ItemType Directory -Force $Logs, $Prompts | Out-Null
$Log = if ($DryRun) { Join-Path $Logs "dryrun.log" } else { Join-Path $Logs "runner.log" }
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
$env:VIRTUAL_ENV = Join-Path $R ".venv"
$env:PATH = (Join-Path $R ".venv\Scripts") + ";" + $env:PATH
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
Set-Location $R

function L([string]$m) { Add-Content -Path $Log -Value ((Get-Date -Format "yyyy-MM-dd HH:mm:ss") + " KST | " + $m) -Encoding UTF8 }
function St { $out = & $Py (Join-Path $R "ops\state.py") --state $StateFile @args 2>&1; return ($out | Out-String).Trim() }
function Clean([string]$t) { return (($t -replace '"', "'") -replace "`r?`n", " / ") }
function G { & git.exe -C $R @args 2>&1 | Out-String }

function RunProc([string]$exe, [string[]]$a, [string]$in, [string]$out, [int]$timeoutMin) {
  try {
    $sp = @{ FilePath = $exe; ArgumentList = $a; RedirectStandardOutput = $out; RedirectStandardError = ($out + ".err");
             WindowStyle = "Hidden"; PassThru = $true; WorkingDirectory = $R }
    if ($in) { $sp.RedirectStandardInput = $in }
    $p = Start-Process @sp
  } catch { return "SPAWN_ERROR " + $_.Exception.Message }
  $null = $p.Handle
  $ok = $p.WaitForExit($timeoutMin * 60 * 1000)
  if (-not $ok) { & taskkill /PID $p.Id /T /F 2>&1 | Out-Null; return "TIMEOUT after $timeoutMin min" }
  return "exit=" + $p.ExitCode
}

function Commit([string]$msg) {
  if ($DryRun) { L "  (dry-run) would commit: $msg"; return }
  $cur = (G rev-parse --abbrev-ref HEAD).Trim()
  if ($cur -ne $Branch) { L "  WARN on branch '$cur', switching back to $Branch"; G checkout $Branch | Out-Null }
  G add -A | Out-Null
  $c = G commit -q -m $msg
  if ($LASTEXITCODE -ne 0 -and $c -notmatch "nothing to commit") { L ("  commit exit $LASTEXITCODE " + ($c -replace "`r?`n", " / ")) }
  $pu = G push -q origin $Branch
  if ($LASTEXITCODE -ne 0) { L ("  push failed (will retry next commit): " + ($pu -replace "`r?`n", " / ")) }
}

# ---- start
Set-Content -Path (Join-Path $R "ops\runner.pid") -Value $PID -Encoding ASCII
L ("runner start pid=$PID dryrun=$DryRun state=$StateFile")
if (-not $DryRun) {
  $cur = (G rev-parse --abbrev-ref HEAD).Trim()
  if ($cur -ne $Branch) {
    G fetch -q origin | Out-Null
    $hasLocal = (G branch --list $Branch).Trim()
    if ($hasLocal) { G checkout $Branch | Out-Null }
    elseif ((G ls-remote --heads origin $Branch).Trim()) { G checkout -b $Branch --track "origin/$Branch" | Out-Null }
    else { G checkout -b $Branch | Out-Null }
    L ("branch now " + (G rev-parse --abbrev-ref HEAD).Trim())
  }
}
$n = St reset-doing
if ($n -ne "0") { L "resume: $n item(s) were 'doing' -> todo (will retry)" }

$cpTitles = @{}
while ($true) {
  $nx = St next
  if ($nx -eq "NONE" -or -not $nx) { break }
  $parts = $nx -split "`t", 3
  if ($parts.Count -lt 3) { L "ERROR state.py next returned '$nx'"; break }
  $id, $action, $why = $parts
  if ($action -eq "skip") {
    St set $id skipped --error (Clean $why) | Out-Null
    L "$id SKIPPED: $why"
    Commit (Clean "$id skipped: $why")
    continue
  }
  if ($why -ne "ok") { L "$id note: $why" }
  $model   = St get $id model
  $timeout = [int](St get $id timeout_min)
  $search  = (St get $id web_search) -eq "true"
  $title   = St get $id title
  $cp      = St get $id checkpoint
  $attempts = [int](St get $id attempts)
  $passed = $false; $err = ""
  while ($attempts -lt 2) {
    $attempts++
    St set $id doing --attempts $attempts | Out-Null
    L "$id START attempt $attempts/2 model=$model timeout=${timeout}m search=$search :: $title"
    $pf = Join-Path $Prompts "$id-$attempts.md"
    St prompt $id $pf | Out-Null
    $lf = Join-Path $Logs "$id-$attempts.log"
    if ($DryRun) {
      $res = RunProc $Py @((Join-Path $R "ops\state.py"), "--state", $StateFile, "dryexec", $id) $null $lf 1
    } else {
      $a = @("exec", "-s", "danger-full-access", "-C", $R, "-m", $model)
      if ($search) { $a += @("-c", "web_search=live") }
      $a += @("-o", (Join-Path $Logs "$id-$attempts.last.md"), "-")
      $res = RunProc $Codex $a $pf $lf $timeout
    }
    L "$id codex $res"
    $chk = St check $id
    if ($LASTEXITCODE -eq 0) { $passed = $true; break }
    $err = Clean "attempt $attempts ($res): $chk"
    St set $id todo --attempts $attempts --error $err | Out-Null
    L ("$id CHECK FAIL: " + (Clean $chk))
  }
  if ($passed) {
    St set $id done --attempts $attempts | Out-Null
    L "$id DONE (attempt $attempts)"
    Commit "$id done: $title"
  } else {
    if (-not $err) { $err = "attempts exhausted before this run" }
    St set $id failed --attempts $attempts --error $err | Out-Null
    L "$id FAILED after $attempts attempts: $err"
    Commit "$id failed (partial outputs kept): $title"
  }
  if ($cp -and $cp -ne "null") { L "$cp reached at $id ($(if ($passed) {'artifacts ok'} else {'artifacts INCOMPLETE'})) - not stopping (Nick: review all in the morning)" }
}

$sum = St summary
$mm = [regex]::Match($sum, 'done=(\d+) failed=(\d+) skipped=(\d+) todo=(\d+) doing=(\d+)')
if (-not $mm.Success) { $sum = "done=? failed=? skipped=? (summary error: " + (Clean $sum) + ")"; $verdict = "partial" }
elseif (([int]$mm.Groups[2].Value + [int]$mm.Groups[3].Value + [int]$mm.Groups[4].Value + [int]$mm.Groups[5].Value) -eq 0) { $verdict = "ok" }
else { $verdict = "partial" }
$short = ($sum -replace ' todo=\d+ doing=\d+', '')
Commit "overnight run finished: $short"
L "=== FINISHED: $verdict $short ==="
