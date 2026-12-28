@echo off
cd /d "%~dp0"
where python >nul 2>nul
if not errorlevel 1 goto run_python
where py >nul 2>nul
if not errorlevel 1 goto run_py
echo Python 3 was not found. Install Python 3.10+ from https://www.python.org/downloads/
pause
exit /b 1

:run_python
python launcher.py --install-shortcuts
set "RC=%errorlevel%"
if not "%RC%"=="0" pause
exit /b %RC%

:run_py
py -3 launcher.py --install-shortcuts
set "RC=%errorlevel%"
if not "%RC%"=="0" pause
exit /b %RC%
