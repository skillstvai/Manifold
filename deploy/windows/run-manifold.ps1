<#
Runs one Manifold job with native Windows Python. No Linux subsystem needed.
  -Job nightly   the nightly merge (manifold-nightly.py)
  -Job sync      session summaries (brain-sync.py); only useful when "stores" is set in the config
Output is appended to <state_dir>\logs\scheduled-<job>.log as UTF-8.
#>
param(
  [Parameter(Mandatory = $true)][ValidateSet('nightly', 'sync')][string]$Job,
  [Parameter(Mandatory = $true)][string]$RepoDir,
  [Parameter(Mandatory = $true)][string]$ConfigPath,
  [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$script = @{ nightly = 'manifold-nightly.py'; sync = 'brain-sync.py' }[$Job]
$cfg = Get-Content -Raw -Encoding UTF8 -LiteralPath $ConfigPath | ConvertFrom-Json
$state = if ($cfg.state_dir) { [string]$cfg.state_dir } else { '~\.manifold' }
if ($state.StartsWith('~')) { $state = $env:USERPROFILE + $state.Substring(1) }
$state = [Environment]::ExpandEnvironmentVariables($state)
$logs = Join-Path $state 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$log = Join-Path $logs ('scheduled-{0}.log' -f $Job)
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Continue'
& $Python (Join-Path (Join-Path $RepoDir 'bin') $script) --config $ConfigPath 2>&1 |
  ForEach-Object { "$_" } | Out-File -FilePath $log -Append -Encoding utf8
exit $LASTEXITCODE
