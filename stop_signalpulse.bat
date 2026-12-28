@echo off
title Stop SignalPulse
echo Stopping SignalPulse on port 8080...
powershell -NoProfile -Command "$conns = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue; if ($conns) { $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique; foreach ($p in $pids) { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue; Write-Host ('Stopped SignalPulse (PID ' + $p + ')') } } else { Write-Host 'SignalPulse is not currently running.' }"
timeout /t 2 >nul
