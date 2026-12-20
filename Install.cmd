@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\install.ps1" %*
if errorlevel 2 (
    echo Cancelled.
) else if errorlevel 1 (
    echo Install failed. See README.md
)
pause
