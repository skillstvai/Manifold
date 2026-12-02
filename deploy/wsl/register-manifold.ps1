<#
Registers a Windows Task Scheduler task that runs a Manifold job inside WSL, with no window.
It writes a small .vbs launcher to %LOCALAPPDATA%\Manifold and points the task at it.
  -RepoDir, -ConfigPath and -StateDir are paths inside the distribution, for example /home/you/manifold.
  nightly: every day at -At (default 03:30). sync: every 30 minutes, starting at logon.
The task is named 'Manifold Nightly' or 'Manifold Sync' unless -TaskName gives another name. Registering under a
name that is already in use replaces that task, so pick another name if a task of yours already has one of these.
#>
param(
  [Parameter(Mandatory = $true)][ValidateSet('nightly', 'sync')][string]$Job,
  [Parameter(Mandatory = $true)][string]$RepoDir,
  [Parameter(Mandatory = $true)][string]$ConfigPath,
  [Parameter(Mandatory = $true)][string]$StateDir,
  [string]$Distro = 'Ubuntu',
  [string]$At = '03:30',
  [string]$TaskName = ''
)
$ErrorActionPreference = 'Stop'
# The task starts outside any folder of yours, so each path must be full, as the distribution sees it.
foreach ($p in @(@('-RepoDir', $RepoDir), @('-ConfigPath', $ConfigPath), @('-StateDir', $StateDir))) {
  if (-not $p[1].StartsWith('/')) {
    throw ('{0} must be a full path as the distribution sees it, starting with /, for example /mnt/c/Users/you/src/Manifold or /home/you/.manifold (got: {1})' -f $p[0], $p[1])
  }
}
$RepoDir  = if ($RepoDir.TrimEnd('/'))  { $RepoDir.TrimEnd('/') }  else { '/' }
$StateDir = if ($StateDir.TrimEnd('/')) { $StateDir.TrimEnd('/') } else { '/' }
$name   = if ($TaskName) { $TaskName } else { @{ nightly = 'Manifold Nightly'; sync = 'Manifold Sync' }[$Job] }
$script = @{ nightly = 'manifold-nightly.py'; sync = 'brain-sync.py' }[$Job]
$dir    = Join-Path $env:LOCALAPPDATA 'Manifold'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$vbs    = Join-Path $dir ((($name -replace '[^A-Za-z0-9]+', '-').ToLower()) + '.vbs')
$inner  = "mkdir -p '$StateDir/logs' && python3 '$RepoDir/bin/$script' --config '$ConfigPath' >> '$StateDir/logs/scheduled-$Job.log' 2>&1"
$lines  = @(
  "' Runs the Manifold $Job job inside WSL with no window. Window style 0 = hidden; True = wait, so the task ignores overlapping runs.",
  'Set sh = CreateObject("WScript.Shell")',
  ('sh.Run "wsl.exe -d {0} -- bash -lc ""{1}""", 0, True' -f $Distro, $inner)
)
Set-Content -LiteralPath $vbs -Value $lines -Encoding ASCII
$user   = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('//B //Nologo "{0}"' -f $vbs)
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
  -Description ('Manifold {0} job, run inside WSL. Hidden.' -f $Job) | Out-Null
$t = Get-ScheduledTask -TaskName $name
'Registered: {0} | State: {1} | Hidden: {2}' -f $t.TaskName, $t.State, $t.Settings.Hidden
'Launcher: ' + $vbs
'Action: ' + $t.Actions[0].Execute + ' ' + $t.Actions[0].Arguments
