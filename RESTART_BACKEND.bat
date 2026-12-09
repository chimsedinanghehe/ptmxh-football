@echo off
setlocal
cd /d "%~dp0"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\restart_backend.ps1"
if errorlevel 1 (
    echo.
    echo Khong the khoi dong lai backend. Xem thong bao o tren.
    pause
    exit /b 1
)

timeout /t 3 /nobreak >nul 2>&1
exit /b 0
