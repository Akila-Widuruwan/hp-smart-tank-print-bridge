@echo off
REM Double-click launcher: runs Install-BridgePrinter.ps1 with admin rights.
REM For optional flags (e.g. -BridgeHost 192.168.8.160 -TestPage), run
REM Install-BridgePrinter.ps1 from an elevated PowerShell prompt directly.
setlocal
set "DIR=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Start-Process powershell.exe -Verb RunAs -WorkingDirectory $env:DIR -ArgumentList '-NoProfile -ExecutionPolicy Bypass -NoExit -File .\Install-BridgePrinter.ps1'"
endlocal
