# Registers (or re-registers) the price tracker as a Windows Scheduled Task.
# Run ONCE in an elevated PowerShell prompt sitting in this repo. Re-run any
# time to change the schedule.
#
# The task is registered to "run whether you are logged on or not" (background,
# no console window) via an S4U logon, so it fires with the lid closed during
# Modern Standby without waiting for you to log in -- and needs NO stored
# password (it works even with Windows Hello-only sign-in enforced). Because an
# S4U task can't read Credential Manager, git push uses an SSH deploy key; see
# the README "Running on a schedule" section for the one-time SSH setup.
#
# Defaults: every couple of hours, runs only when plugged in. Adjust the
# variables below to taste.

$ErrorActionPreference = 'Stop'

# ---- knobs ----------------------------------------------------------------
$taskName        = 'PoE2 Price Tracker'
$intervalHours   = 4               # how often to run (~205 searches/run skipping exalts; two runs per 6h fit under 90% of the 600/6h cap)
$firstRunAt      = '00:00'        # daily anchor; with 4h this runs at 00:00, 04:00, 08:00, 12:00, 16:00, 20:00
$timeoutHours    = 2             # hard kill if a run takes longer (~111 items ≈ 40-45 min)
# ---------------------------------------------------------------------------

$scriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$wrapperPath = Join-Path $scriptDir 'run_tracker.ps1'

if (-not (Test-Path $wrapperPath)) {
    throw "run_tracker.ps1 not found at $wrapperPath"
}

# Trigger: daily at $firstRunAt, then repeating every $intervalHours through the day.
$trigger = New-ScheduledTaskTrigger -Daily -At $firstRunAt
# NOTE: New-TimeSpan -Hours is typed [int], so a fractional value (1.5) is
# rounded to a whole hour (2) before the TimeSpan is built. Use
# [TimeSpan]::FromHours (takes a [double]) to honor fractional-hour intervals.
$trigger.Repetition = (New-ScheduledTaskTrigger -Once -At $firstRunAt `
    -RepetitionInterval ([TimeSpan]::FromHours($intervalHours)) `
    -RepetitionDuration (New-TimeSpan -Hours 24)).Repetition

$action = New-ScheduledTaskAction `
    -Execute 'powershell.exe' `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$wrapperPath`"" `
    -WorkingDirectory $scriptDir

# On a Modern Standby (S0) laptop the OS keeps running with the lid closed, so a
# background task fires on its own during standby -- WakeToRun is a harmless no-op
# there (it only matters on older S3-sleep machines), and StartWhenAvailable
# catches a run missed while the machine was fully off/hibernated. Defaults keep
# the task from running on battery so a closed laptop doesn't drain itself; flip
# -AllowStartIfOnBatteries / -DontStopIfGoingOnBatteries to run on battery too
# (unreliable during Modern Standby off AC).
$settings = New-ScheduledTaskSettingsSet `
    -WakeToRun `
    -StartWhenAvailable `
    -RestartCount 2 `
    -RestartInterval (New-TimeSpan -Minutes 15) `
    -ExecutionTimeLimit ([TimeSpan]::FromHours($timeoutHours)) `
    -MultipleInstances IgnoreNew

# S4U ("Service For User") runs the task whether or not you're logged on WITHOUT
# storing a password, so it's unaffected by the Windows Hello-only sign-in
# setting. The trade-off -- no Credential Manager access -- is handled by pushing
# over SSH with a passphrase-less deploy key (one-time setup in the README).
$principal = New-ScheduledTaskPrincipal `
    -UserId $env:USERNAME `
    -LogonType S4U `
    -RunLevel Limited

Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask `
    -TaskName $taskName `
    -Trigger $trigger `
    -Action $action `
    -Settings $settings `
    -Principal $principal `
    -Description 'PoE2 white-base price tracker. Runs every few hours and pushes prices.db + latest.json to GitHub on success.' | Out-Null

# Arm the WakeToRun RTC wake timer. On this Modern Standby machine the wake timer only commits when
# a task's trigger is applied via Set-ScheduledTask (modifying an existing task) -- NOT when set via
# Register-ScheduledTask above. Without this re-apply, WakeToRun is silently ignored and the task
# never wakes the laptop from standby (it only catches up on the next manual wake). Confirmed via
# Kernel-Power 506/507 events: Register-only never produced a standby exit at the trigger, Set did.
Set-ScheduledTask -TaskName $taskName -Trigger $trigger | Out-Null

Write-Host "Registered '$taskName'. Upcoming runs:"
(Get-ScheduledTask -TaskName $taskName | Get-ScheduledTaskInfo).NextRunTime
Write-Host ""
Write-Host "To run it once manually right now:"
Write-Host "  Start-ScheduledTask -TaskName '$taskName'"
Write-Host ""
Write-Host "To remove the schedule later:"
Write-Host "  Unregister-ScheduledTask -TaskName '$taskName' -Confirm:`$false"
