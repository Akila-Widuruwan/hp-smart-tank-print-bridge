# Uninstall cleanup for Print Bridge (leaves user logs/config in ProgramData).
$ErrorActionPreference = "SilentlyContinue"

Get-Process -Name "PrintBridge" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 800

Get-NetFirewallRule -DisplayName "PrintBridge App*" -ErrorAction SilentlyContinue |
    Remove-NetFirewallRule -ErrorAction SilentlyContinue

# Remove HKCU Run key as well (in case uninstall runs before registry cleanup)
Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" `
    -Name "PrintBridge" -ErrorAction SilentlyContinue
