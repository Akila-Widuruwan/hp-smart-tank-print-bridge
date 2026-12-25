# Post-install configuration for the Print Bridge desktop installer.
# Runs elevated from Inno Setup. Safe to run repeatedly (upgrades).
param(
    [string]$InstallDir = $PSScriptRoot,
    [string]$WorkDir = "C:\ProgramData\PrintRelay"
)

$ErrorActionPreference = "SilentlyContinue"
$ProgressPreference = "SilentlyContinue"

# 1. Disable legacy script-based scheduled tasks so they never steal TCP 631/9100.
Get-Process -Name "PrintBridge" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
foreach ($task in @("AirPrintBridge", "PrintRelay")) {
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
        Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Out-Null
    }
}
Start-Sleep -Seconds 1

# Stop leftover python processes from the legacy scripts that still hold ports
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | ForEach-Object {
    if ($_.CommandLine -and ($_.CommandLine -match "airprint\.py" -or $_.CommandLine -match "relay\.py")) {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

# 2. Work directory with write access for all local users (logs + config)
New-Item -ItemType Directory -Path $WorkDir -Force | Out-Null
# S-1-5-32-545 = BUILTIN\Users (language-independent SID)
& icacls.exe $WorkDir /grant "*S-1-5-32-545:(OI)(CI)M" /T | Out-Null

# 3. Firewall rules (Private network profile, same as before)
$rules = @(
    @{ Name = "PrintBridge App (TCP 631)";   Protocol = "TCP"; Port = 631  },
    @{ Name = "PrintBridge App (UDP 5353)";  Protocol = "UDP"; Port = 5353 },
    @{ Name = "PrintBridge App (TCP 9100)";  Protocol = "TCP"; Port = 9100 }
)
foreach ($r in $rules) {
    if (-not (Get-NetFirewallRule -DisplayName $r.Name -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName $r.Name -Direction Inbound -Protocol $r.Protocol `
            -LocalPort $r.Port -Action Allow -Profile Private | Out-Null
    } else {
        Enable-NetFirewallRule -DisplayName $r.Name -ErrorAction SilentlyContinue
    }
}

# 4. Best-effort pass-through queue for the raw TCP 9100 relay (not needed for IPP)
$cfgPath = Join-Path $WorkDir "config.json"
$printerName = "HP Smart Tank 520_540 series"
if (Test-Path $cfgPath) {
    try { $printerName = (Get-Content $cfgPath -Raw | ConvertFrom-Json).printer_name } catch {}
}
if ($printerName -and -not (Get-Printer -Name "PrintRelay (Raw)" -ErrorAction SilentlyContinue)) {
    $real = Get-Printer -Name $printerName -ErrorAction SilentlyContinue
    if ($real -and (Get-PrinterDriver -Name "Generic / Text Only" -ErrorAction SilentlyContinue)) {
        Add-Printer -Name "PrintRelay (Raw)" -DriverName "Generic / Text Only" -PortName $real.PortName -ErrorAction SilentlyContinue | Out-Null
    }
}
