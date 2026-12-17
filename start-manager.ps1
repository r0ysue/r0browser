[CmdletBinding()]
param(
    [ValidateRange(1,65535)][int]$Port = 19740,
    [switch]$NoOpen
)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv311\Scripts\python.exe'
$index = Join-Path $PSScriptRoot 'manager\dist\index.html'
if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath $index)) {
    throw 'Run .\setup-manager.ps1 before starting the manager.'
}
$managerArgs = @('--port', $Port)
if (!$NoOpen) { $managerArgs += '--desktop' }
$oldData = $env:CLEARCOTE_MANAGER_DATA
$oldKernels = $env:R0_BROWSER_KERNELS_DIR
try {
    if (!$oldData) { $env:CLEARCOTE_MANAGER_DATA = Join-Path $PSScriptRoot '.runtime\manager' }
    if (!$oldKernels) { $env:R0_BROWSER_KERNELS_DIR = Join-Path $PSScriptRoot '.runtime\kernels' }
    Write-Host "Manager http://127.0.0.1:$Port/ (Ctrl+C to stop)"
    & $python -X utf8 (Join-Path $PSScriptRoot 'manager\server.py') @managerArgs
    if ($LASTEXITCODE -ne 0) { throw "Manager exited with code $LASTEXITCODE." }
} finally {
    $env:CLEARCOTE_MANAGER_DATA = $oldData
    $env:R0_BROWSER_KERNELS_DIR = $oldKernels
}
