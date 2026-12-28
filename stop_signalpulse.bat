@echo off
cd /d "%~dp0"
where python >nul 2>nul
if not errorlevel 1 goto run_python
where py >nul 2>nul
if not errorlevel 1 goto run_py
echo Python 3 was not found.
pause
exit /b 1

:run_python
python launcher.py --stop
timeout /t 2 >nul
exit /b 0

:run_py
py -3 launcher.py --stop
timeout /t 2 >nul
exit /b 0
