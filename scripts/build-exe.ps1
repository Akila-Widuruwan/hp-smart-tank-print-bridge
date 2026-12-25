#Requires -Version 5.1
<#
.SYNOPSIS
    Builds the self-contained PrintBridge.exe bundle and the Inno Setup installer.

.DESCRIPTION
    Produces dist-installer\PrintBridge-Setup-<version>.exe — a single installer
    that needs NO Python on the target PC and sets up auto-start at logon,
    firewall rules and the tray icon.

.PARAMETER SkipDeps
    Skip pip install of build dependencies (pyinstaller, pystray, pymupdf, pillow, pywin32).

.EXAMPLE
    .\scripts\build-exe.ps1
#>
[CmdletBinding()]
param([switch]$SkipDeps)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Push-Location $repo
try {
    if (-not $SkipDeps) {
        Write-Host "==> Installing build dependencies" -ForegroundColor Cyan
        python -m pip install --disable-pip-version-check pyinstaller pystray pymupdf pillow pywin32
        if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
    }

    Write-Host "==> Generating application icon" -ForegroundColor Cyan
    python -c "import sys, io; sys.path.insert(0, 'src'); import airprint; from PIL import Image; Image.open(io.BytesIO(airprint.ICON_PNG_128)).convert('RGBA').save('packaging/printbridge.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128)])"
    if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }

    Write-Host "==> Building PrintBridge.exe (PyInstaller)" -ForegroundColor Cyan
    python -m PyInstaller --noconfirm --distpath dist-exe --workpath build-exe packaging/printbridge.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

    & (Join-Path $repo "dist-exe\PrintBridge\PrintBridge.exe") --selftest
    if ($LASTEXITCODE -ne 0) { throw "Frozen app selftest failed" }

    $iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
    if (-not $iscc) {
        foreach ($p in @("$env:ProgramFiles(x86)\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
                         "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")) {
            if (Test-Path $p) { $iscc = $p; break }
        }
    }
    if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) not found. Install it from jrsoftware.org" }

    Write-Host "==> Compiling Inno Setup installer" -ForegroundColor Cyan
    # Remove stale installers from previous versions so wildcard uploads stay clean
    Get-ChildItem (Join-Path $repo "dist-installer\PrintBridge-Setup-*.exe") -ErrorAction SilentlyContinue | ForEach-Object {
        [System.IO.File]::Delete($_.FullName)
    }
    # Push into packaging/ so ISCC relative OutputDir / Source paths resolve consistently
    Push-Location (Join-Path $repo "packaging")
    try {
        & $iscc /Qp (Join-Path $repo "packaging\PrintBridge.iss")
        if ($LASTEXITCODE -ne 0) { throw "ISCC failed with exit code $LASTEXITCODE" }
    } finally { Pop-Location }

    Get-ChildItem (Join-Path $repo "dist-installer\*.exe") | ForEach-Object {
        Write-Host ("Built: {0} ({1:N1} MB)" -f $_.FullName, ($_.Length / 1MB)) -ForegroundColor Green
    }
} finally {
    Pop-Location
}
