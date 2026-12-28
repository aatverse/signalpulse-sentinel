@echo off
title Install SignalPulse Auto-Start
cd /d "%~dp0"

set "SCRIPT_DIR=%~dp0"
:: Remove trailing backslash cleanly
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
set "TARGET=%SCRIPT_DIR%\start_silent.vbs"

if not exist "%TARGET%" (
    echo ERROR: Could not find "%TARGET%".
    echo Make sure you extracted the whole zip folder first.
    pause
    exit /b 1
)

:: Create Desktop (handles OneDrive Desktop too!) and Startup shortcuts via VBScript (no PowerShell quote bugs)
set "TMPVBS=%TEMP%\sp_make_shortcuts.vbs"
> "%TMPVBS%" echo Set ws = CreateObject("WScript.Shell")
>> "%TMPVBS%" echo startupDir = ws.SpecialFolders("Startup")
>> "%TMPVBS%" echo desktopDir = ws.SpecialFolders("Desktop")
>> "%TMPVBS%" echo targetVbs = "%TARGET%"
>> "%TMPVBS%" echo workDir = "%SCRIPT_DIR%"
>> "%TMPVBS%" echo For Each folder In Array(startupDir, desktopDir)
>> "%TMPVBS%" echo     Set s = ws.CreateShortcut(folder ^& "\SignalPulse.lnk")
>> "%TMPVBS%" echo     s.TargetPath = "wscript.exe"
>> "%TMPVBS%" echo     s.Arguments = Chr(34) ^& targetVbs ^& Chr(34)
>> "%TMPVBS%" echo     s.WorkingDirectory = workDir
>> "%TMPVBS%" echo     s.Description = "SignalPulse Sentinel Agent (Silent)"
>> "%TMPVBS%" echo     s.Save
>> "%TMPVBS%" echo Next

cscript //nologo "%TMPVBS%"
set "SC_ERR=%errorlevel%"
del "%TMPVBS%" >nul 2>nul

if %SC_ERR% neq 0 (
    echo ERROR: Could not create shortcuts.
    pause
    exit /b 1
)

echo Done! Created:
echo   1. Desktop shortcut: SignalPulse (runs silently, opens browser when ready)
echo   2. Startup shortcut: auto-starts silently every time Windows boots
echo.
echo Starting SignalPulse silently now (browser will open automatically in a few seconds)...
start "" wscript.exe "%TARGET%"
timeout /t 3 >nul
