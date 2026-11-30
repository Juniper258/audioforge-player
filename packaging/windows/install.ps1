param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "Programs\AudioForge Player"),
    [switch]$Autostart,
    [switch]$NoDesktopShortcut,
    [switch]$FirewallRule
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$version = (Get-Content (Join-Path $here "app\VERSION") -Raw).Trim()
$python = Join-Path $InstallDir "runtime\python\pythonw.exe"
$entry = Join-Path $InstallDir "app\player-app"
$icon = Join-Path $InstallDir "app-icon.ico"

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

if (-not (Test-WebView2)) {
    Write-Host "The Microsoft Edge WebView2 runtime is not installed. Without it the player opens in your browser."
    Write-Host "Install it with:  winget install --id Microsoft.EdgeWebView2Runtime --exact"
}

Write-Host "Installing AudioForge Player $version into $InstallDir"
$staging = "$InstallDir.new"
if (Test-Path $staging) { Remove-Item -Recurse -Force $staging }
New-Item -ItemType Directory -Force -Path $staging | Out-Null
Copy-Item -Recurse -Force (Join-Path $here "app") (Join-Path $staging "app")
Copy-Item -Recurse -Force (Join-Path $here "runtime") (Join-Path $staging "runtime")
foreach ($file in "app-icon.ico", "uninstall.ps1", "LICENSE", "THIRD_PARTY_NOTICES.md") {
    Copy-Item -Force (Join-Path $here $file) (Join-Path $staging $file)
}
if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
Move-Item $staging $InstallDir

$shell = New-Object -ComObject WScript.Shell
function New-Shortcut($path) {
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $python
    $link.Arguments = "`"$entry`""
    $link.WorkingDirectory = Join-Path $InstallDir "app"
    $link.IconLocation = $icon
    $link.Description = "AudioForge Player"
    $link.Save()
}

$programs = Join-Path ([Environment]::GetFolderPath("Programs")) "AudioForge Player.lnk"
New-Shortcut $programs
if (-not $NoDesktopShortcut) {
    New-Shortcut (Join-Path ([Environment]::GetFolderPath("Desktop")) "AudioForge Player.lnk")
}
if ($Autostart) {
    New-Shortcut (Join-Path ([Environment]::GetFolderPath("Startup")) "AudioForge Player.lnk")
}
if ($FirewallRule) {
    Start-Process powershell -Verb RunAs -Wait -ArgumentList "-NoProfile", "-Command", "New-NetFirewallRule -DisplayName 'AudioForge Player phone' -Direction Inbound -Protocol TCP -LocalPort 47662 -Profile Private -Action Allow"
}

$uninstall = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AudioForgePlayer"
New-Item -Path $uninstall -Force | Out-Null
Set-ItemProperty $uninstall DisplayName "AudioForge Player"
Set-ItemProperty $uninstall DisplayVersion $version
Set-ItemProperty $uninstall DisplayIcon $icon
Set-ItemProperty $uninstall InstallLocation $InstallDir
Set-ItemProperty $uninstall UninstallString "powershell -NoProfile -ExecutionPolicy Bypass -File `"$InstallDir\uninstall.ps1`""
Set-ItemProperty $uninstall NoModify 1

Write-Host "Installed. Start it from the Start menu."
