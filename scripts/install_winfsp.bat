@echo off
setlocal enabledelayedexpansion
title WEBMASTER DRIVE - WinFsp Virtual Drive Driver Installer

echo ============================================================================
echo   WEBMASTER DRIVE - WinFsp Virtual Filesystem Driver Setup
echo ============================================================================
echo.
echo WinFsp (Windows File System Proxy) enables WEBMASTER DRIVE to mount W:\
echo as a real kernel-level Windows virtual drive backed by D:\WEBMASTER-DATA.
echo.
echo Requirements:
echo   - Explicit user consent (UAC prompt may appear for system driver install)
echo   - winget (Windows Package Manager)
echo   - Python 3.12+ with pip
echo.

set /p "CONFIRM=Install WinFsp driver and Python winfspy adapter now? (y/N): "
if /i not "%CONFIRM%"=="y" (
    echo Cancelled by user. No changes were made.
    echo WEBMASTER DRIVE will continue operating in folder / subst fallback mode.
    exit /b 1
)

where winget >nul 2>&1
if errorlevel 1 (
    echo [ERROR] winget was not found on PATH.
    echo Please download and install WinFsp manually from:
    echo   https://winfsp.dev/rel/
    echo Then re-run: python -m pip install winfspy
    exit /b 1
)

echo.
echo [1/3] Installing WinFsp via winget (accepting package agreements)...
winget install -e --id WinFsp.WinFsp --accept-source-agreements --accept-package-agreements
if errorlevel 1 (
    echo [WARN] winget returned a non-zero exit code. Checking if WinFsp is already installed...
)

set "WINFSP_DLL="
if exist "C:\Program Files (x86)\WinFsp\bin\winfsp-x64.dll" set "WINFSP_DLL=C:\Program Files (x86)\WinFsp\bin\winfsp-x64.dll"
if exist "C:\Program Files\WinFsp\bin\winfsp-x64.dll" set "WINFSP_DLL=C:\Program Files\WinFsp\bin\winfsp-x64.dll"

if "%WINFSP_DLL%"=="" (
    echo [ERROR] WinFsp DLL was not found after installation attempt.
    echo Expected: C:\Program Files (x86)\WinFsp\bin\winfsp-x64.dll
    echo Download WinFsp directly from https://winfsp.dev/rel/ and retry.
    exit /b 1
)

echo [OK] Verified WinFsp driver DLL: %WINFSP_DLL%
echo.
echo [2/3] Installing Python winfspy bindings...
python -m pip install --upgrade winfspy
if errorlevel 1 (
    echo [ERROR] Failed to install Python package 'winfspy'.
    exit /b 1
)

echo.
echo [3/3] Verifying WEBMASTER DRIVE driver readiness...
python -c "from webmaster_core.drive_winfsp import check_winfsp_driver; import json; s = check_winfsp_driver(); print(json.dumps(s, indent=2)); raise SystemExit(0 if s.get('available') else 1)"
if errorlevel 1 (
    echo [WARN] WinFsp DLL is present, but winfspy readiness check did not pass.
    echo Open a NEW terminal session and run: wm drive check
    exit /b 1
)

echo.
echo [SUCCESS] WinFsp driver and winfspy are installed and ready.
echo You can now run: wm drive mount
exit /b 0
