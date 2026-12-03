@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0nx2\transfer-v2.ps1" %*
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%