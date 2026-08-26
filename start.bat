@echo off
setlocal
cd /d "%~dp0"
title WWAutoSong

rem uv defaults to %USERPROFILE%\.local\bin; make sure it is on PATH
where uv >nul 2>nul
if errorlevel 1 (
    if exist "%USERPROFILE%\.local\bin\uv.exe" set "PATH=%USERPROFILE%\.local\bin;%PATH%"
)

where uv >nul 2>nul
if errorlevel 1 (
    echo [ERROR] uv not found. Please run install.bat first.
    pause
    exit /b 1
)

echo Starting WWAutoSong at http://127.0.0.1:8765 ...
echo.
uv run python app.py

echo.
echo [INFO] If a UAC prompt appeared and you approved it, the program is now
echo        running in a separate window and a browser should have opened.
echo        You can close this window.
echo.
pause
