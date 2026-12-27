# HP Smart Tank Print Bridge

[![CI](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/Akila-Widuruwan/hp-smart-tank-print-bridge)](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/server-Windows%2010%20%7C%2011-blue)](#requirements)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

Turn a Windows PC with a **USB-only printer** into a wireless print server for
**iPhone, iPad, Android and other Windows PCs** — no extra hardware, no cloud,
no printer sharing, no credentials, and **no driver installation on client PCs**.

The project was built for the **HP Smart Tank 520/540 series** (USB-only model
without Wi-Fi or AirPrint), but the design is generic: any printer that is
installed as a Windows print queue can be exposed through it.

> **Download the latest version** (no Python needed):
> - 🖥️ **Main PC (USB printer attached):** [**`PrintBridge-Setup-1.2.1.exe`**](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/download/v1.2.1/PrintBridge-Setup-1.2.1.exe) — run the wizard, done. Tray icon, auto-start at logon, firewall rules and Duplex Helper included.
> - 💻 **Second Windows PC / laptop:** [**`Windows-Client-Setup.zip`**](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/download/v1.2.1/Windows-Client-Setup.zip) — extract and run `Install-BridgePrinter.cmd` (no driver install needed).
> - 📱 **Android phone (Duplex Helper APK):** [**`Duplex-Helper-Android-v1.0.0.apk`**](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/download/android-v1.0.0/Duplex-Helper-Android-v1.0.0.apk) — pick a PDF/photos on your phone and print duplex in two taps via **Mopria** or **directly to the bridge** (no plugin needed).
> - Or download the [**script zip**](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/download/v1.2.1/hp-smart-tank-print-bridge-v1.2.1.zip) if you prefer running from Python.

### Supported clients at a glance

| Client | How it prints | Setup on client | Status |
|---|---|---|---|
| **Windows 10 / 11 PC** | IPP → PDF → GDI (`Microsoft IPP Class Driver` inbox driver) | Run one script — auto-discovers bridge, no manual driver install | Verified on Windows 11 |
| **iPhone / iPad** | AirPrint (Bonjour mDNS + IPP) | Automatic via Bonjour; pick printer in Share → Print | Verified |
| **Android** (Default Print Service) | IPP Everywhere / Mopria-style IPP + PDF | Built-in Default Print Service; turn off HP plugin | Verified (Samsung, One UI) |
| **Linux / legacy tools** | Raw TCP 9100 relay | Standard TCP socket port (needs matching driver) | Verified |

---

## Table of contents

- [Why this exists](#why-this-exists)
- [Features](#features)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Quick start — main PC (server)](#quick-start--main-pc-server)
- [Quick start — second Windows PC (no driver install)](#quick-start--second-windows-pc-no-driver-install)
- [Configuration](#configuration)
- [Using it from your devices](#using-it-from-your-devices)
- [Duplex Helper (manual two-sided printing)](#duplex-helper-manual-two-sided-printing)
- [Repository layout](#repository-layout)
- [Logs and troubleshooting](#logs-and-troubleshooting)
- [Security notes](#security-notes)
- [Development](#development)
- [Limitations and roadmap](#limitations-and-roadmap)
- [License](#license)

---

## Why this exists

Many budget printers — including the **HP Smart Tank 520/540 series** — only have
a USB port. That makes them invisible to phones:

- iPhones only print to **AirPrint** printers (Bonjour + IPP on the network).
- Android's built-in print service speaks **IPP Everywhere / Mopria**.
- Windows printer sharing (SMB) fails on guest networks, requires credentials,
  and breaks completely when the client is a cloned image of the server
  (same account SID → "alternate user credentials are required").

This project solves all three by running the missing network services on the
PC that already has the printer plugged in.

## Features

| Feature | Details |
|---|---|
| **Zero-driver Windows client installer** | Finds the bridge on TCP 631 automatically (works even when mDNS/multicast is blocked), installs via inbox Microsoft IPP Class Driver, removes old raw-9100 duplicates on request, adds Duplex Helper to desktop |
| **AirPrint / IPP Everywhere server** | TCP 631, IPP 1.1 and 2.0, PDF jobs (`Print-Job`, `Validate-Job`, `Create-Job`, `Send-Document`, `Get-Job-Attributes`, `Get-Jobs`, `Cancel-Job`, `Close-Job`, `Identify-Printer`), honours `copies`, `monochrome` and landscape orientation |
| **Bonjour / mDNS responder** | Hand-rolled DNS-SD responder advertising `_ipp._tcp` **and** the `_universal._sub._ipp._tcp` AirPrint subtype with full TXT records — no Bonjour installation required |
| **iOS-compatible attribute set** | 80+ printer attributes including `urf-supported`, `media-col-*` collections, margins, tray, ink/marker levels, dates and mandatory-job attributes |
| **PDF → GDI printing** | Renders each PDF page with PyMuPDF at 300 dpi and prints it through the existing Windows queue with GDI — works with HP V4 drivers that reject raw data |
| **Raw print relay (TCP 9100)** | Optional JetDirect-style relay with a pass-through queue, for Windows/Linux clients that print to `ip:9100` |
| **Manual duplex helper** | Single-file offline HTML tool (Edge/Chrome) that splits a PDF into reversed odd/even page sets for correct manual two-sided printing |
| **Boot-time services** | Two scheduled tasks (SYSTEM, at startup) with automatic restart; firewall rules limited to the Private profile |
| **Zero configuration** | One PowerShell installer, `config.json` for customisation, logs in the install directory |

## How it works

```mermaid
flowchart LR
    subgraph Clients
        IPHONE[iPhone / iPad<br/>AirPrint]
        ANDROID[Android<br/>Default Print Service]
        WINPC[Second Windows PC<br/>Microsoft IPP Class Driver]
        LEGACY[Linux / legacy<br/>raw TCP 9100]
    end

    subgraph PC["Main Windows PC (print server)"]
        MDNS[mDNS responder<br/>UDP 5353]
        IPP[IPP server<br/>TCP 631]
        RENDER[PyMuPDF + GDI<br/>PDF to pages]
        RELAY[Raw relay<br/>TCP 9100]
        RAWQ[PrintRelay Raw queue<br/>Generic / Text Only]
        HPQ[HP Smart Tank queue<br/>USB001]
    end

    PRINTER[(USB printer)]

    IPHONE -- mDNS query --> MDNS
    ANDROID -- mDNS query --> MDNS
    IPHONE -- IPP / PDF --> IPP
    ANDROID -- IPP / PDF --> IPP
    WINPC -- IPP / PDF (TCP 631) --> IPP
    IPP --> RENDER --> HPQ
    LEGACY -- raw bytes --> RELAY --> RAWQ --> HPQ
    HPQ --> PRINTER
```

1. The PC advertises **"HP Smart Tank 520 (AKIZZZ)"** over mDNS (`_ipp._tcp` +
   AirPrint subtype) and answers IPP on TCP 631.
2. Phones discover the printer via Bonjour/mDNS; Windows clients use the
   auto-discovery installer (TCP 631 probe) and Windows' built-in
   **Microsoft IPP Class Driver** — Windows renders PDF and sends it over IPP.
3. Clients submit PDF (`Print-Job`, or `Create-Job` + `Send-Document`); the
   bridge renders every page with PyMuPDF and prints it via GDI through the
   existing HP queue (so HP V4 driver quirks never apply).
4. The raw relay is an optional independent path on port 9100.

More detail: [`docs/architecture.md`](docs/architecture.md).

## Requirements

- **Windows 10 / 11** (x64) with the printer installed and working locally.
- **Python 3.10+** (tested on 3.13).
- Python packages: `pymupdf`, `pillow`, `pywin32` (installed by the installer).
- The PC and the phones must be on the **same Wi-Fi/LAN**, and the network
  profile must be **Private** (Windows blocks inbound sharing on Public networks).
- Administrator rights for the installer.

## Quick start — main PC (server)

### Option A — `.exe` installer (recommended, no Python needed)

1. Download [**`PrintBridge-Setup-1.2.1.exe`**](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/download/v1.2.1/PrintBridge-Setup-1.2.1.exe).
2. Run it and keep the default options (**Start Print Bridge automatically when I sign in to Windows** is on by default).
3. The app sits in the system tray and starts every time you log in — both the AirPrint/IPP server and the TCP 9100 relay run inside `PrintBridge.exe`.
4. Use the tray menu for **Duplex Helper**, **Logs folder**, **Restart** or **Quit**. Uninstall from Windows *Settings → Apps* (cleans firewall rules and startup automatically).

### Option B — Python script installer

1. Download the [**full release zip**](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/download/v1.2.1/hp-smart-tank-print-bridge-v1.2.1.zip) (or clone this repository; requires Python 3.10+).
2. Extract it, open `scripts`, and double-click **`Install-Server.cmd`** (accept the UAC prompt).
   - From PowerShell instead: `.\scripts\install.ps1 -PrinterName "HP Smart Tank 520_540 series" -ServiceName "HP Smart Tank 520"`.

Or from a git clone:

```powershell
git clone https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge.git
cd hp-smart-tank-print-bridge
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\install.ps1 -PrinterName "HP Smart Tank 520_540 series" -ServiceName "HP Smart Tank 520"
```

The installer:

1. Installs `pymupdf`, `pillow` and `pywin32` for your Python.
2. Copies `airprint.py` and `relay.py` to `C:\ProgramData\PrintRelay` and writes
   `config.json`.
3. Creates the pass-through queue **PrintRelay (Raw)** on the printer's port
   (needed only by the raw relay).
4. Adds inbound firewall rules for **TCP 631**, **UDP 5353** and **TCP 9100**
   on the Private profile only.
5. Registers two boot-time scheduled tasks (`AirPrintBridge`, `PrintRelay`) that
   run as SYSTEM and start the services.
6. Verifies both listeners and prints the addresses to use on your devices.

**Uninstall**

```powershell
.\scripts\uninstall.ps1                    # stop services, remove tasks + firewall rules
.\scripts\uninstall.ps1 -RemoveRawQueue -RemoveFiles   # also delete the queue and install dir
```
(Or double-click `Uninstall-Server.cmd`.)

## Quick start — second Windows PC (no driver install)

No HP driver, no "Add Printer" wizard, no TCP port setup and no password prompt:

1. On the second PC, download
   [**Windows-Client-Setup.zip**](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/download/v1.2.1/Windows-Client-Setup.zip)
   (or copy `client/` + `tools/duplex-helper.html` from the repo onto it via USB or network).
2. Extract the zip and double-click **`Install-BridgePrinter.cmd`** (accept UAC).
3. The script finds the bridge on the network automatically (~3 seconds),
   installs **`HP Smart Tank 520 (...)`** with Windows' built-in
   **Microsoft IPP Class Driver**, optionally removes any old TCP 9100 printer
   entries pointing to the bridge PC, and places a **Duplex Helper** shortcut on
   the desktop.

Optional parameters (run `Install-BridgePrinter.ps1` from an elevated PowerShell):

| Command | Effect |
|---|---|
| `.\Install-BridgePrinter.ps1 -BridgeHost 192.168.8.160 -TestPage` | Skip discovery, install against a fixed IP and print a test page |
| `.\Install-BridgePrinter.ps1 -PrinterName "Office Tank" -RemoveLegacyRaw` | Custom local name; remove old TCP 9100 printers without asking |
| `.\Install-BridgePrinter.ps1 -Uninstall` | Remove bridge IPP printers from this PC (asks for confirmation) |

To remove only the client printer, double-click `Uninstall-BridgePrinter.cmd`.
Tested on Windows 11: `Add-Printer -IppURL` uses `Microsoft IPP Class Driver`
inbox, and Windows sends PDF directly to the bridge (`job COMPLETED`).

## Configuration

Settings live in `C:\ProgramData\PrintRelay\config.json` (written by the
installer). Every key can also be overridden with an environment variable.

| Key | Environment variable | Default | Description |
|---|---|---|---|
| `printer_name` | `PRINTBRIDGE_PRINTER` | `HP Smart Tank 520_540 series` | Windows print queue that is attached over USB |
| `service_name` | `PRINTBRIDGE_NAME` | `HP Smart Tank 520 (AKIZZZ)` | Name shown in the AirPrint / Android printer picker |
| `host_name` | `PRINTBRIDGE_HOST` | `akizzz-airprint.local.` | mDNS host name (must end with `.local.`) |
| `uuid` | `PRINTBRIDGE_UUID` | fixed UUID | `UUID=` value in the TXT record |
| `print_dpi` | `PRINTBRIDGE_DPI` | `300` | Rasterisation resolution for PDF pages |
| `raw_printer` | `PRINTBRIDGE_RAW_PRINTER` | `PrintRelay (Raw)` | Queue used by the raw relay |
| `raw_port` | `PRINTBRIDGE_RAW_PORT` | `9100` | Raw relay listening port |

After editing `config.json`, restart the tasks:

```powershell
Restart-ScheduledTask -TaskName AirPrintBridge
Restart-ScheduledTask -TaskName PrintRelay
```

## Using it from your devices

### iPhone / iPad (AirPrint)

1. Connect to the same Wi-Fi as the PC.
2. Open a photo, web page or document → **Share → Print**.
3. Tap **Printer** → **HP Smart Tank 520 (AKIZZZ)** → **Print**.

### Android

1. Connect to the same Wi-Fi as the PC.
2. Turn **off HP Print Service Plugin** (and Mopria) in Printing settings and keep
   **Default Print Service** enabled — otherwise the HP plugin's duplicate entry
   hides the working one and shows "This printer isn't available right now".
3. **HP Smart Tank 520 (AKIZZZ)** appears in the printer list (verified on a
   Samsung phone, printing both photos and documents via `wPrintAndroid`).
4. Print from any app via **Share → Print** (or ⋮ → Print).

See [Troubleshooting §7](docs/troubleshooting.md#7-android-lists-the-printer-but-says-this-printer-isnt-available-right-now)
for exact Samsung One UI menu paths. The HP Smart app does not use IPP printers;
it only finds HP printers that are on the network themselves.

### Linux / legacy clients (raw TCP 9100 relay)

- **Linux CUPS:** `lpadmin -p tank -E -v socket://192.168.x.x:9100 -m everywhere`.
- **Windows without IPP (older builds):** you can still use the TCP 9100 relay
  with a compatible driver, but prefer the zero-driver IPP installer above.

## Duplex Helper (manual two-sided printing)

The HP Smart Tank 520/540 has no automatic duplexer. Printing odd pages, flipping
the stack and printing even pages normally produces sheets in reverse order
(`2,1` instead of `1,2`).

[`tools/duplex-helper.html`](tools/duplex-helper.html) is a self-contained,
offline web app (opens in Edge/Chrome, nothing is uploaded) that takes a PDF and
outputs two files:

- `<name>_1_odd.pdf` — odd pages in reverse order (5, 3, 1)
- `<name>_2_even.pdf` — even pages in reverse order (6, 4, 2), with a leading
  blank when the page count is odd

Print file 1, flip the whole stack once, print file 2 — the stack comes out in
1-2-3 order with no per-sheet flipping.

### Duplex Helper for Android (APK)

Don't want to move PDFs to a PC first? The companion Android app (**Android 10+**) does the
same splitting **on your phone** and prints **directly from the app**:

- **Attach media easily:** pick a PDF from Files, select multiple photos from Gallery (combined
  into an A4 PDF automatically, EXIF orientation respected), or use **Share → Duplex Helper**
  from WhatsApp / Files / Gallery.
- **Two ways to print from inside the app:**
  1. **Mopria / Plugin (default):** opens Android's native print dialog via `PrintManager` with
     the prepared PDF already loaded — works with **Mopria Print Service**, **HP Print Service
     Plugin**, and **Samsung Default Print Service**.
  2. **Direct Wi-Fi (No plugin):** built-in IPP client sends the job straight to this PC bridge
     on TCP 631. Tap **Find** to auto-discover the PC on your Wi-Fi; optional black-and-white toggle.
- **Extra conveniences:** Save split PDFs to `Downloads/Duplex Helper/`, Share them to other apps,
  step-by-step flip instructions with progress banners.

**Install on Samsung (One UI):**
1. Download [**`Duplex-Helper-Android-v1.0.0.apk`**](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/download/android-v1.0.0/Duplex-Helper-Android-v1.0.0.apk) in your phone's browser (or copy it via USB).
2. Tap the APK in **My Files / Downloads**. When prompted, tap **Settings → Allow from this source** for Chrome/My Files, then tap **Install**.
3. In the app, tap **Print plugin setup → Open Print Settings** (or **Get Mopria**) to enable **Mopria Print Service** and disable **Default Print Service** if you use Mopria.

See [`android/README.md`](android/README.md) for architecture details, screenshots, and how to
build the APK from source without Gradle.

## Repository layout

```
.
├── src/
│   ├── airprint.py                  # IPP + mDNS server (TCP 631 / UDP 5353)
│   └── relay.py                     # Raw print relay (TCP 9100)
├── app/
│   └── printbridge_app.py           # Tray app combining both services (PyInstaller entry)
├── packaging/                       # PyInstaller spec + Inno Setup wizard script
├── scripts/
│   ├── install.ps1                  # Server installer (deps, files, firewall, tasks)
│   ├── uninstall.ps1                # Clean server removal
│   └── *.cmd                        # Self-elevating double-click wrappers
├── client/
│   ├── Install-BridgePrinter.ps1    # Zero-driver client setup (auto-discovery + Add-Printer -IppURL)
│   └── *.cmd                        # Double-click install / uninstall launchers
├── tools/
│   └── duplex-helper.html           # Offline manual-duplex PDF splitter
├── android/                         # Native Android Duplex Helper APK (Java + pdf-lib WebView, Gradle-free build)
│   ├── app/src/main/                # AndroidManifest, Java sources, mobile HTML/JS assets
│   ├── build_apk.py                 # Builds + signs APK using aapt2/javac/d8/zipalign/apksigner
│   └── README.md                    # Android setup, build and signing notes
├── tests/                           # IPP codec, mDNS and job-option unit tests
├── docs/
│   ├── architecture.md              # Protocol flow and design details
│   └── troubleshooting.md           # Symptoms and fixes collected during development
├── .github/workflows/               # CI (Linux + Windows) and tag release workflow
├── config.example.json
├── CHANGELOG.md
├── SECURITY.md
├── CONTRIBUTING.md
└── LICENSE
```

## Logs and troubleshooting

| Log | Location |
|---|---|
| AirPrint bridge | `C:\ProgramData\PrintRelay\airprint.log` |
| Raw relay | `C:\ProgramData\PrintRelay\relay.log` |
| Windows print service | Event Viewer → Applications and Services → Microsoft → Windows → PrintService |

Common symptoms and their fixes are documented in
[`docs/troubleshooting.md`](docs/troubleshooting.md), including:

- printer not appearing in the iPhone list (AirPrint subtype record),
- iPhone stuck on "waiting" / never sending a job (IPP `1setOf` encoding),
- HP V4 driver rejecting raw data (GDI rendering instead),
- SMB printer sharing failing with cloned Windows images.

## Security notes

- **No authentication by design.** The IPP server and the raw relay accept jobs
  from any device on the local network. This is intended for a trusted home LAN.
- Firewall rules are scoped to the **Private** profile only; do **not** expose
  ports 631, 5353 or 9100 to the internet.
- The raw relay prints any bytes it receives — only the printer driver processes
  them, but any LAN device can send a job.
- The PC must be powered on (services start at boot, before login).

See [`SECURITY.md`](SECURITY.md) for the full policy.

## Development

```powershell
# unit tests (any OS)
python -m unittest discover -s tests -v

# syntax check
python -m py_compile src/airprint.py src/relay.py
```

The bridge is pure Python standard library except for:
`pymupdf` (PDF rendering), `pillow` + `pywin32` (GDI printing).

To run manually for debugging:

```powershell
python .\src\airprint.py      # IPP + mDNS server (Ctrl+C to stop)
python .\src\relay.py         # raw relay
```

## Limitations and roadmap

- Jobs are rendered as PDF; `image/urf` is advertised for AirPrint discovery but
  not decoded (iOS, Android Default Print Service and Windows IPP all send PDF).
- A4 / Letter / Legal media sizes are advertised; pages are fitted and centred
  onto the printer's printable area.
- One-sided printing only (`sides-supported: one-sided`); use the Duplex Helper
  for manual two-sided printing.
- `copies` (1–99), monochrome mode and landscape orientation are supported;
  all pages are rasterised at `print_dpi` (default 300 dpi).
- Windows only (GDI printing path); a CUPS backend would be a natural port.

## License

[MIT](LICENSE) © 2026 Akila Widuruwan

*HP and Smart Tank are trademarks of HP Inc. This project is not affiliated with
or endorsed by HP.*
