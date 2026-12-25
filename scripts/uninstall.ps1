#Requires -Version 5.1
<#
.SYNOPSIS
    Uninstalls the HP Smart Tank Print Bridge.

.DESCRIPTION
    Stops and removes the scheduled tasks, deletes the firewall rules, stops
    the listening processes and - when -RemoveFiles is given - deletes the
    install directory (scripts, config and logs).

.PARAMETER InstallDir
    Working directory used during installation.

.PARAMETER RawQueueName
    Name of the pass-through queue created for the raw relay.

.PARAMETER RemoveRawQueue
    Also delete the pass-through print queue.

.PARAMETER RemoveFiles
    Also delete the install directory (C:\ProgramData\PrintRelay by default).

.EXAMPLE
    .\uninstall.ps1

.EXAMPLE
    .\uninstall.ps1 -RemoveRawQueue -RemoveFiles
#>
[CmdletBinding()]
param(
    [string]$InstallDir   = "C:\ProgramData\PrintRelay",
    [string]$RawQueueName = "PrintRelay (Raw)",
    [switch]$RemoveRawQueue,
    [switch]$RemoveFiles
)

$ErrorActionPreference = "Stop"

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    throw "This script must be run from an elevated PowerShell window (Run as administrator)."
}

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message)   { Write-Host "    $Message" -ForegroundColor Green }

Write-Step "Stopping and removing scheduled tasks"
foreach ($task in @("AirPrintBridge", "PrintRelay")) {
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $task -Confirm:$false
        Write-Ok "Removed task $task"
    } else {
        Write-Ok "Task $task not present"
    }
}

Write-Step "Stopping listening processes"
foreach ($port in @(631, 9100)) {
    $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($conn) {
        $conn | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
        Write-Ok "Stopped process on port $port"
    }
}

Write-Step "Removing firewall rules"
foreach ($name in @("PrintBridge (TCP 631)", "PrintBridge (mDNS 5353)", "PrintBridge (TCP 9100)",
                    "AirPrint Bridge (TCP 631)", "AirPrint Bridge (mDNS 5353)", "Print Relay (TCP 9100)")) {
    $rule = Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
    if ($rule) {
        $rule | Remove-NetFirewallRule
        Write-Ok "Removed rule $name"
    }
}

if ($RemoveRawQueue) {
    Write-Step "Removing pass-through queue '$RawQueueName'"
    if (Get-Printer -Name $RawQueueName -ErrorAction SilentlyContinue) {
        Remove-Printer -Name $RawQueueName
        Write-Ok "Removed queue $RawQueueName"
    } else {
        Write-Ok "Queue $RawQueueName not present"
    }
}

if ($RemoveFiles) {
    Write-Step "Removing install directory $InstallDir"
    if (Test-Path $InstallDir) {
        Remove-Item -Path $InstallDir -Recurse -Force
        Write-Ok "Deleted $InstallDir"
    } else {
        Write-Ok "$InstallDir not present"
    }
}

Write-Host ""
Write-Host "Uninstall complete." -ForegroundColor Green
if (-not $RemoveFiles) {
    Write-Host "Install files were kept at $InstallDir (use -RemoveFiles to delete them)." -ForegroundColor Gray
}
