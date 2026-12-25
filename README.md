# HP Smart Tank Print Bridge

[![CI](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

Turn a Windows PC with a **USB-only printer** into a wireless print server for
**iPhone, iPad, Android, Windows and Linux** — no extra hardware, no cloud, no
printer sharing, no credentials.

The project was built for the **HP Smart Tank 520/540 series** (USB-only model
without Wi-Fi or AirPrint), but the design is generic: any printer that is
installed as a Windows print queue can be exposed through it.

---

## Table of contents

- [Why this exists](#why-this-exists)
- [Features](#features)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Installation](#installation)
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
| **AirPrint / IPP Everywhere server** | TCP 631, IPP 1.1 and 2.0, PDF jobs (`Print-Job`, `Validate-Job`, `Create-Job`, `Send-Document`, `Get-Job-Attributes`, `Get-Jobs`, `Cancel-Job`, `Close-Job`, `Identify-Printer`) |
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
        WIN[Windows / Linux<br/>raw TCP 9100]
    end

    subgraph PC["Windows PC (print server)"]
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
    IPP --> RENDER --> HPQ
    WIN -- raw bytes --> RELAY --> RAWQ --> HPQ
    HPQ --> PRINTER
```

1. The PC advertises **"HP Smart Tank 520 (AKIZZZ)"** over mDNS (`_ipp._tcp` +
   AirPrint subtype).
2. The phone discovers the printer, fetches capabilities
   (`Get-Printer-Attributes`) and submits a PDF (`Create-Job` + `Send-Document`,
   or `Print-Job`).
3. The bridge renders every page and prints it through the local HP queue.
4. The raw relay is an independent path for desktop clients (port 9100).

More detail: [`docs/architecture.md`](docs/architecture.md).

## Requirements

- **Windows 10 / 11** (x64) with the printer installed and working locally.
- **Python 3.10+** (tested on 3.13).
- Python packages: `pymupdf`, `pillow`, `pywin32` (installed by the installer).
- The PC and the phones must be on the **same Wi-Fi/LAN**, and the network
  profile must be **Private** (Windows blocks inbound sharing on Public networks).
- Administrator rights for the installer.

## Installation

```powershell
git clone https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge.git
cd hp-smart-tank-print-bridge

# Elevated PowerShell (Run as administrator)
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
2. **Settings → Connected devices → Connection & preferences → Print →
   Default Print Service** → enable it and wait a few seconds.
3. **HP Smart Tank 520 (AKIZZZ)** appears in the printer list.
4. Print from any app via **Share → Print** (or ⋮ → Print).

Mopria-certified vendor plugins work as well; the HP Smart app does not (it only
finds HP printers that are on the network themselves).

### Windows / Linux clients (raw relay)

- **Windows:** add a printer using a TCP/IP port `192.168.x.x:9100` with the
  printer's own driver, or use the shared printer path if SMB works on your LAN.
- **Linux:** `lpadmin -p tank -E -v socket://192.168.x.x:9100 -m everywhere`.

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

## Repository layout

```
.
├── src/
│   ├── airprint.py          # IPP + mDNS server (TCP 631 / UDP 5353)
│   └── relay.py             # Raw print relay (TCP 9100)
├── scripts/
│   ├── install.ps1          # One-shot installer (deps, files, firewall, tasks)
│   └── uninstall.ps1        # Clean removal
├── tools/
│   └── duplex-helper.html   # Offline manual-duplex PDF splitter
├── tests/
│   └── test_ipp_codec.py    # IPP encoder/decoder and attribute tests
├── docs/
│   ├── architecture.md      # Protocol flow and design details
│   └── troubleshooting.md   # Symptoms and fixes collected during development
├── .github/workflows/ci.yml # Lint + unit tests on every push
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

- Jobs are rendered as PDF; `image/urf` / PWG-raster payloads are advertised for
  discovery but not decoded (iOS and Android both send PDF in practice).
- A4 / Letter / Legal media sizes are advertised; custom paper sizes are not.
- One-sided printing only (matches the printer's hardware).
- Colour and quality options are accepted but rendered at 300 dpi.
- Windows only (GDI printing path); a CUPS backend would be a natural port.

## License

[MIT](LICENSE) © 2026 Akila Widuruwan

*HP and Smart Tank are trademarks of HP Inc. This project is not affiliated with
or endorsed by HP.*
