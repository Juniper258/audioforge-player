@echo off
setlocal
title AudioForge Player (debug)
set "AF_ROOT=%~dp0"
cd /d "%AF_ROOT%app"
echo Starting AudioForge Player with a console. Errors will appear here.
echo Log file: %LOCALAPPDATA%\AudioForge Player\logs\startup.log
echo.
"%AF_ROOT%runtime\python\python.exe" "%AF_ROOT%app\player-app" %*
echo.
echo AudioForge Player exited with code %errorlevel%.
pause
