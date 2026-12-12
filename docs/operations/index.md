# Operations

Runbooks for keeping the Pi healthy. Every change to the host goes through the
[provisioning script](../infrastructure/provisioning.md) first.

| Page | Use it when |
|---|---|
| [Authentication and sessions](authentication-and-sessions.md) | a browser needs the API key again, or you rotate the key |
| [Caddy and slicer access](caddy-and-slicer-access.md) | setting up a slicer, or changing what Caddy exempts |
| [Logging and redaction](logging.md) | reading logs, or checking that no secret was logged |
| [Web server and stopping](web-server.md) | checking which server runs, or a stop that takes long |
| [Monitoring](monitoring.md) | wiring up health checks or Prometheus |
| [Disk space](disk-space.md) | limiting the G-code archive and timelapses on the SD card |
| [Backup and restore](backup-and-restore.md) | before an upgrade, or after losing the SD card |
| [The AnkerMake cloud is gone](cloud-gone.md) | the cloud is down for good, or the account stops working |
| [Local MQTT broker](local-mqtt-broker.md) | running the printer without Anker's cloud broker (opt-in), or switching back |
| [Upgrades and rollback](upgrades.md) | updating ankerctl, OctoPrint, the OS or this repository's scripts |
| [Troubleshooting](troubleshooting.md) | something is not working |

## Everyday commands

```sh
ssh <pi-host>                                   # your ~/.ssh/config alias for the Pi
systemctl status ankerctl caddy tailscaled       # health
journalctl -u ankerctl -f                        # ankerctl's log, live
journalctl -u caddy --since -1h -o cat           # Caddy's access log (JSON, secrets redacted)
sudo systemctl restart ankerctl                  # restart (clean shutdown: SIGTERM from 1.17, SIGINT before)
systemctl show ankerctl -p MemoryCurrent -p MemoryHigh -p MemoryMax
```
