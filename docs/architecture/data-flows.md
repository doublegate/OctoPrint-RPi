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
    P["M5 printer"] -- "MQTT over TLS" --> B["MQTT broker<br/>(AnkerMake cloud today,<br/>local broker after phase 8)"]
    B -- "MQTT over TLS" --> Q["ankerctl MqttQueue"]
    Q -- "/ws/mqtt websocket" --> UI["Web UI"]
    Q -- "MQTT discovery" --> HA["Home Assistant"]
    P -- "PPPP video (UDP, LAN)" --> V["ankerctl VideoQueue"]
    V -- "/ws/video, MJPEG" --> UI
```

Status and commands go **through an MQTT broker**, which today is Anker's cloud: that is the
dependency [cloud independence](../design/cloud-independence.md) removes. Video and file transfer
are direct on the LAN over PPPP and do not depend on the cloud.

## Configuration at startup

1. systemd starts `ankerctl.service` with `/etc/ankerctl.env` as its environment.
2. ankerctl loads `~/.config/ankerctl/default.json` (the account and printer keys fetched from
   the cloud) and the SQLite stores for history and filament.
3. Services connect to the MQTT broker and the printer, then the web server starts on
   `127.0.0.1:4470`.
