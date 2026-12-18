$ErrorActionPreference = 'Stop'
$requestFile = Join-Path $PSScriptRoot 'request.json'
$readyFile = Join-Path $PSScriptRoot 'ready'
$cancelFile = Join-Path $PSScriptRoot 'cancel'
$resultFile = Join-Path $PSScriptRoot 'result.json'
$parentExited = $false
$packageStream = $null
$result = @{ ok = $false; message = ''; exit_code = $null }
try {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Run the manager normally, not as administrator. No update was started.'
    }
    # Decode as UTF-8 explicitly. Get-Content without -Encoding uses the system
    # ANSI code page, which corrupts a non-ASCII installation path.
    $update = [IO.File]::ReadAllText($requestFile, [Text.Encoding]::UTF8) | ConvertFrom-Json
    if ($update.sha256 -notmatch '^[a-f0-9]{64}$' -or $update.version -notmatch '^\d+\.\d+\.\d+(\.\d+)?$' -or
        $update.port -lt 1 -or $update.port -gt 65535) { throw 'Invalid update request.' }
    $installer = [IO.Path]::GetFullPath($update.installer)
    $expectedInstaller = Join-Path (Split-Path -Parent $PSScriptRoot) ($update.sha256 + '.exe')
    if ($installer -ne $expectedInstaller) { throw 'Installer is outside the verified update cache.' }
    $executable = [IO.Path]::GetFullPath($update.executable)
    if ([IO.Path]::GetFileName($executable) -ne 'R0Browser.exe') { throw 'Invalid manager executable.' }
    $installDir = Split-Path -Parent $executable
    foreach ($protected in @($env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramW6432, $env:ProgramData)) {
        if ($protected) {
            $protectedRoot = [IO.Path]::GetFullPath($protected).TrimEnd('\')
            if ($installDir -eq $protectedRoot -or $installDir.StartsWith($protectedRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
                throw 'This is a system-wide installation. Install the current-user package manually first; no elevation will be requested.'
            }
        }
    }
    # Fail before asking the manager to exit if the current user cannot write here.
    $probe = Join-Path $installDir ('.r0-update-write-check-' + [Guid]::NewGuid().ToString('N'))
    $probeStream = [IO.File]::Open($probe, 'CreateNew', 'Write', 'None')
    $probeStream.Dispose()
    [IO.File]::Delete($probe)
    # Keep a read-only sharing handle until Setup exits: no cache replacement after verification.
    $packageStream = [IO.File]::Open($installer, 'Open', 'Read', 'Read')
    $digest = [Security.Cryptography.SHA256]::Create()
    try { $hash = ([BitConverter]::ToString($digest.ComputeHash($packageStream))).Replace('-', '').ToLowerInvariant() }
    finally { $digest.Dispose() }
    if ($packageStream.Length -ne $update.size -or $hash -ne $update.sha256) { throw 'Installer integrity check failed.' }
    $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($installer)
    $fileVersion = '{0}.{1}.{2}.{3}' -f $info.FileMajorPart,$info.FileMinorPart,$info.FileBuildPart,$info.FilePrivatePart
    $expectedVersion = if ($update.version.Split('.').Length -eq 3) { $update.version + '.0' } else { $update.version }
    if ($fileVersion -ne $expectedVersion) { throw 'Installer version check failed.' }
    if ($info.FileDescription.Trim() -ne 'R0Browser Current-User Setup') {
        throw 'Only current-user installer packages are supported. Legacy administrator installers are refused; no elevation will be requested.'
    }
    $managerProcess = Get-Process -Id $update.parent_pid
    $null = $managerProcess.Handle # Acquire the original process handle before signalling readiness.
    [IO.File]::WriteAllText($readyFile, 'ready')
    if (-not $managerProcess.WaitForExit(90000)) { throw 'Manager did not exit; no installation performed.' }
    $parentExited = $true
    if (Test-Path -LiteralPath $cancelFile) { throw 'Update handoff was cancelled.' }
    # CreateProcess, not ShellExecute: an accidentally published admin-only EXE
    # fails with ERROR_ELEVATION_REQUIRED instead of showing a credentials prompt.
    # The normal interactive installer wizard is still visible.
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $installer
    $start.UseShellExecute = $false
    $start.Arguments = '/NORESTART /R0CLIENTUPDATE=1 /DIR="' + $installDir + '"'
    $setup = [Diagnostics.Process]::Start($start)
    $setup.WaitForExit()
    $result.exit_code = $setup.ExitCode
    $result.ok = $setup.ExitCode -eq 0
    if (-not $result.ok) { $result.message = 'Installation was cancelled or failed; reopening the manager.' }
} catch {
    $result.message = $_.Exception.Message
    $cause = $_.Exception
    while ($null -ne $cause) {
        if ($cause -is [ComponentModel.Win32Exception]) { $result.native_error_code = $cause.NativeErrorCode; break }
        $cause = $cause.InnerException
    }
} finally {
    if ($null -ne $packageStream) { $packageStream.Dispose() }
    [IO.File]::WriteAllText($resultFile, [string]($result | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
    # Never use shell elevation for restart either.
    if ($parentExited -and (Test-Path -LiteralPath $executable)) {
        $restart = [Diagnostics.ProcessStartInfo]::new()
        $restart.FileName = $executable
        $restart.Arguments = '--desktop --port ' + [string]$update.port
        $restart.WorkingDirectory = $installDir
        $restart.UseShellExecute = $false
        $restart.CreateNoWindow = $true
        $restart.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
        try { $null = [Diagnostics.Process]::Start($restart) }
        catch {
            $result.restart_error = $_.Exception.Message
            [IO.File]::WriteAllText($resultFile, [string]($result | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
        } # No elevation fallback.
    }
}
