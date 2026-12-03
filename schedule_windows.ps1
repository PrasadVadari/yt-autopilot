# ============================================================
#  Creates the two automatic Windows scheduled tasks:
#   1) "YTAutopilot-Night"   Tue + Fri at -ProduceTime (default 22:00) -> makes a new video
#   2) "YTAutopilot-Evening" every day at -PublishTime (default 23:30) -> uploads approved videos + analytics
#  Both run run_scheduled.bat, which first pulls the newest code from GitHub (if Git is installed).
#  This laptop uses "Modern Standby", where programs cannot run while it sleeps, so the video is made
#  in the evening while the laptop is ON. The run keeps the laptop awake by itself until it finishes.
#
#  Run:     Set-ExecutionPolicy -Scope Process Bypass -Force; .\schedule_windows.ps1
#  Other time example:  .\schedule_windows.ps1 -ProduceTime "20:30"
#  Remove:  .\schedule_windows.ps1 -Remove
# ============================================================
param([switch]$Remove, [string]$ProduceTime = "22:00", [string]$PublishTime = "23:30")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$bat = Join-Path $PSScriptRoot "run_scheduled.bat"

foreach ($n in @("YTAutopilot-Night", "YTAutopilot-Evening")) {
    if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $n -Confirm:$false }
}
if ($Remove) { Write-Host "Scheduled tasks removed."; exit 0 }
if (-not (Test-Path $py)) { throw "Run setup_windows.ps1 first (.venv not found)." }

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 6) -MultipleInstances IgnoreNew

$night = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$bat`" nightly`"" -WorkingDirectory $PSScriptRoot
$nightTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Tuesday, Friday -At ([datetime]::ParseExact($ProduceTime, "HH:mm", $null))
Register-ScheduledTask -TaskName "YTAutopilot-Night" -Action $night -Trigger $nightTrigger -Settings $settings `
    -Description "YT Autopilot: research, script, voice, video, thumbnail, SEO (then waits for your review)" | Out-Null

$eve = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$bat`" daily`"" -WorkingDirectory $PSScriptRoot
$eveTrigger = New-ScheduledTaskTrigger -Daily -At ([datetime]::ParseExact($PublishTime, "HH:mm", $null))
Register-ScheduledTask -TaskName "YTAutopilot-Evening" -Action $eve -Trigger $eveTrigger -Settings $settings `
    -Description "YT Autopilot: upload approved videos + analytics" | Out-Null

Write-Host "Scheduled tasks created:" -ForegroundColor Green
Get-ScheduledTask -TaskName "YTAutopilot-*" | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime | Format-Table
Write-Host "Tuesday and Friday at $ProduceTime keep the laptop ON (lid open, charger in) for about 25 minutes."
Write-Host "If the laptop is off at that time, the task runs automatically the next time you turn it on."
