@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Setup complete. Open Launch Event Horizon.cmd.
pause
exit /b 0
:fail
echo Setup failed. Install Python 3.12 from python.org, then retry.
pause
exit /b 1
