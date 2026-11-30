param(
    [switch]$PurgeData,
    [switch]$Yes
)

$ErrorActionPreference = "Stop"
$installDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$dataDirs = @((Join-Path $env:APPDATA "audioforge-player"), (Join-Path $env:LOCALAPPDATA "audioforge-player"), (Join-Path $env:LOCALAPPDATA "AudioForge Player"))

Get-Process -Name "pythonw", "python", "mpv", "ffmpeg" -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith($installDir, [StringComparison]::OrdinalIgnoreCase) } |
    Stop-Process -Force

$links = @(
    (Join-Path ([Environment]::GetFolderPath("Programs")) "AudioForge Player.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Programs")) "AudioForge Player (debug).lnk"),
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "AudioForge Player.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Startup")) "AudioForge Player.lnk")
)
foreach ($link in $links) { Remove-Item -Force -ErrorAction SilentlyContinue $link }
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AudioForgePlayer"
Remove-NetFirewallRule -DisplayName "AudioForge Player phone" -ErrorAction SilentlyContinue

$purge = $PurgeData
if (-not $purge -and -not $Yes) {
    $answer = Read-Host "Also delete your library, settings and cache? Your music files are never touched. [y/N]"
    $purge = $answer -match "^(y|yes)$"
}
if ($purge) {
    foreach ($dir in $dataDirs) { Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $dir }
    Write-Host "User data deleted."
} else {
    Write-Host "User data kept in $($dataDirs -join ' and ')"
}

Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "$installDir.previous"
Start-Process powershell -WindowStyle Hidden -ArgumentList "-NoProfile", "-Command", "Start-Sleep -Seconds 2; Remove-Item -Recurse -Force '$installDir'"
Write-Host "AudioForge Player removed."
