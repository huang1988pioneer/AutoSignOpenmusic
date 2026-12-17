param([Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$stage = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
try {
    $app = Join-Path $stage.FullName 'OpenMusicFlow'
    dotnet publish OpenMusicFlow/OpenMusicFlow.csproj -c Release -r win-x64 --self-contained true `
        "-p:Version=$Version" -p:DebugType=None -p:DebugSymbols=false -o $app --nologo
    if ($LASTEXITCODE -ne 0) { throw 'Windows publish failed' }
    $dist = New-Item -Force -ItemType Directory -Path 'dist'
    $zip = Join-Path $dist.FullName 'OpenMusicFlow-win-x64.zip'
    [IO.Compression.ZipFile]::CreateFromDirectory($app, $zip, [IO.Compression.CompressionLevel]::Optimal, $true)
    $unpacked = Join-Path $stage.FullName 'unpacked'
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $unpacked)
    $root = Join-Path $unpacked 'OpenMusicFlow'
    foreach ($file in 'OpenMusicFlow.exe', 'coreclr.dll', '.playwright/node/win32_x64/node.exe', '.playwright/package/cli.js') {
        if (!(Test-Path -LiteralPath (Join-Path $root $file) -PathType Leaf)) { throw "Missing $file" }
    }
    $exe = Join-Path $root 'OpenMusicFlow.exe'
    $bytes = [IO.File]::ReadAllBytes($exe)
    $pe = [BitConverter]::ToInt32($bytes, 0x3c)
    if ([BitConverter]::ToUInt16($bytes, $pe + 24 + 68) -ne 2) { throw 'Expected Windows GUI subsystem' }
    $process = Start-Process -FilePath $exe -WorkingDirectory $root -PassThru
    try {
        # An idle message pump can precede the Avalonia main window. Refresh both
        # properties until Win32 has given the app a visible, titled window.
        $timer = [Diagnostics.Stopwatch]::StartNew()
        do {
            $process.Refresh()
            if ($process.HasExited) { throw "GUI exited during startup (code $($process.ExitCode))" }
            if ($process.MainWindowHandle -ne [IntPtr]::Zero -and $process.MainWindowTitle -like 'OpenMusic Flow*') { break }
            Start-Sleep -Milliseconds 250
        } while ($timer.Elapsed.TotalSeconds -lt 45)
        if ($process.MainWindowHandle -eq [IntPtr]::Zero -or $process.MainWindowTitle -notlike 'OpenMusic Flow*') {
            throw "Main window missing after 45s (handle $($process.MainWindowHandle), title '$($process.MainWindowTitle)')"
        }
        Write-Host "OpenMusic Flow main window ready in $($timer.ElapsedMilliseconds)ms"
        if (!$process.CloseMainWindow() -or !$process.WaitForExit(15000) -or $process.ExitCode -ne 0) {
            throw 'GUI failed to close cleanly'
        }
    } finally {
        if (!$process.HasExited) { $process.Kill($true); $process.WaitForExit() }
        $process.Dispose()
    }
} finally {
    Remove-Item -LiteralPath $stage.FullName -Recurse -Force
}
