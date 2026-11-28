# Backup and restore

## What matters

| Item | Where | Why it matters |
|---|---|---|
| **Printer and account keys** | `~/.config/ankerctl/default.json` | issued by the AnkerMake cloud; without the cloud they cannot be fetched again |
| Print history, filament profiles | `~/.config/ankerctl/history.db`, `filament.db` | your data |
| Secrets | `/etc/ankerctl.env` (`FLASK_SECRET_KEY`, `ANKERCTL_API_KEY`) | keep browser sessions and slicer settings valid across a rebuild |
| Caddy password | the bcrypt hash in `/etc/caddy/Caddyfile`; the plain password in your password manager | the provisioning script reuses the hash |
| OctoPrint | `~/.octoprint/` | account and settings (backed up before the 2.0 upgrade in `~/octoprint-backup-2026-11-28/`) |

Everything else is rebuilt by the provisioning script.

## Today: a manual, encrypted copy

Until v1.13.0 adds `ankerctl config export`, take an encrypted copy off the Pi. Stop ankerctl
first so the SQLite files are consistent:

```sh
ssh -t <pi-host> 'sudo systemctl stop ankerctl && tar -C ~/.config -czf - ankerctl \
  && sudo systemctl start ankerctl' | age -p > ankerctl-config-$(date +%F).tar.gz.age
```

Store the passphrase in your password manager. Restore by decrypting and unpacking into
`~/.config/` on the new host, then copying `/etc/ankerctl.env` back (it is root-only, so copy it
with `sudo` on both sides) before starting the service.

!!! danger "The cloud-issued keys are the one thing you cannot recreate"
    Anker has stopped making 3D printers. If the AnkerMake cloud shuts down, the MQTT key and PPPP
    identity in `default.json` can no longer be fetched. Keep at least one encrypted copy off the
    Pi now ([cloud independence](../design/cloud-independence.md)).

## From v1.13.0: export and import

```sh
ankerctl config export --output backup.tar.age      # config + consistent SQLite snapshots
ankerctl config import --input backup.tar.age        # no cloud call; keeps the old config
```

The same is available in the web UI's Setup tab. Design: [cloud independence](../design/cloud-independence.md).
