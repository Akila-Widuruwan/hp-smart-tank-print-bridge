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

## 7. Useful diagnostics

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
