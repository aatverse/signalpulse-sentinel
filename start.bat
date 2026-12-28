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
        echo Python 3 was not found. Please install Python 3.10+ from https://www.python.org/downloads/
        if "%SILENT%"=="0" pause
        exit /b 1
    )
)

if not exist "data" mkdir "data"

echo [%date% %time%] Starting SignalPulse (silent=%SILENT%) > "data\pip.log"

if "%SILENT%"=="1" (
    %PY% -m pip install --quiet -r requirements.txt >> "data\pip.log" 2>&1
    if %errorlevel% neq 0 (
        echo [%date% %time%] pip install failed >> "data\pip.log"
        exit /b 1
    )
    :: Start uvicorn detached & hidden, wait until port 8080 responds, then open browser
    powershell -NoProfile -Command "$py = (Get-Command '%PY%' -ErrorAction SilentlyContinue).Source; if (-not $py) { $py = 'py' }; $pyArgs = @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8080'); if ($py -like '*\py.exe' -or $py -eq 'py') { $pyArgs = @('-3') + $pyArgs }; $wd = (Get-Location).Path; Start-Process -FilePath $py -ArgumentList $pyArgs -WorkingDirectory $wd -WindowStyle Hidden -RedirectStandardOutput 'data\signalpulse.log' -RedirectStandardError 'data\signalpulse.err.log'; for ($i=0; $i -lt 30; $i++) { try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8080/api/health' -TimeoutSec 2; if ($r.StatusCode -eq 200) { Start-Process 'http://localhost:8080'; exit 0 } } catch {}; Start-Sleep -Milliseconds 500 }; exit 1"
    exit /b %errorlevel%
) else (
    echo Checking and installing dependencies (first run takes a moment)...
    %PY% -m pip install --quiet -r requirements.txt
    if %errorlevel% neq 0 (
        echo Failed to install dependencies. Please check your internet connection.
        pause
        exit /b 1
    )
    echo Starting SignalPulse on http://localhost:8080 ...
    start "" /B cmd /c "timeout /t 3 >nul & start "" http://localhost:8080"
    %PY% -m uvicorn app.main:app --host 127.0.0.1 --port 8080
    pause
)
