[CmdletBinding()]
param([switch]$SkipFrontend)
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'scripts\build_local.py'
$setupArgs = @('--manager-only')
if ($SkipFrontend) { $setupArgs += '--skip-frontend' }
if (Get-Command py -ErrorAction SilentlyContinue) {
    py -3.11 $script @setupArgs
} else {
    python $script @setupArgs
}
if ($LASTEXITCODE -ne 0) { throw 'Manager setup failed.' }
