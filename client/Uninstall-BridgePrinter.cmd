@echo off
REM Double-click launcher: removes the bridge IPP printer(s) from this PC.
setlocal
set "DIR=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Start-Process powershell.exe -Verb RunAs -WorkingDirectory $env:DIR -ArgumentList '-NoProfile -ExecutionPolicy Bypass -NoExit -File .\Install-BridgePrinter.ps1 -Uninstall'"
endlocal
