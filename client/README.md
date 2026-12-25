# Windows client setup (second PC — no manual driver install)

Run this on the PC that does **not** have the USB printer attached.

## Easiest way (pre-built zip)

Download **`Windows-Client-Setup.zip`** from the
[latest release](https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases/latest),
extract it anywhere on the client PC, and double-click
**`Install-BridgePrinter.cmd`**.

What happens automatically:

1. Searches the local network for the print bridge (parallel TCP 631 probe on
   physical adapters — works even if mDNS/Bonjour is blocked).
2. Verifies the bridge responds on HTTP/IPP.
3. Installs the printer with `Add-Printer -IppURL` using Windows' built-in
   **Microsoft IPP Class Driver** — no HP driver download, no driver picker,
   no SMB credentials.
4. Offers to remove old TCP 9100 raw printers pointing to the same bridge.
5. Copies the Manual Duplex Helper and creates a **Duplex Helper** desktop
   shortcut.

To remove the printer from the client PC later, double-click
**`Uninstall-BridgePrinter.cmd`**.

## Manual invocation / parameters

Open an **elevated** PowerShell window in this folder:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\Install-BridgePrinter.ps1
.\Install-BridgePrinter.ps1 -BridgeHost 192.168.8.160 -TestPage
.\Install-BridgePrinter.ps1 -PrinterName "Office Printer" -RemoveLegacyRaw
.\Install-BridgePrinter.ps1 -Uninstall
```

| Parameter | Default | Description |
|---|---|---|
| `-BridgeHost` | auto-discover | Bridge IP or `.local` host name |
| `-PrinterName` | advertised printer name | Name shown in Windows' printer list |
| `-TestPage` | off | Send a Windows test page after installing |
| `-RemoveLegacyRaw` | ask | Remove old TCP 9100 printers for the bridge without prompting |
| `-NoDuplexHelper` | off | Skip Duplex Helper installation and desktop shortcut |
| `-Uninstall` | off | Remove IPP bridge printers instead of installing |
