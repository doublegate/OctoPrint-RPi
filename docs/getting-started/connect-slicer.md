# Connect a slicer

ankerctl answers the two OctoPrint API calls a slicer needs: `GET /api/version` (the connection
test) and `POST /api/files/local` (the upload). Any slicer with an **OctoPrint** host type works.

## OrcaSlicer

Printer settings → **Connection** (the Wi-Fi icon next to the printer name):

| Field | Value |
|---|---|
| Host Type | `Octo/Klipper` |
| Hostname, IP or URL | `https://<pi-host>.<tailnet>.ts.net` |
| Port | leave empty (HTTPS, 443) |
| API Key | your `ANKERCTL_API_KEY` |
| HTTPS CA file | leave empty: the certificate is publicly trusted |

Click **Test**, then slice and use **Upload and Print**. PrusaSlicer, SuperSlicer and Bambu Studio
use the same values under "Physical printer" or "Print host".

## Why there is no password prompt for the slicer

OrcaSlicer's OctoPrint client sends only an `X-Api-Key` header and cannot answer Caddy's
password prompt. Caddy therefore lets exactly those two paths through without it; ankerctl itself
still refuses an upload without a valid key. The trade-off is recorded in
[ADR 0004](../design/adr/0004-caddy-exemption-for-slicers.md) and the details are in
[Caddy and slicer access](../operations/caddy-and-slicer-access.md).

## Limits

- **Upload size is capped at 100 MB** (`UPLOAD_MAX_MB`), sized from measurements on a Pi 3B. A
  larger file gets an "upload too large" error (HTTP 413) rather than risking an out-of-memory
  restart.
- The slicer machine must be on the tailnet; the Pi's LAN address does not serve the slicer
  paths.
