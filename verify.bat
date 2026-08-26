@echo off
setlocal
cd /d "%~dp0"
title WWAutoSong Verify

echo ================================================
echo   WWAutoSong - Environment Check
echo ================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0verify.ps1"

echo.
pause
