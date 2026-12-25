#Requires -Version 5.1
<#
.SYNOPSIS
    Adds a print-bridge printer to a Windows PC with ZERO manual driver setup.

.DESCRIPTION
    Run on the SECOND PC (not the one with the USB printer attached).

    The script:
      1. Finds the bridge automatically on the Wi-Fi/LAN network by probing
         TCP 631 in parallel on physical network adapters (works even when
         multicast/Bonjour is blocked). Use -BridgeHost to skip.
      2. Verifies the bridge is reachable over IPP (TCP 631).
      3. Installs the printer with Windows' built-in "Microsoft IPP Class Driver"
         via Add-Printer -IppURL. No vendor driver download, no driver picker,
         no SMB share and no username/password prompt.
      4. Copies the Manual Duplex Helper to %LOCALAPPDATA%\PrintBridge and puts
         a shortcut on the desktop (useful for printers without auto-duplex).

.PARAMETER BridgeHost
    IP address or .local host name of the main PC. Auto-discovered when omitted.

.PARAMETER PrinterName
    Name shown in Windows' printer list. Defaults to the advertised printer name.

.PARAMETER TestPage
    Print a Windows test page after installation.

.PARAMETER NoDuplexHelper
    Skip installing the Manual Duplex Helper and its desktop shortcut.

.PARAMETER RemoveLegacyRaw
    Also remove old TCP 9100 raw-port printers that point to the bridge PC
    (e.g. printers named after the IP address such as "192.168.8.160").

.PARAMETER Uninstall
    Remove bridge IPP printers (by -PrinterName or interactively selected) instead
    of installing.

.EXAMPLE
    .\Install-BridgePrinter.ps1

.EXAMPLE
    .\Install-BridgePrinter.ps1 -BridgeHost 192.168.8.160 -TestPage
#>
[CmdletBinding()]
param(
    [string]$BridgeHost = "",
    [string]$PrinterName = "",
    [switch]$TestPage,
    [switch]$NoDuplexHelper,
    [switch]$RemoveLegacyRaw,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message)   { Write-Host "    $Message" -ForegroundColor Green }
function Write-Warn([string]$Message) { Write-Host "    $Message" -ForegroundColor Yellow }

# ---------------------------------------------------------------------------
# Automatic bridge discovery (parallel TCP 631 probe on physical network adapters)
# ---------------------------------------------------------------------------
function Find-BridgesOnNetwork {
    param([int]$TimeoutMs = 2200)

    Add-Type -AssemblyName System.Net.Http
    $subnets = @()
    $phys = Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq "Up" }
    foreach ($nic in $phys) {
        $addrs = Get-NetIPAddress -InterfaceIndex $nic.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -notlike "169.254.*" -and $_.PrefixLength -ge 16 }
        foreach ($a in $addrs) {
            $ip = $a.IPAddress
            $subnets += ($ip.Substring(0, $ip.LastIndexOf('.')) + ".")
        }
    }
    $subnets = @($subnets | Select-Object -Unique)

    $http = New-Object System.Net.Http.HttpClient
    $http.Timeout = [TimeSpan]::FromMilliseconds($TimeoutMs)
    $tasks = New-Object System.Collections.Generic.List[object]
    try {
        foreach ($s in $subnets) {
            1..254 | ForEach-Object {
                $ip = "$s$_"
                $tasks.Add([PSCustomObject]@{ IP = $ip; Task = $http.GetStringAsync("http://$ip`:631/") }) | Out-Null
            }
        }
        try { [System.Threading.Tasks.Task]::WaitAll($tasks.Task, ($TimeoutMs + 500)) | Out-Null } catch {}

        $results = New-Object System.Collections.Generic.List[object]
        foreach ($item in $tasks) {
            if (-not ($item.Task.IsCompleted -and -not $item.Task.IsFaulted -and -not $item.Task.IsCanceled)) { continue }
            try { $body = $item.Task.Result } catch { continue }
            if ($body -notmatch "AirPrint" -and $body -notmatch "IPP URI:") { continue }
            $ip = $item.IP
            $name = "HP Smart Tank (Print Bridge)"
            if ($body -match "Printer:\s*(.+)") { $name = $Matches[1].Trim() }
            $ippUrl = "http://{0}:631/ipp/print" -f $ip
            if ($body -match "IPP URI:\s*(\S+)") { $ippUrl = $Matches[1].Trim() }
            $uri = [System.Uri]$ippUrl
            $results.Add([PSCustomObject]@{
                Instance = ""
                Name     = $name
                IP       = $ip
                Port     = $(if ($uri.Port -gt 0) { $uri.Port } else { 631 })
                Rp       = $uri.AbsolutePath.TrimStart('/')
                IpUrl    = $ippUrl
            }) | Out-Null
        }
        return $results
    } finally {
        $http.Dispose()
    }
}

function Resolve-BridgeFromHost([string]$HostNameOrIp) {
    $ip = $HostNameOrIp
    if ($HostNameOrIp -notmatch '^\d{1,3}(\.\d{1,3}){3}$') {
        $r = Resolve-DnsName -Name $HostNameOrIp -Type A -ErrorAction Stop | Select-Object -First 1
        if (-not $r) { throw "Could not resolve $HostNameOrIp" }
        $ip = $r.IPAddress
    }
    return [PSCustomObject]@{
        Instance = ""
        Name     = "HP Smart Tank Print Bridge"
        IP       = $ip
        Port     = 631
        Rp       = "ipp/print"
        IpUrl    = ("http://{0}:631/ipp/print" -f $ip)
    }
}

# ---------------------------------------------------------------------------
# Uninstall mode
# ---------------------------------------------------------------------------
if ($Uninstall) {
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $isAdmin) { throw "Run this script as administrator to remove printers." }
    $candidates = Get-Printer | Where-Object { $_.DriverName -eq "Microsoft IPP Class Driver" }
    if ($PrinterName) { $candidates = $candidates | Where-Object { $_.Name -eq $PrinterName } }
    if (-not $candidates) { Write-Warn "No matching IPP bridge printers found."; return }
    if (-not $PrinterName) {
        Write-Host ("About to remove: " + (($candidates | ForEach-Object Name) -join ", ")) -ForegroundColor Yellow
        $ans = Read-Host "Continue? [y/N]"
        if ($ans -notmatch '^(y|yes)$') { Write-Host "Cancelled."; return }
    }
    foreach ($p in $candidates) {
        Remove-Printer -Name $p.Name
        Write-Ok "Removed printer '$($p.Name)'"
    }
    return
}

# ---------------------------------------------------------------------------
# 1. Find the bridge
# ---------------------------------------------------------------------------
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    throw "Administrator rights are required to install a printer. Run Install-BridgePrinter.cmd (it self-elevates)."
}

Write-Step "Looking for the print bridge on this network"
if ($BridgeHost) {
    $bridge = Resolve-BridgeFromHost $BridgeHost
} else {
    $found = @(Find-BridgesOnNetwork -TimeoutMs 3000)
    # Prefer bridges advertising PDF (IPP Everywhere / this bridge) over other devices
    $candidates = @($found)
    if ($candidates.Count -eq 0) {
        throw ("No print bridge was found on TCP 631. Make sure this PC is on the same Wi-Fi as the main PC, " +
               "or pass -BridgeHost <main-PC-IP> (e.g. -BridgeHost 192.168.8.160).")
    }
    if ($candidates.Count -eq 1) {
        $bridge = $candidates[0]
    } else {
        Write-Host "Found multiple IPP printers on the network:"
        for ($i = 0; $i -lt $candidates.Count; $i++) {
            Write-Host ("  [{0}] {1}  ({2})" -f ($i + 1), $candidates[$i].Name, $candidates[$i].IP)
        }
        $sel = Read-Host ("Select a printer [1-{0}] (default 1)" -f $candidates.Count)
        $idx = 1
        if ([int]::TryParse($sel, [ref]$idx)) {
            if ($idx -lt 1 -or $idx -gt $candidates.Count) { $idx = 1 }
        } else { $idx = 1 }
        $bridge = $candidates[$idx - 1]
    }
}
Write-Ok ("Bridge: {0} ({1}) at {2}" -f $bridge.Name, $bridge.Instance, $bridge.IpUrl)

# ---------------------------------------------------------------------------
# 2. Verify reachability
# ---------------------------------------------------------------------------
Write-Step "Checking that the bridge answers IPP"
try {
    $resp = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 -Uri ("http://{0}:{1}/" -f $bridge.IP, $bridge.Port)
    if ($resp.StatusCode -ne 200) { throw "HTTP $($resp.StatusCode)" }
} catch {
    throw ("The bridge at {0}:{1} did not answer HTTP: {2}. On the main PC, check that the AirPrintBridge " +
           "task is running and the network profile is Private.") -f $bridge.IP, $bridge.Port, $_.Exception.Message
}
Write-Ok "Bridge responded"

# ---------------------------------------------------------------------------
# 3. Install printer using the inbox Microsoft IPP Class Driver
# ---------------------------------------------------------------------------
if (-not $PrinterName) { $PrinterName = $bridge.Name }
Write-Step ("Installing printer '{0}' (Microsoft IPP Class Driver - no vendor driver needed)" -f $PrinterName)

$existing = Get-Printer -Name $PrinterName -ErrorAction SilentlyContinue
if ($existing) {
    Remove-Printer -Name $PrinterName -ErrorAction Stop
    Write-Ok "Removed previous printer with the same name"
}

Add-Printer -IppURL $bridge.IpUrl -Name $PrinterName -ErrorAction Stop
Start-Sleep -Seconds 2
$installed = Get-Printer -Name $PrinterName -ErrorAction Stop
Write-Ok ("Installed: Name='{0}', Driver='{1}', Status={2}" -f $installed.Name, $installed.DriverName, $installed.PrinterStatus)

# ---------------------------------------------------------------------------
# 4. Optional cleanup of legacy raw 9100 printers for the same bridge PC
# ---------------------------------------------------------------------------
$rawPrinters = Get-Printer | Where-Object {
    $pr = $_
    try {
        $port = Get-PrinterPort -Name $pr.PortName -ErrorAction Stop
        $port.PortNumber -eq 9100 -and $port.PrinterHostAddress -eq $bridge.IP
    } catch { $false }
}
if ($rawPrinters) {
    $doRemove = [bool]$RemoveLegacyRaw
    if (-not $doRemove) {
        $ans = Read-Host ("Found old TCP 9100 printer(s) pointing to {0}: {1}. Remove them? [y/N]" -f `
            $bridge.IP, (($rawPrinters | ForEach-Object Name) -join ", "))
        $doRemove = ($ans -match '^(y|yes)$')
    }
    if ($doRemove) {
        foreach ($p in $rawPrinters) {
            Remove-Printer -Name $p.Name -ErrorAction SilentlyContinue
            Write-Ok "Removed legacy printer '$($p.Name)'"
        }
    }
}

# ---------------------------------------------------------------------------
# 5. Manual Duplex Helper (optional, for printers without automatic duplex)
# ---------------------------------------------------------------------------
if (-not $NoDuplexHelper) {
    $helperSrc = @(
        (Join-Path $PSScriptRoot "duplex-helper.html"),
        (Join-Path $PSScriptRoot "..\tools\duplex-helper.html")
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1

    if ($helperSrc) {
        $destDir = Join-Path $env:LOCALAPPDATA "PrintBridge"
        New-Item -ItemType Directory -Path $destDir -Force | Out-Null
        $destFile = Join-Path $destDir "Duplex Helper.html"
        Copy-Item $helperSrc $destFile -Force

        $desktop = [Environment]::GetFolderPath("Desktop")
        $lnkPath = Join-Path $desktop "Duplex Helper.lnk"
        $ws = New-Object -ComObject WScript.Shell
        $lnk = $ws.CreateShortcut($lnkPath)
        $lnk.TargetPath = $destFile
        $lnk.Description = "Manual duplex printing (even pages in 2,1 order)"
        $lnk.Save()
        Write-Ok "Duplex Helper installed on Desktop (for manual 2,1 double-sided printing)"
    } else {
        Write-Warn "duplex-helper.html not found next to script; skipping Duplex Helper."
    }
}

if ($TestPage) {
    Write-Step "Sending a Windows test page"
    $cim = Get-CimInstance Win32_Printer -Filter ("Name='" + ($PrinterName -replace "'", "''") + "'")
    $rc = (Invoke-CimMethod -InputObject $cim -MethodName PrintTestPage).ReturnValue
    if ($rc -eq 0) { Write-Ok "Test page queued" } else { Write-Warn "PrintTestPage returned $rc" }
}

Write-Host ""
Write-Host "All done! You can now print from any app (Edge, Chrome, Word, Photos...) to:" -ForegroundColor Green
Write-Host "  $PrinterName" -ForegroundColor Yellow
Write-Host "No HP driver was needed on this PC. Tip: keep the bridge PC on the same Wi-Fi." -ForegroundColor Gray
