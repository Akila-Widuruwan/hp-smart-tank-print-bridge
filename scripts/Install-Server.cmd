@echo off
REM Double-click launcher: installs the bridge on the MAIN PC (the one with USB printer).
setlocal
set "DIR=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Start-Process powershell.exe -Verb RunAs -WorkingDirectory $env:DIR -ArgumentList '-NoProfile -ExecutionPolicy Bypass -NoExit -File .\install.ps1'"
endlocal
