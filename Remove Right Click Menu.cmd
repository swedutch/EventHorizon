@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m event_horizon.explorer --uninstall
if errorlevel 1 (
  pause
  exit /b 1
)
pause
