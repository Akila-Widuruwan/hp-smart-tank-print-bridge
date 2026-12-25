# Troubleshooting

Every item below is a real failure mode encountered while building and
deploying the bridge, with the fix that resolved it.

---

## 1. iPhone shows "No AirPrint printers found"

**Check first**

- iPhone and PC are on the **same Wi-Fi network** (same subnet).
- The Windows network profile for that Wi-Fi is **Private**:
  `Get-NetConnectionProfile | Select Name, InterfaceAlias, NetworkCategory`
- Firewall allows inbound **TCP 631** and **UDP 5353** on Private:
  `Get-NetFirewallRule -DisplayName "PrintBridge*"`
- The bridge is running and bound:
  `Get-NetTCPConnection -LocalPort 631 -State Listen` and
  `airprint.log` contains `mDNS responder bound <ip>:5353`.

**Look at `airprint.log` for mDNS queries from the phone**

- If `mDNS query from <phone-ip>: _universal._sub._ipp._tcp.local` appears, the
  network path is fine and the problem is the advertisement content.
- The `_universal._sub._ipp._tcp.local` **PTR target must be the standard
  `_ipp._tcp` instance name** (`Name._ipp._tcp.local`). Pointing it at
  `Name._universal._sub._ipp._tcp.local` makes iOS silently discard the printer.
- The TXT record must contain `URF=…` and `pdl` with `image/urf` (iOS filters on
  these).

**If no queries from the phone ever appear**, the router is blocking multicast
between clients (AP isolation) or the phone is on a different network/VLAN.

---

## 2. Printer appears in the iPhone list, but printing does nothing / no error

Symptom: the log shows many `IPP op=0x000B` (`Get-Printer-Attributes`) requests
from the phone, repeated every second or two, and **never** a `Print-Job`
(`0x0002`) or `Create-Job` (`0x0005`). iOS is stuck in its "waiting for printer"
state because it could not accept the capabilities response.

**Cause and fix: `1setOf` encoding**

For multi-valued attributes IPP requires the attribute name only on the first
value; following values carry a zero-length name (RFC 8010). Repeating the name
on every value makes Apple's parser reject the response. Fixed in
`IPPResponse.attr()`:

```python
nb = b"" if name == self._last_name else name.encode("utf-8")
```

**Other attributes iOS asks for** (missing ones caused the same stall):

`urf-supported`, `media-col-default`, `media-col-ready`, `media-col-supported`,
`media-*-margin-supported`, `printer-more-info`, `printer-current-time`,
`orientation-requested-default`, `job-ids-supported`, `printer-kind`,
`printer-mandatory-job-attributes`, `printer-input-tray`, `marker-*`,
`print-color-mode-supported`, `print-scaling-supported`, `output-bin-*`,
`finishings-*`, `media-source-supported`, `media-type-supported`,
`document-password-supported`, `pdf-k-octets-supported`,
`job-account-id-supported`.

The log prints each distinct `requested-attributes` set the client asks for, so
compare it with the response (`build_printer_attributes`).

---

## 3. Printing from Windows to the relay fails; HP queue reports pipeline error

Symptom: `Microsoft-Windows-PrintService/Admin` event **372** —
*"fatal error ... print filter pipeline process was terminated, 0x80004005"* —
after sending raw data to the HP queue.

**Cause:** the HP Smart Tank V4 driver only accepts XPS rendered by its own
pipeline; a `RAW` spool job aborts it (as user and as SYSTEM).

**Fix:** two different queues on the same USB port:

| Queue | Driver | Used by |
|---|---|---|
| `HP Smart Tank 520_540 series` | HP … PCL-3 (V4) | AirPrint bridge — renders PDF pages and draws them via GDI |
| `PrintRelay (Raw)` | Generic / Text Only | raw relay — accepts RAW spool data |

---

## 4. Windows printer sharing (SMB) keeps asking for credentials

Symptom: `Add-Printer -ConnectionName \\192.168.x.x\Share` fails with
*"Alternate user credentials are required to access the specified resource"*
(`0x8007052e`), even with the correct password.

**Cause:** the client PC was cloned from the server, so both machines have the
same account name **and SID**. Windows refuses to reuse implicit credentials when
client and server identities are identical.

**Fix:** don't use SMB sharing — use the IPP server (phones) or the raw relay
(desktop clients). Both are credential-free and immune to this problem.

---

## 5. Raw relay prints but the relay task dies after reboot

- Task `PrintRelay` must run as **SYSTEM at startup**, not "at logon", so jobs
  work before anyone signs in.
- Check `relay.log` for `relay starting on port 9100` after boot.
- Verify the firewall rule `PrintBridge (TCP 9100)` exists on the Private
  profile.

---

## 6. Manual duplex pages come out in `2,1` order

The printer always places the last printed sheet on top. Printing odd pages then
even pages yields sheets in reverse order. Use
[`tools/duplex-helper.html`](../tools/duplex-helper.html): it produces
`*_1_odd.pdf` (odd pages reversed) and `*_2_even.pdf` (even pages reversed, with
a leading blank when needed). Print file 1, flip the whole stack once, print
file 2.

Chrome/Edge have no "reverse page order" option — that is why the helper exists.

---

## 7. Android lists the printer but says "This printer isn't available right now"

Android's print dialog merges the printers reported by every enabled print
service, so the same bridge can appear **twice** with only one entry working:

| Entry in the list | Reported by | Works? |
|---|---|---|
| `HP Smart Tank 520 (AKIZZZ)` | Default Print Service (`com.android.bips`) | yes |
| `192.168.8.160`, `HP Smart Tank 520 series` | HP Print Service Plugin (or a saved *Add by IP* entry) | no |

The message "This printer isn't available right now" is shown by the print
dialog when the **selected** entry's `PrinterInfo` status is `STATUS_UNAVAILABLE`.
For Default Print Service a printer is `STATUS_IDLE` only while it is both
*discovered* and has *capabilities*; anything it loses is dropped after 3 s, so
an entry that stays on screen as unavailable is almost always the HP plugin's.

### Samsung (One UI) steps

1. Open **Settings** and search for `Printing` (the page also lives under
   *General management → Printing* on older builds and
   *Connected devices → Connection & sharing → Printing* on newer ones).
2. Turn **off** *HP Print Service Plugin* (and *Samsung Print Service Plugin* /
   *Mopria* if present). Keep **Default Print Service** on.
   If the switch is greyed out: *Settings → Apps → HP Print Service Plugin →
   Uninstall updates*, then try again.
3. Open **Default Print Service** and delete saved printers named after an IP
   address (e.g. `192.168.8.160`) — these come from *Add printer → Add by IP*
   and never follow mDNS.
4. Reopen the print dialog in any app and pick **`HP Smart Tank 520 (AKIZZZ)`**.

### Tell-tale signs in `airprint.log`

- **Default Print Service** (`ua=CUPS/2.2.9 (Linux ...; aarch64) IPP/2.0`):
  one `Get-Printer-Attributes` of ~1055 bytes listing **34** attributes per
  dialog open, answered in a few ms; when you press Print it follows up with
  `Create-Job` (`op=0x0005`) / `Send-Document` (`op=0x0006`).
- **HP Print Service Plugin** (`ua=CUPS/2.2.6 (Linux ...; aarch64) IPP/2.0`):
  requests of 2158 bytes (**74** attributes, including HP-only names such as
  `hp-color-working-spaces-supported`, `pdf-fit-to-page-*`, `job-password-*`,
  `printer-strings-uri`), 2043 bytes (68 attributes) and 158 bytes
  (`requested-attributes: printer-uuid` only), repeated about once per second
  while its entry is selected — and **never** a `Create-Job`. The plugin only
  polls; it never sends a job to a generic IPP responder.
- mDNS queries from the phone for `_pdl-datastream._tcp.local` and
  `_privet._tcp.local` also come from the HP plugin (Default Print Service only
  browses `_ipp._tcp` and `_ipps._tcp`).

### Why the working entry can vanish

Default Print Service hides its own entry for a printer whose IP another
enabled print service claims through `PrintManager` recommendations
(`LocalDiscoverySession.isHandledByOtherService`), and re-evaluates that every
time the other service's recommendations change. With the HP plugin enabled the
list therefore flickers between the two entries; disabling the plugin leaves
only the Default Print Service entry.

### What the bridge must get right for Default Print Service

All verified in `tests/`:

| Requirement | Why |
|---|---|
| TXT `rp=ipp/print`, IPv4 `A` record only | bips rejects services without `rp` or with an IPv6 host |
| TXT `UUID=<uuid>` equals IPP `printer-uuid=urn:uuid:<uuid>` | `CapabilitiesCache` drops the printer on UUID mismatch |
| `printer-dns-sd-name` as `nameWithoutLanguage` (0x42) | bips reads the name with `IPP_TAG_NAME` |
| `marker-colors` as `nameWithoutLanguage` (0x42) | bips only keeps the marker set when every `marker-*` matches its expected tag and count |
| `application/pdf` in `document-format-supported` (and no PCLm/PWG) | makes bips send the PDF as-is instead of rendering PCLm/PWG raster |
| full TTL (120 s) on legacy unicast mDNS replies | short TTLs make bips expire and re-add the printer non-stop |
| fast `Get-Printer-Attributes` response (< 500 ms) | bips' first capability pass times out at 500 ms and retries after 8 s |

If it still fails, check the log for the `ua=` / `requested-attributes` /
`-> N bytes in X ms` lines, note the exact time of the attempt, and confirm the
phone can reach `http://192.168.8.160:631/` in its browser (it answers
`AirPrint bridge running on 192.168.8.160`).

---

## 8. Windows client PC: setup, offline status or missing printer

### Preferred path: zero-driver IPP installer

Run `client\Install-BridgePrinter.cmd` on the second PC. It probes TCP 631 on
the physical network adapters' `/24` subnets (parallel HTTP `GET /`) and matches
the bridge's landing page (`AirPrint` / `IPP URI:`), so it works even when Wi-Fi
access points block multicast mDNS or Windows Firewall drops mDNS replies to
ephemeral ports.

Then it runs `Add-Printer -IppURL http://<bridge-ip>:631/ipp/print`, which uses
Windows' inbox **Microsoft IPP Class Driver**. Windows renders pages to PDF and
sends `Validate-Job` → `Create-Job` → chunked `Send-Document` (UA
`wPrintWindowsDoc`). You should see `job N COMPLETED` in `airprint.log` seconds
later.

### Common Windows issues

| Symptom | Fix |
|---|---|
| Script says "No print bridge was found on TCP 631" | Confirm the client PC is on the same Wi-Fi subnet (`ipconfig` on both PCs; compare the first three IP octets). Or run `.\Install-BridgePrinter.ps1 -BridgeHost <bridge-ip>`. |
| HTTP check fails / connection timed out | On the **main** PC, make sure the Wi-Fi network profile is **Private** (`Get-NetConnectionProfile`), not Public — `install.ps1` creates inbound TCP 631 / UDP 5353 rules on the Private profile only. |
| `Add-Printer -IppURL` fails | Check that `Get-PrinterDriver -Name "Microsoft IPP Class Driver"` exists (Windows 10 1809+ and Windows 11 have it inbox). |
| Old `192.168.8.x` printer still shows offline / duplicates | Run `Install-BridgePrinter.ps1 -RemoveLegacyRaw` to remove TCP 9100 raw printers pointing at the bridge. |
| Printer shows Offline in Windows until a job is sent | Windows' WSD-backed IPP port polls printer state periodically; sending a job usually wakes it. Confirm `printer-state` (idle=3) and `printer-is-accepting-jobs` (true) in `airprint.log`. |

---

## 9. Useful diagnostics

```powershell
# services / listeners
Get-ScheduledTask -TaskName AirPrintBridge, PrintRelay | Select TaskName, State
Get-NetTCPConnection -LocalPort 631,9100 -State Listen

# firewall
Get-NetFirewallRule -DisplayName "PrintBridge*" | Select DisplayName, Enabled, Profile

# recent IPP activity
Get-Content C:\ProgramData\PrintRelay\airprint.log -Tail 40

# was the last Windows job printed?
Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-PrintService/Operational'; Id=307} -MaxEvents 3 |
  Format-List TimeCreated, Message

# restart everything
Restart-ScheduledTask -TaskName AirPrintBridge
Restart-ScheduledTask -TaskName PrintRelay
```
