@echo off
rem Start the extracted Windows bundle with Python or the PowerShell fallback.
setlocal enabledelayedexpansion
title AnisGuard Pro
color 0A

echo =====================================================
echo           ANISGUARD PRO  -  STARTING...
echo =====================================================
echo.

:: --- PRE-FLIGHT: catch "still inside the ZIP" --------------------------------
set "APP_ROOT=%~dp0"
if not exist "%APP_ROOT%server.ps1" (
    if exist "%~dp0..\..\server.ps1" (
        for %%I in ("%~dp0..\..") do set "APP_ROOT=%%~fI\"
    ) else (
        echo [ERROR] server.ps1 not found next to this file.
        echo.
        echo  You are probably running this from INSIDE the ZIP.
        echo  Close this window, right-click the ZIP and choose
        echo  "Extract All...", then open the extracted folder and
        echo  double-click START_HERE_WINDOWS.bat again.
        echo.
        pause
        exit /b 1
    )
)
if not exist "%APP_ROOT%ui\index.html" (
    echo [ERROR] ui\index.html is missing. The ZIP may be incomplete.
    echo  Re-download or re-extract and try again.
    echo.
    pause
    exit /b 1
)

:: The installer also creates shortcuts. Portable launches leave them alone by default.
if /I "%~1"=="--create-shortcuts" (
    powershell.exe -ExecutionPolicy Bypass -NoProfile -File "%~dp0Create-Desktop-Shortcuts.ps1"
    if errorlevel 1 (
        echo [ERROR] Could not create AnisGuard shortcuts. See the error above.
        pause
        exit /b 1
    )
)

:: --- PYTHON PATH (best experience, optional) ---------------------------------
:: Skip the 0-byte Windows 11 Microsoft Store python.exe alias under WindowsApps.
set "PYTHON_EXE="
set "PYTHON_ARGS="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON_EXE=py"
    set "PYTHON_ARGS=-3"
)
if not defined PYTHON_EXE (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        if not defined PYTHON_EXE (
            echo "%%~P" | findstr /I "WindowsApps" >nul 2>nul
            if errorlevel 1 (
                "%%~P" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
                if !errorlevel!==0 set "PYTHON_EXE=%%~P"
            )
        )
    )
)
if defined PYTHON_EXE (
    echo [+] Python detected. Launching full desktop app...
    if defined PYTHON_ARGS (
        "%PYTHON_EXE%" %PYTHON_ARGS% "%APP_ROOT%server.py"
    ) else (
        "%PYTHON_EXE%" "%APP_ROOT%server.py"
    )
    goto :done
)

:: --- POWERSHELL PATH (built-in on Windows 11, no install needed) -------------
echo [+] Using built-in Windows server (no Python needed - this is normal).
echo.

:: server.ps1 reuses only a verified backend from this runtime root. Do not kill
:: every PowerShell process: it can terminate unrelated user work.

:: Open the server in its OWN named window.
:: Using a separate window means:
::   - errors in server.ps1 are visible
::   - the server survives after this launcher window closes
echo Starting server window (keep it open while using the app)...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%scripts\launch_readiness.ps1" -ProbeOnly -RuntimeRoot "%APP_ROOT%." -Port 8488 >nul 2>&1
set "BACKEND_STATE=!errorlevel!"
if "!BACKEND_STATE!"=="3" (
    set "ANISGUARD_NO_BROWSER=1"
    start "AnisGuard Server" powershell.exe -ExecutionPolicy Bypass -NoProfile -File "%APP_ROOT%server.ps1"
) else if not "!BACKEND_STATE!"=="0" (
    echo [ERROR] Port 8488 is occupied or backend identity is unverified. Launch refused.
    goto :done
)

:: Poll for this runtime identity; the backend owns collision refusal.
echo Waiting for server to be ready...
set "READY="
if "!BACKEND_STATE!"=="0" set "READY=1"
for /l %%i in (1,1,20) do (
    if not defined READY (
        timeout /t 1 /nobreak >nul 2>&1
        powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%APP_ROOT%scripts\launch_readiness.ps1" -ProbeOnly -RuntimeRoot "%APP_ROOT%." -Port 8488 >nul 2>&1
        if !errorlevel!==0 set "READY=1"
    )
)

if defined READY (
    echo Server ready! Opening browser...
    start "" "http://127.0.0.1:8488"
    echo.
    echo =====================================================
    echo  AnisGuard is running at http://127.0.0.1:8488
    echo.
    echo  KEEP THE "AnisGuard Server" WINDOW OPEN.
    echo  Close it only when you want to stop the app.
    echo =====================================================
) else (
    echo.
    echo [ERROR] Server did not respond within 20 seconds.
    echo.
    echo  Look at the "AnisGuard Server" window for the error.
    echo  Common fixes:
    echo    1. Right-click START_HERE_WINDOWS.bat
    echo       and choose "Run as Administrator"
    echo    2. Make sure nothing else is using port 8488
    echo    3. Try running server.ps1 directly
)

:done
echo.
pause
endlocal
