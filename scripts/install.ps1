#Requires -Version 5.1
<#
.SYNOPSIS
    Installs the HP Smart Tank Print Bridge on a Windows PC that has the
    printer attached over USB.

.DESCRIPTION
    Turns a Windows PC into a print server for a USB-only printer:

      * AirPrint / IPP Everywhere server on TCP 631 (iPhone, iPad, Android)
      * Bonjour / mDNS advertisement (_ipp._tcp + AirPrint subtype)
      * Raw print relay on TCP 9100 (Windows / Linux clients, no credentials)

    The script copies the Python scripts to the install directory, installs
    their pip dependencies, creates a pass-through queue for the raw relay,
    opens the firewall ports on the Private profile only and registers two
    scheduled tasks that start at boot as SYSTEM.

.PARAMETER PrinterName
    Name of the Windows print queue that is physically attached to this PC.

.PARAMETER ServiceName
    Name shown in the AirPrint / Android printer picker.

.PARAMETER HostName
    mDNS host name, must end with ".local.".

.PARAMETER InstallDir
    Working directory for the scripts, config and logs.

.PARAMETER RawQueueName
    Name of the pass-through queue used by the TCP 9100 relay.

.PARAMETER PythonExe
    Full path to python.exe. Defaults to the first python.exe on PATH.

.PARAMETER SkipDependencies
    Do not run pip install (dependencies are already installed).

.EXAMPLE
    .\install.ps1

.EXAMPLE
    .\install.ps1 -PrinterName "HP Smart Tank 520_540 series" -ServiceName "HP Smart Tank 520 (Office)"
#>
[CmdletBinding()]
param(
    [string]$PrinterName    = "HP Smart Tank 520_540 series",
    [string]$ServiceName    = "HP Smart Tank 520",
    [string]$HostName       = "printbridge.local.",
    [string]$InstallDir     = "C:\ProgramData\PrintRelay",
    [string]$RawQueueName   = "PrintRelay (Raw)",
    [string]$PythonExe      = "",
    [switch]$SkipDependencies
)

$ErrorActionPreference = "Stop"

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message)   { Write-Host "    $Message" -ForegroundColor Green }
function Write-Warn([string]$Message) { Write-Host "    $Message" -ForegroundColor Yellow }

# ---------------------------------------------------------------------------
# 0. Pre-flight checks
# ---------------------------------------------------------------------------
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    throw "This script must be run from an elevated PowerShell window (Run as administrator)."
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$srcDir   = Join-Path $repoRoot "src"
if (-not (Test-Path (Join-Path $srcDir "airprint.py"))) {
    throw "Source files not found under $srcDir. Run the script from the repository's scripts folder."
}

Write-Step "Checking prerequisites"
if (-not $PythonExe) {
    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "Python 3 was not found on PATH. Install Python 3.10+ or pass -PythonExe." }
    $PythonExe = $cmd.Source
}
if (-not (Test-Path $PythonExe)) { throw "Python executable not found: $PythonExe" }
Write-Ok "Python: $PythonExe"

if (-not (Get-Printer -Name $PrinterName -ErrorAction SilentlyContinue)) {
    Write-Warn "Printer '$PrinterName' is not installed on this PC. The bridge will start, but printing will fail until the queue exists."
}

# ---------------------------------------------------------------------------
# 1. Python dependencies
# ---------------------------------------------------------------------------
if (-not $SkipDependencies) {
    Write-Step "Installing Python dependencies (pymupdf, pillow, pywin32)"
    & $PythonExe -m pip install --disable-pip-version-check --quiet pymupdf pillow pywin32
    if ($LASTEXITCODE -ne 0) { throw "pip install failed with exit code $LASTEXITCODE" }
    Write-Ok "Dependencies installed"
} else {
    Write-Ok "Skipping pip install (-SkipDependencies)"
}

# ---------------------------------------------------------------------------
# 2. Copy scripts and write config.json
# ---------------------------------------------------------------------------
Write-Step "Installing files to $InstallDir"
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
Copy-Item (Join-Path $srcDir "airprint.py") (Join-Path $InstallDir "airprint.py") -Force
Copy-Item (Join-Path $srcDir "relay.py")    (Join-Path $InstallDir "relay.py")    -Force

$config = [ordered]@{
    printer_name = $PrinterName
    service_name = $ServiceName
    host_name    = $HostName
    uuid         = [guid]::NewGuid().ToString()
    print_dpi    = 300
    raw_printer  = $RawQueueName
    raw_port     = 9100
}
$configPath = Join-Path $InstallDir "config.json"
[IO.File]::WriteAllText($configPath, ($config | ConvertTo-Json -Depth 3), (New-Object System.Text.UTF8Encoding($false)))
Write-Ok "airprint.py, relay.py and config.json written"

# ---------------------------------------------------------------------------
# 3. Pass-through queue for the raw relay (same port as the real printer)
# ---------------------------------------------------------------------------
Write-Step "Preparing pass-through queue '$RawQueueName'"
$existingRaw = Get-Printer -Name $RawQueueName -ErrorAction SilentlyContinue
if ($existingRaw) {
    Write-Ok "Queue already exists"
} else {
    $realPrinter = Get-Printer -Name $PrinterName -ErrorAction SilentlyContinue
    $portName = if ($realPrinter) { $realPrinter.PortName } else { "USB001" }
    $driver = "Generic / Text Only"
    $drivers = Get-PrinterDriver | Select-Object -ExpandProperty Name
    if ($drivers -notcontains $driver) {
        Write-Warn "Driver '$driver' is not installed - skipping pass-through queue (raw relay will not print)."
    } else {
        Add-Printer -Name $RawQueueName -DriverName $driver -PortName $portName | Out-Null
        Write-Ok "Created '$RawQueueName' ($driver on $portName)"
    }
}

# ---------------------------------------------------------------------------
# 4. Firewall rules (Private profile only)
# ---------------------------------------------------------------------------
Write-Step "Configuring firewall rules (Private profile only)"
$rules = @(
    @{ Name = "PrintBridge (TCP 631)";    Protocol = "TCP"; Port = 631  },
    @{ Name = "PrintBridge (mDNS 5353)";  Protocol = "UDP"; Port = 5353 },
    @{ Name = "PrintBridge (TCP 9100)";   Protocol = "TCP"; Port = 9100 }
)
foreach ($r in $rules) {
    if (-not (Get-NetFirewallRule -DisplayName $r.Name -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName $r.Name -Direction Inbound -Protocol $r.Protocol `
            -LocalPort $r.Port -Action Allow -Profile Private | Out-Null
    }
    Write-Ok $r.Name
}

# ---------------------------------------------------------------------------
# 5. Scheduled tasks (boot-time, SYSTEM)
# ---------------------------------------------------------------------------
Write-Step "Registering scheduled tasks"
$principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$trigger   = New-ScheduledTaskTrigger -AtStartup
$settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
                -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
                -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -MultipleInstances IgnoreNew

foreach ($svc in @(
        @{ Task = "AirPrintBridge"; Script = "airprint.py" },
        @{ Task = "PrintRelay";     Script = "relay.py"    })) {
    $action = New-ScheduledTaskAction -Execute $PythonExe -Argument ('"' + (Join-Path $InstallDir $svc.Script) + '"') -WorkingDirectory $InstallDir
    Register-ScheduledTask -TaskName $svc.Task -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
    Write-Ok "Task $($svc.Task) -> $($svc.Script)"
}

# ---------------------------------------------------------------------------
# 6. Start and verify
# ---------------------------------------------------------------------------
Write-Step "Starting services"
Stop-ScheduledTask -TaskName "AirPrintBridge" -ErrorAction SilentlyContinue
Stop-ScheduledTask -TaskName "PrintRelay"     -ErrorAction SilentlyContinue
foreach ($port in @(631, 9100)) {
    $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($conn) { $conn | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue } }
}
Start-Sleep -Seconds 1
Start-ScheduledTask -TaskName "AirPrintBridge"
Start-ScheduledTask -TaskName "PrintRelay"
Start-Sleep -Seconds 5

$ippUp    = [bool](Get-NetTCPConnection -LocalPort 631  -State Listen -ErrorAction SilentlyContinue)
$rawUp    = [bool](Get-NetTCPConnection -LocalPort 9100 -State Listen -ErrorAction SilentlyContinue)
$wifiIp   = (Get-NetIPAddress -InterfaceAlias "Wi-Fi" -AddressFamily IPv4 -ErrorAction SilentlyContinue | Select-Object -First 1).IPAddress
if (-not $wifiIp) { $wifiIp = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' } | Select-Object -First 1).IPAddress }

Write-Host ""
Write-Host "Installation complete" -ForegroundColor Green
Write-Host "  AirPrint / IPP server : $(if ($ippUp) { 'listening on TCP 631' } else { 'NOT listening - check ' + (Join-Path $InstallDir 'airprint.log') })"
Write-Host "  Raw print relay       : $(if ($rawUp) { 'listening on TCP 9100' } else { 'NOT listening - check ' + (Join-Path $InstallDir 'relay.log') })"
Write-Host "  Printer name on phones: $ServiceName"
Write-Host "  IPP address           : ipp://${wifiIp}:631/ipp/print"
Write-Host "  Raw relay address     : ${wifiIp}:9100"
Write-Host ""
Write-Host "On iPhone/iPad: Share > Print > Printer > $ServiceName" -ForegroundColor Gray
Write-Host "On Android    : Settings > Printing > Default Print Service > $ServiceName" -ForegroundColor Gray
Write-Host "On Windows PC : run client\Install-BridgePrinter.cmd on the second PC (no driver install needed)" -ForegroundColor Gray
Write-Host "Make sure all devices are on the same Wi-Fi network." -ForegroundColor Gray

$publicProfiles = @(Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object NetworkCategory -eq "Public")
if ($publicProfiles.Count -gt 0) {
    Write-Warn ("Network profile is Public on: " + (($publicProfiles | ForEach-Object InterfaceAlias) -join ", ") +
                ". Firewall rules above allow Private only. Set Wi-Fi to Private (Set-NetConnectionProfile -InterfaceAlias 'Wi-Fi' -NetworkCategory Private) or clients will be blocked.")
}
