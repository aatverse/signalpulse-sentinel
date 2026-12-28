@echo off
title SignalPulse Sentinel Agent
cd /d "%~dp0"

set "SILENT=0"
if /i "%~1"=="silent" set "SILENT=1"

:: Avoid starting a duplicate instance if port 8080 is already listening
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>nul
if %errorlevel%==0 (
    start "" http://localhost:8080
    exit /b 0
)

where python >nul 2>nul
if %errorlevel%==0 (
    set "PY=python"
) else (
    where py >nul 2>nul
    if %errorlevel%==0 (
        set "PY=py -3"
    ) else (
        if "%SILENT%"=="0" (
            echo Python 3 was not found. Please install Python 3.10+ from https://www.python.org/downloads/
            pause
        )
        exit /b 1
    )
)

if not exist "data" mkdir "data"

if "%SILENT%"=="1" (
    %PY% -m pip install --quiet -r requirements.txt >> "data\signalpulse.log" 2>&1
    if %errorlevel% neq 0 exit /b 1
    start "" http://localhost:8080
    %PY% -m uvicorn app.main:app --host 127.0.0.1 --port 8080 >> "data\signalpulse.log" 2>&1
) else (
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
)
