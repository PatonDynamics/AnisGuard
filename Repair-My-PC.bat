@echo off
rem Preview legacy AnisGuard repair and run it only after confirmation.
setlocal
title AnisGuard Repair Utility
color 0B

echo =======================================================
echo             ANISGUARD SHIELD REPAIR UTILITY
echo =======================================================
echo.
echo This checks a folder for old AnisGuard shield files and
echo removes only files that match AnisGuard's own signatures.
echo It does a report first. Nothing changes until you confirm.
echo.

set "DEFAULT_TARGET=%USERPROFILE%\Projects"
set /p "TARGET_DIR=Folder to scan [%DEFAULT_TARGET%]: "
if "%TARGET_DIR%"=="" set "TARGET_DIR=%DEFAULT_TARGET%"

if not exist "%TARGET_DIR%" (
    echo.
    echo [ERROR] That folder does not exist:
    echo %TARGET_DIR%
    echo.
    echo Try again with the folder where your coding projects live.
    pause
    exit /b 1
)

echo.
echo Step 1: Report only. No files will be changed.
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Repair-Shield.ps1" -TargetDirectory "%TARGET_DIR%" -NonInteractive
if errorlevel 1 (
    echo.
    echo [ERROR] Repair report failed. Nothing was changed.
    pause
    exit /b 1
)

echo.
echo =======================================================
echo REPORT COMPLETE
echo =======================================================
echo.
set /p "CONFIRM=Clean only the AnisGuard-owned files listed above? (Y/N): "
if /i "%CONFIRM%" neq "Y" (
    echo.
    echo Cleanup cancelled. Nothing was changed.
    pause
    exit /b 0
)

echo.
echo Step 2: Cleaning confirmed AnisGuard-owned files...
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Repair-Shield.ps1" -TargetDirectory "%TARGET_DIR%" -Execute -NonInteractive
if errorlevel 1 (
    echo.
    echo [ERROR] Cleanup failed. See messages above.
    pause
    exit /b 1
)

echo.
echo Cleanup complete.
pause
endlocal
