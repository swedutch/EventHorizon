@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Run Setup.cmd first.
  pause
  exit /b 1
)
start "Event Horizon" ".venv\Scripts\pythonw.exe" -m event_horizon
