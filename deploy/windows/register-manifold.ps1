<#
Registers a Windows Task Scheduler task that runs a Manifold job with native Windows Python.
  nightly: every day at -At (default 03:30), and at the next start if the PC was off
  sync:    every 30 minutes, starting at logon
Run it once from a normal (not elevated) PowerShell window. Run it again to replace the task.
The task is named 'Manifold Nightly' or 'Manifold Sync' unless -TaskName gives another name.
#>
param(
  [Parameter(Mandatory = $true)][ValidateSet('nightly', 'sync')][string]$Job,
  [Parameter(Mandatory = $true)][string]$RepoDir,
  [Parameter(Mandatory = $true)][string]$ConfigPath,
  [string]$Python = 'python',
  [string]$At = '03:30',
  [string]$TaskName = ''
)
$ErrorActionPreference = 'Stop'
function Get-FullPath([string]$Path) {
  # The task starts in System32, so a relative path is made full from this window's folder. A trailing backslash
  # would turn the closing quote of the task's argument into \" and break it, so it is trimmed.
  $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path).TrimEnd('\', '/')
  if ($full -match '^[A-Za-z]:$') { $full += '\.' }
  $full
}
$RepoDir    = Get-FullPath $RepoDir
$ConfigPath = Get-FullPath $ConfigPath
$name   = if ($TaskName) { $TaskName } else { @{ nightly = 'Manifold Nightly'; sync = 'Manifold Sync' }[$Job] }
$runner = Join-Path $PSScriptRoot 'run-manifold.ps1'
$arg    = '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}" -Job {1} -RepoDir "{2}" -ConfigPath "{3}" -Python "{4}"' -f $runner, $Job, $RepoDir, $ConfigPath, $Python
$user   = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg
if ($Job -eq 'nightly') {
  $triggers = @(New-ScheduledTaskTrigger -Daily -At $At)
} else {
  $logon = New-ScheduledTaskTrigger -AtLogOn -User $user
  $logon.Repetition = (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 30)).Repetition
  $now = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Minutes 30)
  $triggers = @($logon, $now)
}
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1) -Hidden
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Principal $principal `
  -Description ('Manifold {0} job. Hidden. Output goes to the state folder''s logs.' -f $Job) | Out-Null
$t = Get-ScheduledTask -TaskName $name
'Registered: {0} | State: {1} | Hidden: {2}' -f $t.TaskName, $t.State, $t.Settings.Hidden
'Run as: ' + $t.Principal.UserId + ' (' + $t.Principal.LogonType + ')'
'Action: ' + $t.Actions[0].Execute + ' ' + $t.Actions[0].Arguments
