@echo off
title Install SignalPulse Auto-Start
cd /d "%~dp0"
set "TARGET=%~dp0start_silent.vbs"
set "LINK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\SignalPulse.lnk"
set "DESK=%USERPROFILE%\Desktop\SignalPulse.lnk"

powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; foreach ($lnk in @('%LINK%', '%DESK%')) { $s = $ws.CreateShortcut($lnk); $s.TargetPath = 'wscript.exe'; $s.Arguments = '\"%TARGET%\"'; $s.WorkingDirectory = '%~dp0'; $s.Description = 'SignalPulse Sentinel Agent (Silent)'; $s.Save() }"

echo Done! Created:
echo   1. Desktop shortcut: SignalPulse (runs silently, opens browser)
echo   2. Startup shortcut: auto-starts silently every time Windows boots
echo.
echo Launching SignalPulse silently now...
wscript.exe "%TARGET%"
timeout /t 3 >nul
