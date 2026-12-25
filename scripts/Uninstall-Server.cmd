@echo off
REM Double-click launcher: removes the bridge services from the MAIN PC.
setlocal
set "DIR=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Start-Process powershell.exe -Verb RunAs -WorkingDirectory $env:DIR -ArgumentList '-NoProfile -ExecutionPolicy Bypass -NoExit -File .\uninstall.ps1'"
endlocal
