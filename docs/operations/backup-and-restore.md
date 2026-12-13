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

## With ankerctl 1.13.0 or later: export and import

```sh
ankerctl config export --output ankerctl-backup.zip --encrypt   # config, keys, history, filament
ankerctl config import --input ankerctl-backup.zip               # no network call
```

- The archive holds the configuration (with the cloud-issued printer keys), `history.db` and
  the filament profiles, created with mode 0600; the databases are copied with SQLite's
  online backup API, so an export while printing is consistent.
- `--encrypt` uses AES-256-GCM with a scrypt-derived key; the passphrase is prompted for or
  read from `ANKERCTL_BACKUP_PASSPHRASE`. Store it in your password manager.
- `import` refuses to replace an existing configuration without confirmation (`--yes` skips
  it) and first archives the replaced one to `backups/pre-import-<time>.zip`.
- The web UI has both under **Setup -> Account -> Backup and Restore**; web exports are always
  encrypted and need an API key to be set.
- Copy `/etc/ankerctl.env` separately (root-only, `sudo` on both sides): it holds the API key
  and is not part of the archive.
- Export again after the printer's MQTT key changes (setting it up again through the Anker app
  rotates it, see [The AnkerMake cloud is gone](cloud-gone.md)): an older archive holds a key
  the printer no longer uses.
- With the [local broker](local-mqtt-broker.md), the broker's CA, its settings and ankerctl's
  broker password live outside the archive, under `/etc`; the
  [state transplant](state-transplant.md)'s `broker` category carries them to a new card.

If the cloud is already gone, see [The AnkerMake cloud is gone](cloud-gone.md). Design:
[cloud independence](../design/cloud-independence.md).

## Before 1.13.0: a manual, encrypted copy

On older ankerctl, take an encrypted copy off the Pi by hand. Stop ankerctl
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
