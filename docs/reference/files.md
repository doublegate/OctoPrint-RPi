# Files on the Pi

| Path | Owner, mode | Contents | Back up? |
|---|---|---|---|
| `/home/pi/ankerctl/` | `pi` | the ankerctl fork checkout and its `.venv` | no (re-clone) |
| `/home/pi/.config/ankerctl/default.json` | `pi`, `0600` | account and **cloud-issued printer keys** | **yes** |
| `/home/pi/.config/ankerctl/history.db`, `filament.db` | `pi` | print history, filament profiles (SQLite, WAL) | yes |
| `/home/pi/.config/ankerctl/flask_secret.key` | `pi`, `0600` | fallback session key when `FLASK_SECRET_KEY` is unset | if used |
| `/home/pi/.config/ankerctl/camera_token.key` | `pi`, `0600` | camera-only credential for URL-authenticated clients (Home Assistant camera) | yes |
| `/home/pi/.config/ankerctl/octoprint_app_keys.json` | `pi`, `0600` | OctoPrint application keys ([ADR 0014](../design/adr/0014-octoprint-api-keys-and-scopes.md)): keyed hashes with name and scopes, never a key itself (ankerctl 1.19+) | yes, or pair every app again |
| `/home/pi/.config/ankerctl/octoprint_app_keys.secret` | `pi`, `0600` | the HMAC secret of those hashes; without it every application key is void (ankerctl 1.19+) | yes, with the key store |
| `/home/pi/.config/ankerctl/octoprint_upnp_uuid` | `pi`, `0600` after a transplant | the installation's UUID, Home Assistant's unique ID for the OctoPrint integration (ankerctl 1.19+) | yes, or Home Assistant sees a new device |
| `/home/pi/.config/ankerctl/captures/` | `pi` | timelapse captures (relocatable) | optional |
| `/etc/ankerctl.env` | `root`, `0600` | settings and secrets | **yes** |
| `/etc/systemd/system/ankerctl.service` | `root` | the hardened unit | no (rendered) |
| `/etc/caddy/Caddyfile` | `root` | site config; holds the basic-auth **hash** | no (rendered; the hash is reused) |
| `/etc/ankerctl-broker/` | `root`, `0700` | local broker only: `state.env` (`0600`: AP passphrase, the printer's MQTT login) and the broker CA key | **yes**, if the local broker is used |
| `/etc/mosquitto/ankerctl/` | `root`; `server.key` and `passwd` `root:mosquitto` `0640` | local broker only: broker certificate, CA certificate (public), password hashes, ACL | no (rendered from the state) |
| `/etc/ankerctl-mqtt.password` | `root:<service group>`, `0640` | local broker only: ankerctl's own broker password | yes, if the local broker is used |
| `/etc/NetworkManager/system-connections/ankerctl-printer-ap.nmconnection` | `root`, `0600` | local broker only: the printer access point (holds the passphrase) | no (rendered) |
| `/boot/firmware/cmdline.txt` | `root` | kernel command line, incl. `cgroup_enable=memory` | no (documented) |
| `/etc/systemd/journald.conf.d/`, `/etc/systemd/system.conf.d/` | `root` | volatile journal; watchdog | no (rendered) |
| `/home/pi/provision_ankerctl_host.py` | `pi` | the provisioning script (copy of `deploy/` in this repository) | no |
| `/home/pi/.octoprint/` | `pi` | OctoPrint 2.0 config and data (bookworm card only; not on the trixie card until v1.20.0) | yes |
| `/opt/octopi/oprint/` | `pi` | OctoPrint's virtualenv (bookworm card only) | no (reinstall) |

The [state transplant](../operations/state-transplant.md) carries everything under
`/home/pi/.config/ankerctl/` (its `ankerctl-data` category) to a new card.

Backups the provisioning script and upgrades leave behind are timestamped next to the original
(`*.bak.<timestamp>`, `*.bak-<date>`), and the OctoPrint upgrade backup is in
`~/octoprint-backup-2026-11-28/`.
