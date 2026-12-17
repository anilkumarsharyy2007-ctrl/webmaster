@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ==========================================
echo   WEBMASTER CLI - Windows Installer
echo ==========================================

where python >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Python 3.12+ was not found in PATH.
    echo Please install Python 3.12+ from https://www.python.org/downloads/ and re-run install.bat.
    exit /b 1
)

python "%~dp0scripts\windows_installer.py" %*
set "INSTALL_EXIT=%ERRORLEVEL%"
if %INSTALL_EXIT% NEQ 0 (
    echo [ERROR] Installation failed with exit code %INSTALL_EXIT%.
    exit /b %INSTALL_EXIT%
)

echo.
echo [SUCCESS] WEBMASTER CLI installed successfully.
exit /b 0
