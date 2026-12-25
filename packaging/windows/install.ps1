param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "Programs\AudioForge Player"),
    [switch]$FilesOnly,
    [switch]$CheckOnly,
    [switch]$Autostart,
    [switch]$NoDesktopShortcut,
    [switch]$FirewallRule
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $env:LOCALAPPDATA "AudioForge Player\logs"
try { [IO.Directory]::CreateDirectory($logDir) | Out-Null } catch { $logDir = $env:TEMP }
$transcript = $false
try { Start-Transcript -Path (Join-Path $logDir "install.log") -Force | Out-Null; $transcript = $true } catch {}

function Step($number, $text) { Write-Host ""; Write-Host "[$number/6] $text" }

function Test-WebView2 {
    $keys = @(
        "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        "HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    )
    foreach ($key in $keys) {
        $value = (Get-ItemProperty -Path $key -Name pv -ErrorAction SilentlyContinue).pv
        if ($value -and $value -ne "0.0.0.0") { return $true }
    }
    return $false
}

$exitCode = 0
try {
    Step 1 "Checking the downloaded files"
    foreach ($required in "app\VERSION", "app\player-app", "runtime\python\python.exe", "runtime\python\pythonw.exe", "runtime\bin\mpv.exe", "runtime\bin\ffmpeg.exe", "runtime\bin\ffprobe.exe", "app\player\server.py", "app-icon.ico", "uninstall.ps1") {
        if (-not (Test-Path -LiteralPath (Join-Path $here $required))) {
            throw "The file '$required' is missing next to install.ps1. Extract the whole zip again (an antivirus may have removed it)."
        }
    }
    $version = (Get-Content -LiteralPath (Join-Path $here "app\VERSION") -Raw).Trim()
    Write-Host "AudioForge Player $version, installing into $InstallDir"
    if (-not (Test-WebView2)) {
        Write-Host "Note: the Microsoft Edge WebView2 runtime is not installed. The player will open in your browser instead of its own window."
        Write-Host "      To get the window:  winget install --id Microsoft.EdgeWebView2Runtime --exact"
    }

    $InstallDir = [IO.Path]::GetFullPath($InstallDir).TrimEnd("\")
    if ($CheckOnly) {
        & (Join-Path $here "runtime\python\python.exe") (Join-Path $here "app\player-app") --selfcheck
        if ($LASTEXITCODE -ne 0) { throw "Package self-check failed ($LASTEXITCODE)" }
        if ($transcript) { Stop-Transcript | Out-Null }
        exit 0
    }
    Step 2 "Checking the installation directory"
    if ($InstallDir -eq $here -or $here.StartsWith($InstallDir + "\", [StringComparison]::OrdinalIgnoreCase) -or
        $InstallDir.StartsWith($here + "\", [StringComparison]::OrdinalIgnoreCase)) { throw "Choose a separate installation folder." }
    if (Test-Path -LiteralPath $InstallDir) {
        if (((Get-Item -LiteralPath $InstallDir).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            -not (Test-Path -LiteralPath "$InstallDir\app\player-app" -PathType Leaf) -or
            -not (Test-Path -LiteralPath "$InstallDir\uninstall.ps1" -PathType Leaf)) {
            throw "Not an AudioForge installation. Choose a new folder."
        }
        $prefix = $InstallDir + "\"
        $running = Get-Process -ErrorAction SilentlyContinue | Where-Object {
            $_.Path -and $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)
        }
        if ($running) { throw "Quit AudioForge from the system tray before updating. Your installation has not changed." }
    }
    Step 3 "Preparing a separate copy"
    $token = [guid]::NewGuid().ToString("N")
    $staging = "$InstallDir.new-$token"
    $backup = "$InstallDir.previous-$token"
    [IO.Directory]::CreateDirectory($staging) | Out-Null
    Copy-Item -LiteralPath (Join-Path $here "app") -Destination (Join-Path $staging "app") -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $here "runtime") -Destination (Join-Path $staging "runtime") -Recurse -Force
    foreach ($file in "app-icon.ico", "uninstall.ps1", "AudioForge Player (debug).cmd", "LICENSE", "THIRD_PARTY_NOTICES.md") {
        Copy-Item -LiteralPath (Join-Path $here $file) -Destination (Join-Path $staging $file) -Force
    }
    $downloader = Join-Path $InstallDir "downloader"
    if (Test-Path -LiteralPath $downloader -PathType Container) {
        Copy-Item -LiteralPath $downloader -Destination (Join-Path $staging "downloader") -Recurse -Force
    }
    $pythonConsole = Join-Path $staging "runtime\python\python.exe"
    $entry = Join-Path $staging "app\player-app"
    Step 4 "Checking that the program starts"
    $env:PYTHONIOENCODING = "utf-8"
    try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}
    $ErrorActionPreference = "Continue"
    $env:PATH = (Join-Path $staging "runtime\bin") + ";" + $env:PATH
    $output = & $pythonConsole $entry --selfcheck 2>&1
    $selfcheck = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    $output | ForEach-Object { Write-Host "  $_" }
    if ($selfcheck -ne 0) {
        throw "The self-check failed (exit code $selfcheck). If it mentions a missing DLL, install the Microsoft Visual C++ Redistributable: winget install --id Microsoft.VCRedist.2015+.x64"
    }

    if (Test-Path -LiteralPath $InstallDir) {
        [IO.Directory]::Move($InstallDir, $backup)
        Write-Host "Previous installation retained at $backup"
    }
    try { [IO.Directory]::Move($staging, $InstallDir) }
    catch {
        if (Test-Path -LiteralPath $backup) { [IO.Directory]::Move($backup, $InstallDir) }
        throw
    }
    $python = Join-Path $InstallDir "runtime\python\pythonw.exe"
    $entry = Join-Path $InstallDir "app\player-app"
    $icon = Join-Path $InstallDir "app-icon.ico"
    if ($FilesOnly) {
        Write-Host "Verified files in $InstallDir. Skipped system integration."
        if ($transcript) { Stop-Transcript | Out-Null }
        exit 0
    }
    Step 5 "Creating shortcuts"
    try {
        $browserCmd = Join-Path $InstallDir "AudioForge Player (browser).cmd"
        @(
            '@echo off'
            'cd /d "%~dp0app"'
            '"%~dp0runtime\python\pythonw.exe" "%~dp0app\player-app" --browser'
        ) | Set-Content -LiteralPath $browserCmd -Encoding ASCII
    } catch { Write-Warning "Optional browser launcher unavailable. $($_.Exception.Message)" }
    try {
        $shell = New-Object -ComObject WScript.Shell
        function New-Shortcut($path, $target, $arguments, $name) {
            $link = $shell.CreateShortcut($path)
            $link.TargetPath = $target
            $link.Arguments = $arguments
            $link.WorkingDirectory = Join-Path $InstallDir "app"
            $link.IconLocation = $icon
            $link.Description = $name
            $link.Save()
        }
        $programs = [Environment]::GetFolderPath("Programs")
        New-Shortcut (Join-Path $programs "AudioForge Player.lnk") $python "`"$entry`"" "AudioForge Player"
        New-Shortcut (Join-Path $programs "AudioForge Player (debug).lnk") (Join-Path $InstallDir "AudioForge Player (debug).cmd") "" "AudioForge Player with a console, for troubleshooting"
        if (-not $NoDesktopShortcut) {
            try {
                New-Shortcut (Join-Path ([Environment]::GetFolderPath("Desktop")) "AudioForge Player.lnk") $python "`"$entry`"" "AudioForge Player"
            } catch { Write-Warning "Desktop shortcut unavailable. $($_.Exception.Message)" }
        }
        if ($Autostart) {
            New-Shortcut (Join-Path ([Environment]::GetFolderPath("Startup")) "AudioForge Player.lnk") $python "`"$entry`"" "AudioForge Player"
        }
    } catch { Write-Warning "Some shortcuts could not be created. $($_.Exception.Message)" }
    if ($FirewallRule) {
        try {
            Start-Process powershell -Verb RunAs -Wait -ArgumentList "-NoProfile", "-Command", "New-NetFirewallRule -DisplayName 'AudioForge Player phone' -Direction Inbound -Protocol TCP -LocalPort 47662 -Profile Private -Action Allow"
        } catch { Write-Warning "Optional firewall rule was not added. $($_.Exception.Message)" }
    }

    Step 6 "Registering the uninstaller"
    try {
        $uninstall = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AudioForgePlayer"
        New-Item -Path $uninstall -Force | Out-Null
        Set-ItemProperty $uninstall DisplayName "AudioForge Player"
        Set-ItemProperty $uninstall DisplayVersion $version
        Set-ItemProperty $uninstall DisplayIcon $icon
        Set-ItemProperty $uninstall InstallLocation $InstallDir
        Set-ItemProperty $uninstall UninstallString "powershell -NoProfile -ExecutionPolicy Bypass -File `"$InstallDir\uninstall.ps1`""
        Set-ItemProperty $uninstall NoModify 1
    } catch { Write-Warning "Windows could not register the uninstaller. Run $InstallDir\uninstall.ps1 manually. $($_.Exception.Message)" }

    Write-Host ""
    Write-Host "Installed in $InstallDir. If shortcuts are unavailable, run AudioForge Player (debug).cmd there."
    Write-Host "If it does not open, run 'AudioForge Player (debug)' from the Start menu and read the log:"
    Write-Host "  $logDir\startup.log"
} catch {
    Write-Host ""
    Write-Host "INSTALLATION FAILED: $($_.Exception.Message)" -ForegroundColor Red
    if ($staging -and (Test-Path -LiteralPath $staging)) { Write-Warning "Incomplete staged files remain in $staging" }
    $exitCode = 1
}
if ($transcript) { try { Stop-Transcript | Out-Null } catch {} }
exit $exitCode
