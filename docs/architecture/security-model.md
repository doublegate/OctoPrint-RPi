# Security model

!!! info "Disclosure status"
    A 2026-11 audit found security weaknesses in the ankerctl fork that it inherited from
    upstream. Their details are held back until fixes ship in v1.12.0 and upstream has had them
    ([`SECURITY.md`](https://github.com/doublegate/OctoPrint-RPi/blob/main/SECURITY.md)). This
    page describes the defenses that are in place and the model the fixes work toward.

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
| Resource exhaustion | Streaming upload path (1.11.2) with a 100 MB cap, `MemoryHigh`/`MemoryMax` on the service, hardware watchdog. |

## Assumptions

- Devices on your tailnet are yours, but **not every service they run is trusted**.
- The home LAN is trusted for the printer's PPPP traffic (video and file transfer).
- The AnkerMake cloud is trusted for login and MQTT until phase 8 removes it from the path.

## Where it is going

- **v1.12.0**: the audit's security findings fixed on a private track and released in
  coordination with upstream ([ADR 0002](../design/adr/0002-coordinated-disclosure.md)).
- **v1.17.0**: a production WSGI server behind Caddy with proper proxy headers, and `Secure`
  cookies.
- **v1.18.0**: the printer's MQTT traffic stays on the LAN (local broker).
- Every release: dependency advisories checked, secrets never in logs, `gitleaks` in CI.
