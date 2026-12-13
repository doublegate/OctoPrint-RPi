# Components

## On the Pi

| Component | What it is | Listens on | Managed by | Config |
|---|---|---|---|---|
| **ankerctl** | Python/Flask web UI and APIs, plus the `libflagship` protocol library (MQTT, PPPP, cloud HTTP API) | `127.0.0.1:4470` | `ankerctl.service` (user `pi`) | `/etc/ankerctl.env`, `~/.config/ankerctl/default.json` |
| **Caddy** | HTTPS reverse proxy: TLS, basic auth, access-log redaction | `:443`, `:80` (redirect) | `caddy.service` | `/etc/caddy/Caddyfile` |
| **tailscaled** | WireGuard mesh networking; issues the HTTPS certificate for the `ts.net` name | tailnet interface | `tailscaled.service` | `tailscale up` state |
| **OctoPrint** | installed (2.0.2), **disabled** until the connector plugin exists (phase 9b, v1.20.0) | `127.0.0.1:5000` when run | `octoprint.service` | `~/.octoprint/config.yaml` |
| **log2ram** | buffers `/var/log` in RAM, flushes daily | n/a | `log2ram.service`, `log2ram-daily.timer` | `/etc/log2ram.conf` |
| **journald** | system journal, kept in RAM (`Storage=volatile`, 32 MB cap) | n/a | systemd | `/etc/systemd/journald.conf.d/` |
| **watchdog** | systemd hardware watchdog: 15 s runtime, 2 min reboot | n/a | systemd | `/etc/systemd/system.conf.d/` |
| **UFW** | host firewall; allows SSH, HTTPS and PPPP's UDP replies | n/a | `ufw.service` | `/etc/ufw/` |

## ankerctl inside

```mermaid
flowchart LR
    subgraph web["Web layer (Flask)"]
        UI["Web UI<br/>static/ankersrv.js"]
        API["HTTP API<br/>/api/..."]
        WS["Websockets<br/>/ws/..."]
        OP["OctoPrint-style API<br/>/api/version, /api/files/local"]
    end
    subgraph svc["Services (background threads)"]
        MQ["MqttQueue<br/>printer state"]
        PP["PPPP<br/>video, file transfer"]
        FT["File transfer"]
        TL["Timelapse"]
        HA["Home Assistant<br/>MQTT discovery"]
        HS["History and filament<br/>SQLite"]
    end
    LIB["libflagship<br/>MQTT · PPPP · HTTP"]
    UI --> API & WS
    API & WS & OP --> svc
    svc --> LIB
```

- The **web layer** is one large Flask module today; phase 6 splits it into Blueprints.
- **Services** run in background threads managed by a `ServiceManager`; they hold the
  connections to the printer and the cloud.
- **libflagship** is generated from the protocol specification by `transwarp` and implements
  the M5's protocols: MQTT over TLS for state and commands, PPPP over UDP for video and files,
  and the AnkerMake cloud HTTP API for login and configuration.

## Off the Pi

| Component | Role | Notes |
|---|---|---|
| **AnkerMake M5** | the printer | publishes state to an MQTT broker; serves video and file transfer over PPPP on the LAN |
| **AnkerMake cloud** | login, configuration, the MQTT broker the printer connects to, firmware | replaced by a local broker in phase 8 |
| **Clients** | browser, slicer, desktop apps | all reach the Pi over Tailscale |
