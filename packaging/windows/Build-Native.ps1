param(
    [Parameter(Mandatory)][string]$RuntimePackage,
    [Parameter(Mandatory)][string]$OutDir
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$package = (Resolve-Path -LiteralPath $RuntimePackage).Path
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
if (Test-Path -LiteralPath $out) { throw 'Choose a new output directory.' }
$runtime = Join-Path $package 'runtime'
$icon = Join-Path $package 'app-icon.ico'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
foreach ($required in $runtime, $icon, $compiler) {
    if (!(Test-Path -LiteralPath $required)) { throw "Missing: $required" }
}
$files = git -C $root -c core.quotepath=false ls-files --cached --others --exclude-standard
if ($LASTEXITCODE -ne 0) { throw 'Cannot list source files with Git.' }
$files | Where-Object {
    $_ -notmatch '^(downloader|venv|analyzer-venv|analyzer-models|docs|scripts|packaging|\.github)(/|$)' -and
    $_ -notmatch '(^|/)(__pycache__|\.pytest_cache|test_[^/]*\.py|conftest\.py)(/|$)|^(i18n-check\.sh|\.gitignore)$' -and
    (Test-Path -LiteralPath (Join-Path $root $_) -PathType Leaf)
} | ForEach-Object {
    $target = Join-Path $out "app\$_"
    [IO.Directory]::CreateDirectory((Split-Path -Parent $target)) | Out-Null
    Copy-Item -LiteralPath (Join-Path $root $_) -Destination $target
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'VERSION') -Destination (Join-Path $out 'app\VERSION') -Force
Copy-Item -LiteralPath $runtime -Destination $out -Recurse
Copy-Item -LiteralPath $icon,(Join-Path $root 'LICENSE'),(Join-Path $root 'THIRD_PARTY_NOTICES.md') -Destination $out
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Install AudioForge.cmd'),(Join-Path $PSScriptRoot 'Install AudioForge.ps1') -Destination $out
$exe = Join-Path $out 'AudioForge Player.exe'
& $compiler /nologo /target:winexe /platform:x64 "/out:$exe" "/win32icon:$icon" /reference:System.Windows.Forms.dll (Join-Path (Split-Path $PSScriptRoot) 'AudioForgeLauncher.cs')
if ($LASTEXITCODE -ne 0) { throw 'Launcher compilation failed.' }
& (Join-Path $out 'Install AudioForge.cmd') -CheckOnly
if ($LASTEXITCODE -ne 0) { throw 'Player self-check failed.' }
