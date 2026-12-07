@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install AudioForge.ps1" %*
set "AF_RESULT=%ERRORLEVEL%"
if /I "%~1"=="-CheckOnly" exit /b %AF_RESULT%
if not "%AF_RESULT%"=="0" echo Installation failed. See the message above.
pause
exit /b %AF_RESULT%
