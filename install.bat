@echo off
setlocal
cd /d "%~dp0"
title WWAutoSong Installer

echo ================================================
echo   WWAutoSong - One-click Installer
echo ================================================
echo.
echo Running install.ps1 (bypassing execution policy)...
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*

if errorlevel 1 (
    echo.
    echo [FAILED] Installation did not complete. See messages above.
) else (
    echo.
    echo [DONE] Installation finished. Run start.bat to launch.
)
echo.
pause
