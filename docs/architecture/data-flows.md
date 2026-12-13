# Request and data flows

## A browser session

The first visit carries the API key once; after that a cookie does the work.

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant C as Caddy (:443)
    participant A as ankerctl (127.0.0.1:4470)
    B->>C: GET /?apikey=KEY (over Tailscale)
    C-->>B: 401 Basic realm
    B->>C: GET /?apikey=KEY + Authorization: Basic
    C->>A: GET /?apikey=KEY
    A-->>C: 302 to /, Set-Cookie: session (365 days, bound to the key)
    C-->>B: 302 (access log shows apikey=REDACTED)
    B->>C: POST /api/... with cookie + Basic
    C->>A: POST /api/... with cookie
    A-->>B: 200
```

The session cookie lasts a year and is renewed on every visit. It stores an HMAC fingerprint of
the API key, never the key itself, so changing `ANKERCTL_API_KEY` logs out every browser
([Authentication and sessions](../operations/authentication-and-sessions.md)).

## A slicer upload

```mermaid
sequenceDiagram
    autonumber
    participant S as OrcaSlicer
    participant C as Caddy
    participant A as ankerctl
    participant P as M5 printer
    S->>C: GET /api/version
    C->>A: (exempt from basic auth)
    A-->>S: {"server": "1.9.0", "text": "OctoPrint 1.9.0"}
    S->>C: POST /api/files/local, X-Api-Key, multipart G-code
    C->>A: (exempt from basic auth, size capped)
    A->>A: check API key, patch G-code metadata
    A->>P: file transfer over PPPP (LAN, UDP)
    A->>P: start print over MQTT (if requested)
    A-->>S: 201 / 200
```

## Live printer state

```mermaid
flowchart LR
    P["M5 printer"] -- "MQTT over TLS" --> B["MQTT broker<br/>(AnkerMake cloud by default,<br/>Mosquitto on the Pi opt-in)"]
    B -- "MQTT over TLS" --> Q["ankerctl MqttQueue"]
    Q -- "/ws/mqtt websocket" --> UI["Web UI"]
    Q -- "MQTT discovery" --> HA["Home Assistant"]
    P -- "PPPP video (UDP, LAN or AP)" --> V["ankerctl VideoQueue"]
    V -- "/ws/video, MJPEG" --> UI
```

Status and commands go **through an MQTT broker**. By default that is Anker's cloud: the
dependency [cloud independence](../design/cloud-independence.md) removes. Video and file transfer
are direct over PPPP and do not depend on the cloud.

## The MQTT path: cloud broker or local broker

```mermaid
flowchart LR
    subgraph cloudpath["Cloud broker (default)"]
        P1["M5 on the home Wi-Fi"] -- "MQTT/TLS 8789" --> K["Anker's broker<br/>make-mqtt.ankermake.com"]
        A1["ankerctl"] -- "MQTT/TLS 8789<br/>(cloud-issued login)" --> K
    end
    subgraph localpath["Local broker (opt-in, v1.18.0)"]
        P2["M5 on the Pi's AP<br/>(wlan0, 10.207.0.11)"] -- "DNS: Anker's MQTT name?" --> D["dnsmasq<br/>answers 10.207.0.1"]
        P2 -- "MQTT/TLS 8789<br/>(to 10.207.0.1, or Anker's<br/>broker address)" --> N["nftables ankerctl_printer<br/>DNAT to the Pi"]
        N --> M["Mosquitto :8789<br/>local CA, logins, ACL"]
        A2["ankerctl"] -- "MQTT/TLS 127.0.0.1:8789<br/>(own broker account)" --> M
    end
```

With the cloud broker, the printer and ankerctl both connect out to Anker's broker, and the
printer is on the home network. With the [local broker](../operations/local-mqtt-broker.md), the
printer joins an access point on the Pi's `wlan0`. `dnsmasq` answers its lookups for Anker's MQTT
names with the Pi's AP address, and because the firmware falls back to Anker's broker **by
address** when the name does not answer, the `ankerctl_printer` table also rewrites TCP 8789 from
the AP subnet to any address onto the Pi. Mosquitto presents a certificate from a local CA that
carries Anker's MQTT names (the printer checks only the host name), and ankerctl connects to the
same Mosquitto over loopback with an account of its own. Everything else the printer sends
(app setup, other Anker services) is masqueraded out of the Pi's uplink to the internet only;
the home LAN and the tailnet stay unreachable from the AP
([ADR 0011](../design/adr/0011-printer-access-point-for-the-local-broker.md),
[ADR 0012](../design/adr/0012-printer-ap-internet-and-mqtt-redirect.md)). PPPP (camera, files)
runs between ankerctl and the printer over `wlan0`.

## Configuration at startup

1. systemd starts `ankerctl.service` with `/etc/ankerctl.env` as its environment.
2. ankerctl loads `~/.config/ankerctl/default.json` (the account and printer keys fetched from
   the cloud) and the SQLite stores for history and filament.
3. Services connect to the MQTT broker and the printer, then the web server starts on
   `127.0.0.1:4470`.
