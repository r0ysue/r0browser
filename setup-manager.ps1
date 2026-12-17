[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'scripts\build_local.py'
if (Get-Command py -ErrorAction SilentlyContinue) {
    py -3.11 $script --manager-only
} else {
    python $script --manager-only
}
if ($LASTEXITCODE -ne 0) { throw 'Manager setup failed.' }
