# Wrapper for Task Scheduler. Runs the price tracker, and on a clean exit
# (0) stages, commits, and pushes the updated prices.db + latest.json so
# the GitHub repo stays in sync. On a non-zero exit it does nothing —
# poe2_price_tracker.py already sent a Telegram ping with the failure
# reason.
#
# This script is meant to be invoked by the scheduled task that
# setup_schedule.ps1 registers. Run it manually any time to do a one-off
# refresh.

$ErrorActionPreference = 'Continue'
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir

# run.log is the tracker's verbose log (gitignored). The tracker overwrites it
# when it starts; wrapper lines and git output after that are appended.
$runLog = Join-Path $scriptDir 'run.log'

function Log($msg) {
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"
    Write-Host $line
    try { Add-Content -Path $runLog -Value $line -Encoding utf8 } catch {}
}

function Git-Logged {
    $out = & git @args 2>&1 | Out-String
    if ($out.Trim()) { Log ("git " + ($args -join ' ') + ": " + $out.Trim()) }
}

Log "Starting tracker in $scriptDir"
& python poe2_price_tracker.py
$exitCode = $LASTEXITCODE
Log "Tracker exited $exitCode"

if ($exitCode -ne 0) {
    Log "Non-zero exit; skipping commit/push (tracker already pinged Telegram)."
    exit $exitCode
}

# Stage only the data files. Avoid `git add .` so any accidental local
# edits don't sneak into a 'prices:' commit.
Git-Logged add prices.db latest.json report.txt
$changes = git status --porcelain prices.db latest.json report.txt
if (-not $changes) {
    Log "No data changes to commit."
    exit 0
}

$ts = Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'
Git-Logged commit -m "prices: $ts"
if ($LASTEXITCODE -ne 0) {
    Log "git commit failed."
    exit 1
}

# Rebase the data commit onto anything pushed from elsewhere (code changes),
# so the push below doesn't fail just because this machine is behind.
Git-Logged pull --rebase --autostash
if ($LASTEXITCODE -ne 0) {
    Git-Logged rebase --abort
    Log "git pull --rebase failed; pushing anyway (may be rejected)."
}

Git-Logged push
if ($LASTEXITCODE -ne 0) {
    Log "git push failed (local commit was made; will be picked up on next push)."
    exit 1
}

Log "Pushed: prices: $ts"
exit 0
