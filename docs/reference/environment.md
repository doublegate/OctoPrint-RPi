# Environment variables

ankerctl reads its settings from `/etc/ankerctl.env` (`root:root`, mode `0600`), loaded by
`ankerctl.service` through `EnvironmentFile=`. The provisioning script's `ankerctl-env` task
writes it; secrets are generated once and kept on re-runs. Names only below; never commit values.

| Variable | Reference value | Effect |
|---|---|---|
| `FLASK_HOST` | `127.0.0.1` | bind address; keep it on loopback behind Caddy |
| `FLASK_PORT` | `4470` | web server port |
| `ANKERCTL_TRUST_PROXY` | `true` | from 1.12: trust Caddy's `X-Forwarded-*` headers (one hop), so the session cookie is HTTPS-only and the wrong-key lockout (10 per minute per client, never for signed-in browsers) applies per client; set it only when ankerctl is reachable solely through the proxy |
| `FLASK_SECRET_KEY` | *generated secret* | signs session cookies; changing it logs out every browser |
| `FLASK_PERMANENT_SESSION_LIFETIME` | *unset* (365 days) | browser login lifetime in seconds |
| `ANKERCTL_API_KEY` | *generated secret* | required for every write and for slicers; changing it logs out every browser and needs the slicer updated |
| `ANKERCTL_DEV_MODE` | `false` | enables the Debug tab and debug endpoints; keep off |
| `PRINTER_INDEX` | `0` | default printer when several are configured |
| `UPLOAD_MAX_MB` | `100` | largest accepted upload; measured on a Pi 3B with 1.11.2 (peak ~1.5x the file), below ankerctl's default of 512 |
| `UPLOAD_RATE_MBPS` | default | transfer rate to the printer (5, 10, 25, 50, 100) |
| `PRINT_HISTORY_RETENTION_DAYS` | default (90) | history retention |
| `PRINT_HISTORY_MAX_ENTRIES` | default (500) | history row cap |
| `TIMELAPSE_ENABLED` | `true` | automatic timelapse capture (needs ffmpeg) |
| `TIMELAPSE_INTERVAL_SEC`, `TIMELAPSE_MAX_VIDEOS`, `TIMELAPSE_SAVE_PERSISTENT`, `TIMELAPSE_CAMERA_SOURCE`, `TIMELAPSE_CAPTURES_DIR` | set | timelapse behavior and storage location |
| `HA_MQTT_ENABLED` | set | Home Assistant MQTT discovery; `HA_MQTT_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_DISCOVERY_PREFIX`, `_TOPIC_PREFIX` when enabled |
| `APPRISE_ENABLED` | set | notifications through Apprise; `APPRISE_SERVER_URL`, `APPRISE_KEY` when enabled |
| `ANKERCTL_WEB_THREADS` | *unset* (32) | from 1.17: gunicorn's request threads; each open websocket or camera stream holds one |
| `ANKERCTL_LOG_DIR` | *unset* | file logging; left unset on the Pi, where the journal is the log sink. From 1.17 ankerctl rotates its own files (`ANKERCTL_LOG_MAX_MB`, `ANKERCTL_LOG_BACKUPS`) when it is set |
| `PRINT_HISTORY_MAX_ARCHIVE_MB`, `TIMELAPSE_MAX_STORAGE_MB`, `ANKERCTL_MIN_FREE_MB`, `TIMELAPSE_KEEP_RAW_FRAMES` | *unset* (ankerctl's defaults: no quotas, 64 MB free, frames kept) | from 1.17: opt-in disk limits, written only when chosen with the provisioning script's flags ([Disk space](../operations/disk-space.md)) |
| `ANKERCTL_MQTT_BROKER`, `ANKERCTL_MQTT_LOCAL_HOST`, `ANKERCTL_MQTT_LOCAL_PORT`, `ANKERCTL_MQTT_LOCAL_CA_CERT`, `ANKERCTL_MQTT_LOCAL_USERNAME`, `ANKERCTL_MQTT_LOCAL_PASSWORD_FILE` | *unset* (Anker's cloud broker) | from 1.18, opt-in: `local`, `127.0.0.1`, `8789`, `/etc/mosquitto/ankerctl/ca.crt`, `ankerctl` and `/etc/ankerctl-mqtt.password` (ankerctl's own broker login, never the cloud credentials), written only with the provisioning script's `--local-broker` and removed by `--cloud-broker` ([Local MQTT broker](../operations/local-mqtt-broker.md)). Names from the fork's `cli/broker.py`; `ANKERCTL_MQTT_CA_CERT` stays the cloud path's override |

!!! note "Precedence"
    Today a value saved in ankerctl's config file can shadow the same setting in the environment.
    v1.12.0 reports such shadowing and adds an opt-in for environment-first precedence; v2.0.0 makes
    environment-first the default.

The fork's `.env.example` and README list every variable ankerctl understands; v1.16.0 generates
that list from the code so it cannot drift.
