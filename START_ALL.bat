@echo off
setlocal
cd /d "%~dp0"

echo Starting Football Knowledge Graph services...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_all.ps1" %*

if errorlevel 1 (
  echo.
  echo Startup failed. See the message above and outputs\runtime logs.
  pause
  exit /b 1
)

endlocal
