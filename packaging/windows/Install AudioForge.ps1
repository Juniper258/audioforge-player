param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$exe = Join-Path $here 'AudioForge Player.exe'
function Test-Player($launcher) {
    $process = Start-Process -FilePath $launcher -ArgumentList '--selfcheck' -Wait -PassThru
    if ($process.ExitCode -ne 0) { throw "AudioForge self-check failed ($($process.ExitCode))." }
}
function Install-Dependency($id) {
    if (!(Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        throw "Install App Installer from Microsoft Store, then retry. Required package: $id"
    }
    & winget.exe install --id $id --exact --source winget --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw "winget failed for $id ($LASTEXITCODE)." }
}
function Test-WebView {
    foreach ($hive in 'HKLM:', 'HKCU:') {
        foreach ($branch in 'SOFTWARE', 'SOFTWARE\WOW6432Node') {
            $key = "$hive\$branch\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
            $version = (Get-ItemProperty -LiteralPath $key -Name pv -ErrorAction SilentlyContinue).pv
            if ($version -and $version -ne '0.0.0.0') { return $true }
        }
    }
    return $false
}
if (![Environment]::Is64BitOperatingSystem) { throw 'Windows x64 is required.' }
foreach ($file in 'AudioForge Player.exe','app\player-app','runtime\python\pythonw.exe','runtime\python\python.exe','runtime\bin\mpv.exe','runtime\bin\ffmpeg.exe','runtime\bin\ffprobe.exe') {
    if (!(Test-Path -LiteralPath (Join-Path $here $file) -PathType Leaf)) { throw "Extract the entire package. Missing: $file" }
}
if ($CheckOnly) { Test-Player $exe; exit 0 }
$vcKey = 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64'
if ((Get-ItemProperty -LiteralPath $vcKey -Name Installed -ErrorAction SilentlyContinue).Installed -ne 1) {
    Install-Dependency 'Microsoft.VCRedist.2015+.x64'
}
if (!(Test-WebView)) { Install-Dependency 'Microsoft.EdgeWebView2Runtime' }
Test-Player $exe

# Each install is staged in a fresh folder so a failed update cannot break the current shortcut.
$programs = Join-Path $env:LOCALAPPDATA 'Programs'
$version = (Get-Content -LiteralPath (Join-Path $here 'app\VERSION') -Raw).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid AudioForge version.' }
$destination = Join-Path $programs ("AudioForge Player $version x64")
if (Test-Path -LiteralPath $destination) {
    $destination += '-' + [Guid]::NewGuid().ToString('N').Substring(0,8)
}
New-Item -ItemType Directory -Path $destination -Force | Out-Null
foreach ($item in 'app','runtime','AudioForge Player.exe','app-icon.ico','LICENSE','THIRD_PARTY_NOTICES.md') {
    Copy-Item -LiteralPath (Join-Path $here $item) -Destination $destination -Recurse
}
$installedExe = Join-Path $destination 'AudioForge Player.exe'
Test-Player $installedExe
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in 'DesktopDirectory', 'Programs') {
    $shortcutPath = Join-Path ([Environment]::GetFolderPath($folder)) 'AudioForge Player.lnk'
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $installedExe
    $shortcut.WorkingDirectory = $destination
    $shortcut.IconLocation = Join-Path $destination 'app-icon.ico'
    $shortcut.Save()
}
Write-Host "AudioForge Player installed in $destination"
Start-Process -FilePath $installedExe -WorkingDirectory $destination -WindowStyle Hidden
