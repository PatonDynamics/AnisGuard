@echo off
rem Launch the installed Windows dashboard with Python or the PowerShell fallback.
setlocal enabledelayedexpansion
title AnisGuard Pro
color 0A
echo =====================================================
echo            ANISGUARD PRO - DESKTOP APP
echo =====================================================
echo.

:: Prefer real Python 3 (skip the 0-byte Windows 11 Microsoft Store alias under WindowsApps).
:: server.py opens a native desktop window (pywebview) and falls back cleanly on its own.
set "PYTHON_EXE="
set "PYTHON_ARGS="
py -3 -c "import sys; raise SystemExit(0)" >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON_EXE=py"
    set "PYTHON_ARGS=-3"
)
if not defined PYTHON_EXE (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        if not defined PYTHON_EXE (
            echo "%%~P" | findstr /I "WindowsApps" >nul 2>nul
            if errorlevel 1 (
                "%%~P" -c "import sys; raise SystemExit(0 if sys.version_info[0]>=3 else 1)" >nul 2>nul
                if !errorlevel!==0 set "PYTHON_EXE=%%~P"
            )
        )
    )
)
set "APP_ROOT=%~dp0"
if not exist "%APP_ROOT%server.ps1" (
    if exist "%~dp0..\..\server.ps1" (
        for %%I in ("%~dp0..\..") do set "APP_ROOT=%%~fI\"
    )
)

if defined PYTHON_EXE (
    echo Launching AnisGuard in a native desktop window...
    if defined PYTHON_ARGS (
        "%PYTHON_EXE%" %PYTHON_ARGS% "%APP_ROOT%server.py"
    ) else (
        "%PYTHON_EXE%" "%APP_ROOT%server.py"
    )
    goto :end
)

:: Fallback: no Python installed - use the zero-dependency PowerShell server.
:: Start server first, wait for it to be ready, THEN open browser.
echo Starting AnisGuard server (PowerShell mode)...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%scripts\launch_readiness.ps1" -ProbeOnly -RuntimeRoot "%APP_ROOT%." -Port 8488 >nul 2>&1
set "BACKEND_STATE=!errorlevel!"
if "!BACKEND_STATE!"=="3" (
    set "ANISGUARD_NO_BROWSER=1"
    start /b powershell.exe -ExecutionPolicy Bypass -NoProfile -File "%APP_ROOT%server.ps1"
) else if not "!BACKEND_STATE!"=="0" (
    echo [ERROR] Port 8488 is occupied or backend identity is unverified. Launch refused.
    goto :end
)

:: Poll for this runtime identity; the backend owns collision refusal.
set "READY="
if "!BACKEND_STATE!"=="0" set "READY=1"
for /l %%i in (1,1,16) do (
    if not defined READY (
        timeout /t 1 /nobreak >nul 2>&1
        powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%scripts\launch_readiness.ps1" -ProbeOnly -RuntimeRoot "%APP_ROOT%." -Port 8488 >nul 2>&1
        if !errorlevel! == 0 set "READY=1"
    )
)

if defined READY (
    start "" "http://127.0.0.1:8488"
) else (
    echo.
    echo [ERROR] AnisGuard server did not start in time.
    echo Try running this file again, or run server.ps1 directly.
)

:end
pause
