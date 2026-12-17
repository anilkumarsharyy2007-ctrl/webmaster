@echo off
setlocal
title WEBMASTER CLI
cd /d "%~dp0"

where python >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Python 3.12+ is required to run WEBMASTER CLI.
    pause
    exit /b 1
)

where node >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Node.js is required to start the WEBMASTER dashboard server.
    pause
    exit /b 1
)

set "WEBMASTER_REPO=%~dp0"
set "PYTHONPATH=%~dp0;%PYTHONPATH%"

echo Launching WEBMASTER CLI Dashboard at http://127.0.0.1:4310 ...
python -m webmaster_core dashboard --port 4310
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] WEBMASTER Dashboard exited with error code %ERRORLEVEL%.
    pause
    exit /b %ERRORLEVEL%
)
exit /b 0
