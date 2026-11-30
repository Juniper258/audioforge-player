@echo off
setlocal
title AudioForge Player installer
set "AF_HERE=%~dp0"
if not exist "%AF_HERE%install.ps1" goto notextracted
if not exist "%AF_HERE%app\VERSION" goto notextracted
if not exist "%AF_HERE%runtime\python\python.exe" goto notextracted
set "AF_PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%AF_PS%" set "AF_PS=powershell"
echo Unblocking the downloaded files, this can take a moment...
"%AF_PS%" -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath $env:AF_HERE -Recurse -Force -File | Unblock-File -ErrorAction SilentlyContinue"
"%AF_PS%" -NoProfile -ExecutionPolicy Bypass -File "%AF_HERE%install.ps1" %*
if errorlevel 1 goto failed
echo.
pause
exit /b 0

:notextracted
echo.
echo This installer must be run from the extracted folder, not from inside the zip file.
echo Close this window, right-click the downloaded zip, choose "Extract All...",
echo then open the new folder and double-click install.cmd again.
echo.
pause
exit /b 1

:failed
echo.
echo The installation did not finish. The details are in:
echo   %LOCALAPPDATA%\AudioForge Player\logs\install.log
echo If you report the problem, please attach that file.
echo.
pause
exit /b 1
