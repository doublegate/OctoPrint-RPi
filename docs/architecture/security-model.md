# Security model

!!! info "Disclosure status"
    A 2026-11 audit found security weaknesses in the ankerctl fork that it inherited from
    upstream. The fixes shipped in ankerctl 1.12.0 (2026-12-08), coordinated with upstream, and
    the audit is published ([report](../reviews/agy-audit/report.md),
    [`SECURITY.md`](https://github.com/doublegate/OctoPrint-RPi/blob/main/SECURITY.md)). This
    page describes the defenses in place.

## Trust boundaries

```mermaid
flowchart LR
    subgraph internet["Internet"]
        X["Everyone else"]
    end
    subgraph tailnet["Your tailnet"]
        D["Your devices"]
        O["Other tailnet services"]
    end
    subgraph pi["The Pi"]
        C["Caddy<br/>TLS · basic auth"]
        A["ankerctl<br/>loopback only · API key"]
    end
    subgraph lan["Home LAN"]
        P["M5 printer"]
    end
    X -. "no inbound route<br/>(Tailscale only)" .-> C
    D -- "HTTPS" --> C
    O -. "treated as untrusted" .-> C
    C -- "loopback" --> A
    A -- "PPPP, LAN" --> P
```

| Boundary | Defense in place |
|---|---|
| Internet → Pi | No ports forwarded; the Pi is reachable only over Tailscale. UFW allows SSH, HTTPS and PPPP replies. |
| Tailnet → Caddy | HTTPS with a publicly trusted certificate for the `ts.net` name; HTTP basic auth on every path except the two slicer paths. |
| Caddy → ankerctl | ankerctl listens on `127.0.0.1` only. |
| Any request → ankerctl writes | `ANKERCTL_API_KEY` required for every write; browser sessions bound to an HMAC fingerprint of the key. |
| Secrets at rest | `/etc/ankerctl.env` is `root:root 0600`; the config holds the printer keys and is `0600`. |
| Secrets in logs | Caddy's access log redacts the `apikey` parameter and the `X-Api-Key` header; the journal is in RAM. |
| Printer AP → Pi, LAN, tailnet (local broker only) | WPA2 AP for the printer alone; ufw allows only DHCP, DNS, NTP, MQTT and PPPP from the AP subnet and denies SSH and everything else on `wlan0`; routed traffic may reach the internet only, never private, link-local, CGNAT or the uplink's networks, enforced by ufw and by the `ankerctl_printer` table on its own; Mosquitto requires TLS and a login and confines each printer to its own topics ([Local MQTT broker](../operations/local-mqtt-broker.md)). |
| Resource exhaustion | Streaming upload path (1.11.2) with a 100 MB cap, `MemoryHigh`/`MemoryMax` on the service, hardware watchdog. |

## Assumptions

- Devices on your tailnet are yours, but **not every service they run is trusted**.
- The home LAN is trusted for the printer's PPPP traffic (video and file transfer).
- The AnkerMake cloud is trusted for login and, with the default broker, MQTT. With the local
  broker (opt-in, v1.18.0) it is out of the MQTT path; the printer still reaches it through
  the AP's NAT for app setup unless `--printer-ap-internet off`.

## Where it is going

- **v1.12.0** (released 2026-12-08): the audit's security findings fixed on a private track and
  released in coordination with upstream ([ADR 0002](../design/adr/0002-coordinated-disclosure.md)).
- **v1.17.0** (released 2026-12-12): a production WSGI server (gunicorn) behind Caddy.
- **v1.18.0** (live on the reference Pi, not released yet): the printer's MQTT traffic stays on
  the Pi (local broker).
- Every release: dependency advisories checked, secrets never in logs, `gitleaks` in CI.
