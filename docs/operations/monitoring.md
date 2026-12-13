# Monitoring

ankerctl 1.17 adds two read-only monitoring endpoints beside the existing liveness check. The
examples here read the API key on the Pi and hand it to `curl` through standard input, so the key
never appears on a command line, in the shell history or on the screen.

| Endpoint | Auth | Answers |
|---|---|---|
| `GET /api/health` | none | `{"status": "ok"}` with 200 while the web server runs (liveness) |
| `GET /api/health/details` | `X-Api-Key` | 200 when ankerctl is configured and running, 503 (`not_configured`, `stopping`) otherwise; services, per-printer MQTT state and message age, temperatures, disk space, memory and threads |
| `GET /metrics` | `X-Api-Key` | the same figures in the Prometheus text format (`ankerctl_up`, `ankerctl_ready`, `ankerctl_printer_*`, `ankerctl_disk_free_bytes{volume}` and more) |

A printer that is switched off does not make `/api/health/details` answer 503: watch
`printers.<index>.mqtt` and `last_message_age_sec` (or
`ankerctl_printer_mqtt_last_message_age_seconds`) for that; from 1.18, `printers.<index>.online`
is true while the last message is under 60 s old. Also from 1.18, `mqtt_broker` names the broker
in use (`mode` `cloud` or `local`, its host, port and CA file, and an `error` when a local
setting is missing or refused), the same data as the Setup tab's "Printer MQTT Broker" card
([Local MQTT broker](local-mqtt-broker.md)). Printers are named by index and disks
by role (`config`, `captures`), never by serial number, address or path. The fork's
[configuration reference](https://github.com/doublegate/ankermake-m5-protocol/blob/main/docs/agents/configuration.md)
lists every field and metric.

## No Caddy exemption

Caddy exempts only `/api/version`, the slicer's header-gated upload and `/ws/*` from its basic auth
([Caddy and slicer access](caddy-and-slicer-access.md)). The monitoring endpoints get no
exemption: through Caddy they need the basic-auth password **and** the API key. Scrape them on the
Pi itself, at `127.0.0.1:4470`, where only the API key is needed.

## Checking by hand on the Pi

```sh
curl -s http://127.0.0.1:4470/api/health                     # {"status": "ok"}
sudo sed -n 's/^ANKERCTL_API_KEY=/X-Api-Key: /p' /etc/ankerctl.env \
  | curl -s -H @- http://127.0.0.1:4470/api/health/details | python3 -m json.tool
sudo sed -n 's/^ANKERCTL_API_KEY=/X-Api-Key: /p' /etc/ankerctl.env \
  | curl -s -H @- http://127.0.0.1:4470/metrics | grep -E '^ankerctl_(up|ready|disk_free)'
```

`curl -H @-` reads the header from standard input. Without the header the two endpoints answer 401.

## Prometheus on the Pi

A Prometheus (or Grafana Alloy) on the Pi scrapes the loopback port and reads the key from a file
only it can read:

```sh
sudo install -d -m 0750 -o root -g prometheus /etc/prometheus
sudo sh -c "sed -n 's/^ANKERCTL_API_KEY=//p' /etc/ankerctl.env > /etc/prometheus/ankerctl-api-key"
sudo chown root:prometheus /etc/prometheus/ankerctl-api-key
sudo chmod 0640 /etc/prometheus/ankerctl-api-key
```

```yaml
scrape_configs:
  - job_name: ankerctl
    static_configs:
      - targets: ["127.0.0.1:4470"]
    http_headers:
      X-Api-Key:
        files: ["/etc/prometheus/ankerctl-api-key"]
```

Rotating the API key ([Authentication and sessions](authentication-and-sessions.md)) means
rewriting that file. A scraper on another machine goes through Caddy and needs `basic_auth` in the
job as well; on a Pi 3B, an uptime checker that polls `/api/health/details` every minute or two
costs less than a full Prometheus.
