@echo off
rem Check that the release is extracted, then run the Windows installer.
setlocal
title AnisGuard - Setup
color 0A

echo =====================================================
echo        ANISGUARD PRO  -  SETUP / INSTALL
echo =====================================================
echo.
echo This runs ONCE. It installs the app and puts a
echo shortcut on your Desktop. After this, just
echo double-click the Desktop icon to launch.
echo.

if not exist "%~dp0server.ps1" (
    echo [ERROR] server.ps1 not found.
    echo Make sure you extracted the ZIP first, then
    echo run this file from inside the extracted folder.
    echo.
    pause
    exit /b 1
)

echo Running installer...
powershell.exe -ExecutionPolicy Bypass -NoProfile -File "%~dp0Setup-AnisGuard.ps1"
if errorlevel 1 (
    echo.
    echo [ERROR] Setup failed. See messages above.
    pause
    exit /b 1
)

pause
endlocal
