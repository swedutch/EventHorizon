@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run Setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m event_horizon.explorer --install
if errorlevel 1 (
  pause
  exit /b 1
)
pause
