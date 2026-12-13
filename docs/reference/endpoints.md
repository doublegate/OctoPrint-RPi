# Endpoints and ports

## What listens where

| Port | Process | Bound to | Reachable from |
|---|---|---|---|
| 22 | sshd | all interfaces | LAN and tailnet (key authentication) |
| 80 | Caddy | all interfaces | redirects to HTTPS |
| 443 | Caddy | all interfaces | the tailnet (HTTPS for `<pi-host>.<tailnet>.ts.net`) |
| 4470 | ankerctl | `127.0.0.1` | Caddy only |
| 5000 | OctoPrint | `127.0.0.1` | nothing while disabled; Caddy on its own HTTPS port after phase 9b (v1.20.0) |
| 2019 | Caddy admin API | `127.0.0.1` | local only |
| UDP, OS-assigned per session (1.11.2+) | ankerctl PPPP, to the printer's UDP 32108 | LAN, or `wlan0` with the local broker | the printer |
| UDP 32108 (outgoing broadcast) | ankerctl LAN search | `255.255.255.255` and, from 1.18, each interface's directed broadcast address | printers on any attached network, the Pi's access point included |
| 8789 | Mosquitto (local broker only) | `127.0.0.1` and the AP address (`10.207.0.1`), each bound to its interface | ankerctl over loopback; the printer on the AP (also when it dials Anker's broker address: redirected) |
| 53, UDP 67 | dnsmasq, `ankerctl-printer-dns` (local broker only) | `wlan0` | the printer AP subnet only |
| UDP 123 | chrony (local broker only) | `wlan0` | the printer AP subnet only |

## The slicer-facing API (OctoPrint-compatible)

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /api/version` | none (exempt from Caddy's prompt) | connection test; returns an OctoPrint-style version banner |
| `POST /api/files/local` | `X-Api-Key` (exempt from Caddy's prompt) | upload G-code; `print=true` starts it |

Everything else is behind Caddy's password prompt **and** ankerctl's API key or browser session.
The complete OctoPrint-compatible API arrives in v1.19.0
([design](../design/octoprint-api.md)).

## Operations routes used on this site

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /api/health` | none | liveness (`{"status": "ok"}`) |
| `GET /api/health/details` | `X-Api-Key` | services, disk, memory; `mqtt_broker` (`mode` `cloud` or `local`, `host`, `port`, `ca_cert`, and an `error` naming a missing or refused local setting; never a credential); per printer `mqtt`, `last_message_age_sec` and, from 1.18, `online` (a message within the last 60 s) ([Monitoring](../operations/monitoring.md)) |
| `GET /metrics` | `X-Api-Key` | the same figures for Prometheus |
| `POST /api/printers/ip` | browser session or `X-Api-Key` | 1.18: saves the active printer's IPv4 address by hand (`{"ip_addr": "10.207.0.11"}`), for when the LAN search cannot reach it; the Setup tab's **Refresh Printer IP → Save IP**. Then **Reload Services** |

## Example requests

```sh
# Connection test, as a slicer does it
curl -s https://<pi-host>.<tailnet>.ts.net/api/version

# Upload without starting the print (the key comes from a variable, never typed into history)
curl -s -H "X-Api-Key: $ANKERCTL_API_KEY" -F "file=@part.gcode" -F print=false \
  https://<pi-host>.<tailnet>.ts.net/api/files/local
```
