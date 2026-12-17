@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-debug-browser.ps1" %*
exit /b %ERRORLEVEL%
