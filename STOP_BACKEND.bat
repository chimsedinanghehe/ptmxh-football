@echo off
setlocal

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop_backend.ps1"
if errorlevel 1 (
    echo.
    echo Khong the dung backend. Xem thong bao o tren.
    pause
    exit /b 1
)

timeout /t 2 /nobreak >nul 2>&1
exit /b 0
