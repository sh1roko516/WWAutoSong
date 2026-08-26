@echo off
setlocal
cd /d "%~dp0"
title WWAutoSong Updater

echo ================================================
echo   WWAutoSong - Updater
echo ================================================
echo.
echo Fetching latest code from GitHub (via proxy)...
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update.ps1" %*

echo.
pause
