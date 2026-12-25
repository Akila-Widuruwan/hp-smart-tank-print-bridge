# Security Policy

## Threat model and design

This project intentionally runs **without authentication**:

- **IPP server (TCP 631)** accepts print jobs from any device that can reach the
  PC on the local network.
- **Raw relay (TCP 9100)** forwards any received bytes to the printer queue.
- **mDNS (UDP 5353)** only advertises the service name and capabilities.

This is acceptable for a **trusted home LAN**, which is the intended use case.
Firewall rules created by the installer are restricted to the **Private**
network profile, so the services are not reachable from Public networks.

## Do not

- Do **not** port-forward 631, 5353 or 9100 on your router.
- Do **not** place the PC on a network profile set to Public and expect sharing
  to work — switch the network to Private only if you trust it.
- Do **not** run the raw relay on an untrusted network: anyone on that network
  could send print jobs (and arbitrary data) to the printer.

## Data handling

- Received documents are printed and written to
  `C:\ProgramData\PrintRelay\jobs\job-<n>.bin` for diagnostics. Delete that
  folder periodically if you print sensitive documents.
- Nothing is sent to the internet. There is no telemetry, no cloud component and
  no external network access other than the local LAN.

## Reporting a vulnerability

Please open a private security advisory on GitHub
(**Security → Report a vulnerability**) or email the maintainer. Do not open a
public issue for security problems.
