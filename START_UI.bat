@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"

if exist ".venv\Scripts\python.exe" (
  set "FOOTBALL_KG_PYTHON=.venv\Scripts\python.exe"
) else (
  set "FOOTBALL_KG_PYTHON=python"
)

echo Dang khoi dong Football KG Pipeline Console...
"%FOOTBALL_KG_PYTHON%" -m football_kg.console --open

if errorlevel 1 (
  echo.
  echo Khong the khoi dong giao dien. Kiem tra Python va moi truong .venv.
  pause
)
endlocal
