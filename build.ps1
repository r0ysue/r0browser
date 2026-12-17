[CmdletBinding()]
param([switch]$SkipInstall)
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'scripts\build_local.py'
$buildArgs = @()
if ($SkipInstall) { $buildArgs += '--skip-install' }
if (Get-Command py -ErrorAction SilentlyContinue) {
    py -3.11 $script @buildArgs
} else {
    python $script @buildArgs
}
if ($LASTEXITCODE -ne 0) { throw 'Local build failed.' }
