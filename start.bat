@echo off
title SignalPulse Sentinel Agent
cd /d "%~dp0"

where python >nul 2>nul
if %errorlevel%==0 (
    set "PY=python"
) else (
    where py >nul 2>nul
    if %errorlevel%==0 (
        set "PY=py -3"
    ) else (
        echo Python 3 was not found. Please install Python 3.10+ from https://www.python.org/downloads/
        pause
        exit /b 1
    )
)

echo Checking and installing dependencies (first run takes a moment)...
%PY% -m pip install --quiet -r requirements.txt
if %errorlevel% neq 0 (
    echo Failed to install dependencies. Please check your internet connection.
    pause
    exit /b 1
)

echo Starting SignalPulse on http://localhost:8080 ...
start "" http://localhost:8080
%PY% -m uvicorn app.main:app --host 127.0.0.1 --port 8080
pause
