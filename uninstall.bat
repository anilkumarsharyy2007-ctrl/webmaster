@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Python was not found in PATH.
    exit /b 1
)

python "%~dp0scripts\windows_uninstaller.py" %*
exit /b %ERRORLEVEL%
