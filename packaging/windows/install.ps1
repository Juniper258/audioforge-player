param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "Programs\AudioForge Player"),
    [switch]$Autostart,
    [switch]$NoDesktopShortcut,
    [switch]$FirewallRule
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $env:LOCALAPPDATA "AudioForge Player\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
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
    foreach ($required in "app\VERSION", "app\player-app", "runtime\python\python.exe", "runtime\python\pythonw.exe", "runtime\bin\mpv.exe", "runtime\bin\ffmpeg.exe", "app-icon.ico") {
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

    Step 2 "Closing a running copy, if any"
    $prefix = $InstallDir.TrimEnd("\") + "\"
    Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Path -and $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)
    } | ForEach-Object { Write-Host "  stopping $($_.ProcessName)"; Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 500

    Step 3 "Copying the program"
    $staging = "$InstallDir.new"
    if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $staging | Out-Null
    Copy-Item -LiteralPath (Join-Path $here "app") -Destination (Join-Path $staging "app") -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $here "runtime") -Destination (Join-Path $staging "runtime") -Recurse -Force
    foreach ($file in "app-icon.ico", "uninstall.ps1", "AudioForge Player (debug).cmd", "LICENSE", "THIRD_PARTY_NOTICES.md") {
        Copy-Item -LiteralPath (Join-Path $here $file) -Destination (Join-Path $staging $file) -Force
    }
    $downloader = Join-Path $InstallDir "downloader"
    if (Test-Path -LiteralPath $downloader -PathType Container) {
        Copy-Item -LiteralPath $downloader -Destination (Join-Path $staging "downloader") -Recurse -Force
    }
    if (Test-Path -LiteralPath $InstallDir) { Remove-Item -LiteralPath $InstallDir -Recurse -Force }
    Move-Item -LiteralPath $staging -Destination $InstallDir

    $python = Join-Path $InstallDir "runtime\python\pythonw.exe"
    $pythonConsole = Join-Path $InstallDir "runtime\python\python.exe"
    $entry = Join-Path $InstallDir "app\player-app"
    $icon = Join-Path $InstallDir "app-icon.ico"

    Step 4 "Checking that the program starts"
    $ErrorActionPreference = "Continue"
    $env:PATH = (Join-Path $InstallDir "runtime\bin") + ";" + $env:PATH
    $output = & $pythonConsole $entry --selfcheck 2>&1
    $selfcheck = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    $output | ForEach-Object { Write-Host "  $_" }
    if ($selfcheck -ne 0) {
        throw "The self-check failed (exit code $selfcheck). If it mentions a missing DLL, install the Microsoft Visual C++ Redistributable: winget install --id Microsoft.VCRedist.2015+.x64"
    }

    Step 5 "Creating shortcuts"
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
        New-Shortcut (Join-Path ([Environment]::GetFolderPath("Desktop")) "AudioForge Player.lnk") $python "`"$entry`"" "AudioForge Player"
    }
    if ($Autostart) {
        New-Shortcut (Join-Path ([Environment]::GetFolderPath("Startup")) "AudioForge Player.lnk") $python "`"$entry`"" "AudioForge Player"
    }
    if ($FirewallRule) {
        Start-Process powershell -Verb RunAs -Wait -ArgumentList "-NoProfile", "-Command", "New-NetFirewallRule -DisplayName 'AudioForge Player phone' -Direction Inbound -Protocol TCP -LocalPort 47662 -Profile Private -Action Allow"
    }

    Step 6 "Registering the uninstaller"
    $uninstall = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AudioForgePlayer"
    New-Item -Path $uninstall -Force | Out-Null
    Set-ItemProperty $uninstall DisplayName "AudioForge Player"
    Set-ItemProperty $uninstall DisplayVersion $version
    Set-ItemProperty $uninstall DisplayIcon $icon
    Set-ItemProperty $uninstall InstallLocation $InstallDir
    Set-ItemProperty $uninstall UninstallString "powershell -NoProfile -ExecutionPolicy Bypass -File `"$InstallDir\uninstall.ps1`""
    Set-ItemProperty $uninstall NoModify 1

    Write-Host ""
    Write-Host "Installed. Start AudioForge Player from the Start menu or the desktop shortcut."
    Write-Host "If it does not open, run 'AudioForge Player (debug)' from the Start menu and read the log:"
    Write-Host "  $logDir\startup.log"
} catch {
    Write-Host ""
    Write-Host "INSTALLATION FAILED: $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
}
if ($transcript) { try { Stop-Transcript | Out-Null } catch {} }
exit $exitCode
