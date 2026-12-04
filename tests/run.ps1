# SPDX-License-Identifier: GPL-3.0-or-later
<#
Runs Studio Fields tests in a separate Blender 5.1 that cannot touch your own setup:
--factory-startup plus a throwaway BLENDER_USER_RESOURCES folder holding a copy of the add-on.

  .\tests\run.ps1                         # every tests\test_*.py, in the background
  .\tests\run.ps1 -Tests tests\test_x.py  # some files
  .\tests\run.ps1 -Only solo              # tests whose "file::name" contains "solo"
  .\tests\run.ps1 -Window                 # with a window (opens behind other windows), also runs wtest_*
  .\tests\run.ps1 -Addon C:\path\copy     # test another copy of the add-on

Exit code 0 = all passed. The temp folder is kept when something fails, for its logs.
#>
param(
    [string]$Addon = (Split-Path $PSScriptRoot -Parent),
    [string[]]$Tests = @(),
    [string]$Only = '',
    [switch]$Window,
    [int]$Timeout = 600,
    [string]$Blender = 'C:\Program Files\Blender Foundation\Blender 5.1\blender.exe'
)
$ErrorActionPreference = 'Stop'
$Addon = (Resolve-Path $Addon).Path
if (-not $Tests -or $Tests.Count -eq 0) {
    $Tests = @(Get-ChildItem (Join-Path $Addon 'tests') -Filter 'test_*.py' | Sort-Object Name | ForEach-Object { $_.FullName })
} else {
    $Tests = @($Tests | ForEach-Object { (Resolve-Path $_).Path })
}
$tmp = Join-Path $env:TEMP ('sftest_' + [guid]::NewGuid().ToString('N').Substring(0, 10))
$ext = Join-Path $tmp 'extensions\user_default\studio_fields'
New-Item -ItemType Directory -Force $ext | Out-Null
robocopy $Addon $ext /E /XD tests _backup* __pycache__ .git /XF *.zip *.pyc *.bak /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE)" }
$out = Join-Path $tmp 'results.log'
$boot = Join-Path $Addon 'tests\harness\boot.py'
function Q([string]$s) { '"' + $s + '"' }
$argv = @()
if (-not $Window) { $argv += '--background' }
$argv += @('--factory-startup', '--python-exit-code', '1')
if ($Window) { $argv += @('--no-window-focus', '--window-geometry', '0', '0', '1280', '800') }
$argv += @('--python', (Q $boot), '--', '--out', (Q $out))
if ($Window) { $argv += '--window' }
if ($Only) { $argv += @('--only', (Q $Only)) }
$argv += '--tests'
$argv += @($Tests | ForEach-Object { Q $_ })
$oldRes = $env:BLENDER_USER_RESOURCES
$env:BLENDER_USER_RESOURCES = $tmp
try {
    $p = Start-Process -FilePath $Blender -ArgumentList $argv -PassThru -NoNewWindow `
        -RedirectStandardOutput (Join-Path $tmp 'stdout.txt') -RedirectStandardError (Join-Path $tmp 'stderr.txt')
    $done = $p.WaitForExit($Timeout * 1000)
    if (-not $done) { try { $p.Kill() } catch {} }
} finally {
    $env:BLENDER_USER_RESOURCES = $oldRes
}
$code = 1
if (Test-Path $out) {
    $lines = Get-Content $out
    $lines
    if ($lines -match '^SFTEST EXIT 0$') { $code = 0 }
} else {
    'No results written.'
}
if (-not $done) { "TIMEOUT after $Timeout s: Blender was stopped." ; $code = 1 }
if ($code -ne 0) {
    $so = Join-Path $tmp 'stdout.txt'; $se = Join-Path $tmp 'stderr.txt'
    if (Test-Path $so) { '--- Blender output (last 60 lines) ---'; Get-Content $so -Tail 60 }
    if (Test-Path $se) { $err = Get-Content $se -Tail 40; if ($err) { '--- stderr ---'; $err } }
    "Logs kept in $tmp"
} else {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
exit $code
