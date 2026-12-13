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
| **Printer access point** | local broker only: WPA2 AP for the printer on `wlan0` (`10.207.0.1/24`) | `wlan0` | NetworkManager profile `ankerctl-printer-ap` | `/etc/ankerctl-broker/state.env` |
| **dnsmasq** | local broker only: DHCP and DNS for the AP; Anker's MQTT and time names answer with the Pi | `wlan0` (53, UDP 67) | `ankerctl-printer-dns.service` | rendered by the provisioning script |
| **nftables table `ankerctl_printer`** | local broker only: DNAT of TCP 8789 to the Pi, NAT to the internet, forward filter | n/a | `ankerctl-printer-nat.service` (after ufw); forwarding drop-in `/etc/sysctl.d/91-ankerctl-printer-ap.conf` | `/etc/ankerctl-broker/printer-nat.nft` |
| **chrony** | local broker only: time for the AP subnet | `wlan0` (UDP 123) | `chrony.service` | `/etc/chrony/conf.d/ankerctl-printer-ap.conf` |
| **Mosquitto** | local broker only: the MQTT broker for the printer and ankerctl; TLS, logins, per-printer ACL | `127.0.0.1:8789`, `10.207.0.1:8789` | `mosquitto.service`; certificate renewal `ankerctl-broker-cert.timer` | `/etc/mosquitto/conf.d/ankerctl-local-broker.conf` |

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

- The **web layer** is a set of Flask blueprints (split out of one 7,000-line module in v1.16.0),
  served by gunicorn from v1.17.0.
- **Services** run in background threads managed by a `ServiceManager`; they hold the
  connections to the printer and the cloud.
- **libflagship** is generated from the protocol specification by `transwarp` and implements
  the M5's protocols: MQTT over TLS for state and commands, PPPP over UDP for video and files,
  and the AnkerMake cloud HTTP API for login and configuration.

## Off the Pi

| Component | Role | Notes |
|---|---|---|
| **AnkerMake M5** | the printer | publishes state to an MQTT broker; serves video and file transfer over PPPP on the LAN, or on the Pi's access point with the local broker |
| **AnkerMake cloud** | login, configuration, the MQTT broker the printer connects to, firmware | the MQTT broker can be replaced by Mosquitto on the Pi (v1.18.0, opt-in; live on the reference Pi since 2026-12-12); login and the first key fetch still need it |
| **Clients** | browser, slicer, desktop apps | reach the Pi over Tailscale, or over the optional LAN site ([Caddy and slicer access](../operations/caddy-and-slicer-access.md)) |
