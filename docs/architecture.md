# Architecture

## Overview

The bridge is two independent Windows services written in Python:

| Service | Script | Listens on | Purpose |
|---|---|---|---|
| AirPrint bridge | `src/airprint.py` | TCP 631, UDP 5353 | IPP print server + mDNS/DNS-SD responder for iOS/iPadOS, Android Default Print Service and Windows IPP Class Driver |
| Raw relay | `src/relay.py` | TCP 9100 | JetDirect-style raw relay for legacy / Linux clients |

Both are registered as boot-time scheduled tasks running as `SYSTEM` and are
started by `scripts/install.ps1`.

## AirPrint bridge

### Discovery (mDNS / DNS-SD)

The bridge runs its own mDNS responder instead of relying on Bonjour or a
third-party library, because iOS requires an exact record layout:

| Record | Name | Value |
|---|---|---|
| PTR | `_ipp._tcp.local` | `HP Smart Tank 520 (AKIZZZ)._ipp._tcp.local` |
| PTR | `_universal._sub._ipp._tcp.local` | `HP Smart Tank 520 (AKIZZZ)._ipp._tcp.local` |
| PTR | `_services._dns-sd._udp.local` | `_ipp._tcp.local` |
| SRV | instance name | `akizzz-airprint.local:631` |
| TXT | instance name | `txtvers=1`, `qtotal=1`, `rp=ipp/print`, `ty=…`, `pdl=application/pdf,image/urf`, `URF=DM3`, `Color=T`, `Duplex=F`, `UUID=…`, … |
| A | `akizzz-airprint.local` | LAN IPv4 address |

The **subtype PTR must point at the standard `_ipp._tcp` instance name**. If it
points at `Name._universal._sub._ipp._tcp.local` instead, the printer is simply
not listed on iOS.

The responder:

- joins `224.0.0.251:5353` on the Wi-Fi adapter address,
- answers `PTR`, `SRV`, `TXT`, `A` and `ANY` questions (multicast or unicast when
  the QU bit is set; legacy unicast queries get the question echoed),
- sends unsolicited announcements at start-up and every 45 seconds,
- re-binds automatically if the PC's LAN IP changes.

### IPP server (TCP 631)

`ThreadingHTTPServer` handles `POST /ipp/print` with `Content-Type:
application/ipp`. Requests may use `Content-Length` or chunked transfer encoding
and `Expect: 100-continue`.

Supported operations:

| Operation | ID | Notes |
|---|---|---|
| `Print-Job` | `0x0002` | single request with document data |
| `Validate-Job` | `0x0004` | accepts PDF / octet-stream |
| `Create-Job` | `0x0005` | returns job-uri, job-id, job-state |
| `Send-Document` | `0x0006` | attaches data, queues on `last-document=true` |
| `Cancel-Job` | `0x0008` | marks the job cancelled |
| `Get-Job-Attributes` | `0x0009` | job state polling |
| `Get-Jobs` | `0x000A` | list of jobs |
| `Get-Printer-Attributes` | `0x000B` | full AirPrint attribute set (80+ attributes) |
| `Close-Job` | `0x003B` | queues a job created without last-document |
| `Identify-Printer` | `0x003C` | acknowledged |

Encoding rules that matter for Apple's parser:

- `attributes-charset` and `attributes-natural-language` are the first two
  attributes of the operation group.
- Multi-valued (`1setOf`) attributes write the name **once**; additional values
  use a zero-length name (RFC 8010).
- Collections (`media-col-default`, `media-col-ready`, `printer-input-tray`) use
  `begCollection` / `memberAttrName` / `endCollection` with nested `media-size`.
- The response echoes the client's IPP version (`2.0` for iOS).

### Printing pipeline

```
IPP job (PDF bytes)
   │
   ▼
JobStore ──► worker thread ──► PyMuPDF: page.get_pixmap(dpi=300)
   │                                │
   │                                ▼
   │                          PIL Image (RGB)
   │                                │
   │                                ▼
   │                GDI printer DC for "HP Smart Tank 520_540 series"
   │                ImageWin.Dib.draw(...) fitted to the printable area
   │                                │
   ▼                                ▼
job state: pending → processing → completed      USB001 → printer
```

GDI is used instead of `WritePrinter` with `RAW` data because the HP Smart Tank
V4 driver runs its own XPS filter pipeline and aborts (`0x80004005`) on raw
spool files. Rendering to a bitmap and drawing it through the driver's DC goes
through the normal rendering path and works for both the user and `SYSTEM`.

### IPP response attributes (summary)

- **Identity / state:** `printer-uri-supported`, `printer-name`,
  `printer-make-and-model`, `printer-state` (idle), `printer-state-reasons`,
  `printer-is-accepting-jobs`, `queued-job-count`, `printer-uptime`,
  `printer-more-info`, `printer-current-time`, config/state timestamps.
- **Protocol:** `ipp-versions-supported`, `operations-supported`,
  `charset-*`, `generated-natural-language-supported`, `compression-supported`.
- **Formats:** `document-format-default/supported` (PDF, URF, octet-stream),
  `urf-supported`, `pwg-raster-document-*`, `pdf-k-octets-supported`.
- **Media:** `media-supported/default/ready`, `media-col-default/ready/database`
  (A4, 21000 × 29700 hundredths of mm), `media-col-supported`,
  `media-*-margin-supported`.
- **Job template:** `copies-*`, `sides-*` (one-sided), `print-quality-*`,
  `orientation-requested-*`, `printer-resolution-*` (300/600 dpi),
  `print-color-mode-*`, `print-scaling-*`, `output-bin-*`, `finishings-*`,
  `job-creation-attributes-supported`, `printer-mandatory-job-attributes`.
- **Supplies / tray:** `printer-input-tray` (collection), `marker-names`,
  `marker-colors`, `marker-levels`, `marker-high-levels`, `marker-low-levels`,
  `marker-types`.

## Raw relay

`socketserver.ThreadingTCPServer` on TCP 9100 reads all bytes until the client
closes the connection, then writes them as a `RAW` spool job to the pass-through
queue **PrintRelay (Raw)** (`Generic / Text Only` driver on the same USB port).
A raw job is printed verbatim — this path expects data already formatted for the
printer (e.g. from a driver or a PCL/ESC-P stream), which is what Windows clients
using a TCP/IP port send.

## Scheduled tasks

| Task | Trigger | Account | Command |
|---|---|---|---|
| `AirPrintBridge` | At startup | `SYSTEM` | `python.exe C:\ProgramData\PrintRelay\airprint.py` |
| `PrintRelay` | At startup | `SYSTEM` | `python.exe C:\ProgramData\PrintRelay\relay.py` |

Both use "restart on failure" (3 attempts, 1 minute apart), no execution time
limit, and `IgnoreNew` multiple-instance policy.

## Configuration and logs

- `C:\ProgramData\PrintRelay\config.json` — printer name, Bonjour service name,
  mDNS host name, UUID, DPI, raw queue name/port.
- `airprint.log` — service start-up, IPP operations, `requested-attributes` sets
  requested by clients, job lifecycle, mDNS queries and replies (rate-limited),
  errors with tracebacks.
- `relay.log` — relay start-up and per-job byte counts.
- Logs rotate at 2 MB (`airprint.log.old`).
