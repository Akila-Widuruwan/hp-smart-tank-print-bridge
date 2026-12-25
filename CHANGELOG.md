# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.2.1] - 2026-12-25

### Fixed
- **Phone no longer finds printer after reboot / Wi-Fi reconnect**: when the PC
  booted or the user signed in before Wi-Fi was connected, `local_ip()` fell back
  to `127.0.0.1` and mDNS announced `host A 127.0.0.1` (TTL 120 s, cache-flush) to
  the network. Android/iOS cached that localhost address and stopped resolving
  the printer. `local_ip()` now returns `None` rather than loopback and the mDNS
  responder waits until a real LAN IPv4 address exists before binding/announcing.
- **Stale mDNS cache on devices**: `MDNSResponder.close()` and IP-change rebinds
  now multicast RFC 6762 §10.1 goodbye packets (TTL=0) for PTR/SRV/TXT/A so phones
  immediately purge old addresses instead of keeping them for 120 s.
- **Log noise**: tray status indicator checks the in-process `_IPP_READY` flag
  instead of opening a TCP connection to `127.0.0.1:631` every 3 seconds.

## [1.2.0] - 2026-12-25

### Added

- **Self-contained Windows `.exe` installer** (`PrintBridge-Setup-1.2.0.exe`) —
  bundles Python, PyMuPDF, Pillow and pywin32 via PyInstaller so **target PCs
  do not need Python or pip installed**.
- **System tray application** (`app/printbridge_app.py`): single process runs
  both the IPP + mDNS bridge and the TCP 9100 raw relay, shows a status window
  (physical printer, advertised name, IPP URI, raw address) and tray menu with
  Open Duplex Helper / Logs folder / Restart / Quit. Single-instance mutex.
- **Ready after installation**: Inno Setup wizard installs to Program Files,
  creates Start Menu / optional desktop shortcuts, sets inbound firewall rules
  (Private profile), extracts Duplex Helper + desktop `.url` shortcut, creates
  the raw pass-through queue if missing and registers auto-start at user logon
  (`HKCU\...\Run` with `--minimized`, toggleable in the wizard). Uninstaller
  removes tasks, firewall rules and shortcuts. Legacy `AirPrintBridge` /
  `PrintRelay` script tasks are disabled automatically so they never compete.
- **Printer auto-detection**: on first run, if no `config.json` exists, the app
  auto-detects the physical HP queue via `win32print`, generates a persistent
  UUID and derives the mDNS host name from the PC name. Existing
  `C:\ProgramData\PrintRelay\config.json` (UUID, name) is preserved.
- `scripts/build-exe.ps1` reproducible build script and frozen `--selftest`
  (verifies PyMuPDF rasterisation and PIL/pywin32 imports inside the `.exe`).
  Release workflow now builds and attaches the Setup `.exe` on tags.

### Fixed

- **`local_ip()` no longer picks VPN/virtual adapters**: replaced the `netsh`
  subprocess + default-route lookup with a ctypes `GetIpAddrTable` reader and
  sticky IP selection (`192.168.x.x` preferred, current LAN IP kept while still
  assigned). Previously connecting a VPN (e.g. `10.4.2.2` TAP adapter) caused
  the IP-change monitor to rebind mDNS to the VPN IP after 30 seconds.

## [1.1.0] - 2026-12-25

### Added

- **One-click Windows client setup (no driver installation on the second PC)**:
  `client/Install-BridgePrinter.ps1` + double-click `.cmd` launchers. The script
  finds the bridge on the LAN by probing TCP 631 in parallel on physical
  network adapters (immune to multicast filtering and Windows Firewall mDNS
  restrictions), verifies HTTP reachability, and installs the printer with
  `Add-Printer -IppURL` using Windows' built-in **Microsoft IPP Class Driver** —
  no HP driver download, no manual port/driver wizard, no SMB credentials.
  It also offers to remove legacy TCP 9100 raw printers for the bridge, installs
  the Duplex Helper with a desktop shortcut, and supports `-Uninstall`,
  `-BridgeHost`, `-PrinterName` and `-TestPage`. Includes
  `Uninstall-BridgePrinter.cmd` and self-elevating server `.cmd` wrappers.
- **Windows IPP Class Driver verified end-to-end**: `Add-Printer -IppURL` +
  Windows test page (`Validate-Job` → `Create-Job` → chunked `Send-Document`
  with `application/pdf` → GDI) completes and prints with zero manual driver
  selection on Windows 11. Windows sends PDF natively.
- **Job options honoured**: `copies` (1–99), `print-color-mode` (`monochrome`
  converts pages to grayscale) and `orientation-requested` (`landscape`
  rotates portrait pages 90°) from `Print-Job`, `Create-Job` and
  `Send-Document`, and reported back in job attributes.
- `BRIDGE_VERSION` (1.1.0) shown on the HTTP landing page together with the
  advertised printer name and IPP URI (also used by client discovery).
- `classify_client` also fingerprints Windows IPP clients.
- PowerShell syntax checks on `windows-latest` in CI, tag-driven release
  packaging workflow, `config.example.json`, issue/PR templates and server
  `.cmd` wrappers. Public-profile warning during server install.

### Fixed

- **`Get-Printer-Attributes` now honours `requested-attributes`**: only the
  requested attributes are returned (`all`, `printer-description` or an empty
  list still return the full set), so strict clients such as Android's Default
  Print Service receive exactly the attribute set they asked for.
- **mDNS replies** always use the canonical owner names (never the querier's
  letter case) and never emit the same record twice in one packet (a record
  staged as an additional is promoted to an answer instead of being duplicated).
- **IPv6 (AAAA) host queries**: the responder now answers AAAA queries for its
  host name with an RFC 6762 §6.1 negative response (NSEC listing `A` only)
  instead of staying silent, so dual-stack resolvers (Android's) stop waiting
  and use the IPv4 address.
- **Android discovery** ("printer isn't available right now"): the mDNS responder
  now follows RFC 6762 §6.7 for queries from a non-5353 source port — legacy
  unicast replies echo the question, copy the query ID and carry no cache-flush
  bit — and replies to QU-bit queries are sent both multicast and unicast.
  Legacy replies keep the full `DNS_TTL` (120 s): a short TTL made Android's
  print service drop and re-add the printer continuously. Unknown service types
  (e.g. `_ipps._tcp`) are no longer answered.
- **Attribute tags Android's Default Print Service requires**:
  `printer-dns-sd-name` is now `nameWithoutLanguage` (`0x42`, previously
  `textWithoutLanguage`), so bips reads the real printer name instead of falling
  back to `printer-info`; `marker-colors` uses `nameWithoutLanguage` (`0x42`),
  which is the tag bips' native parser looks up — otherwise it discards the
  whole marker set.
- **Diagnostics**: `airprint.log` records every TCP connection, raw HTTP request
  line, the client `User-Agent`, the `requested-attributes` list and the IPP
  response time in milliseconds; mDNS reply lines list the queried names and the
  records actually answered. The two Android print clients are now easy to tell
  apart: Default Print Service sends one ~1055-byte / 34-attribute request with
  `ua=CUPS/2.2.9 ... IPP/2.0`, the HP Print Service Plugin sends 2158- / 2043- /
  158-byte requests (74 / 68 / 1 attributes, incl. `hp-color-working-spaces-supported`)
  with `ua=CUPS/2.2.6 ... IPP/2.0` about once per second and never a `Create-Job`.
- **Docs**: troubleshooting §7 rewritten for Samsung One UI — how to reach the
  *Printing* settings page (search `Printing`), turn the HP Print Service Plugin
  off, delete saved *Add by IP* printers, which of the two list entries to pick,
  and why Default Print Service hides its own entry while another enabled print
  service claims the same IP.

### Added

- `printer-icons`: a `1setOf` URI attribute pointing at `/icon-128.png` and
  `/icon-48.png`, which the bridge now serves (embedded PNGs, no extra files).
- `tests/test_mdns.py`: unit tests for legacy unicast replies, QU-bit handling,
  subtype PTR target and TXT record encoding.
- Printer attributes requested by Android's Default Print Service:
  `printer-uuid`, `printer-device-id` and `document-format-details-supported`.
- `docs/troubleshooting.md` §8: Android "printer isn't available right now"
  (conflicting print services, stale manual entries, capability-fetch rules).

## [1.0.0] - 2026-12-25

First public release.

### Added

- **AirPrint / IPP Everywhere server** (`src/airprint.py`) on TCP 631 supporting
  `Print-Job`, `Validate-Job`, `Create-Job`, `Send-Document`, `Get-Job-Attributes`,
  `Get-Jobs`, `Cancel-Job`, `Close-Job`, `Get-Printer-Attributes` and
  `Identify-Printer` (IPP 1.1 and 2.0).
- **mDNS / DNS-SD responder** advertising `_ipp._tcp` and the
  `_universal._sub._ipp._tcp` AirPrint subtype with full TXT records
  (`pdl`, `URF`, `UUID`, `adminurl`, …), announcements every 45 s and automatic
  re-binding when the LAN IP changes.
- **AirPrint attribute set** (80+ attributes): `urf-supported`, `media-col-*`
  collections, margins, input tray, marker levels, dates, `printer-mandatory-job-attributes`,
  colour/scaling/output-bin/finishings options.
- **PDF → GDI print pipeline**: PyMuPDF renders pages at 300 dpi and prints them
  through the local HP queue (compatible with HP V4 drivers that reject raw data).
- **Raw print relay** (`src/relay.py`) on TCP 9100 with a pass-through queue.
- **Duplex Helper** (`tools/duplex-helper.html`): offline single-file tool that
  splits a PDF into reversed odd/even page sets for manual two-sided printing.
- **Installer / uninstaller** (`scripts/install.ps1`, `scripts/uninstall.ps1`):
  dependencies, config, pass-through queue, Private-profile firewall rules,
  boot-time SYSTEM scheduled tasks.
- **`config.json` / environment variable configuration** for printer name,
  Bonjour service name, host name, UUID, DPI, raw queue and port.
- **Unit tests** for the IPP codec, `1setOf` encoding, collections and the
  printer-attribute response, plus a GitHub Actions CI workflow.
- **Documentation**: README, architecture, troubleshooting, security policy,
  contributing guide.

[1.0.0]: https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/tag/v1.0.0
