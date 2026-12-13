# Moving to a new SD card

A new SD card is built from scratch: a fresh Raspberry Pi OS image, then
`deploy/provision_ankerctl_host.py`. Two kinds of thing cannot be rebuilt that way: **secrets**
(keys, tokens, password hashes, the Wi-Fi password) and **accumulated data** (print history,
filament profiles, timelapses). `deploy/pi_state_transplant.py` carries exactly those from the
old card to the new one, encrypted, so the new card comes up as the same host.

## What it carries

| Category | What | Why |
|---|---|---|
| `ankerctl-env` | `/etc/ankerctl.env` | API key, Flask secret and settings: slicers and browsers keep working |
| `ankerctl-data` | `~pi/.config/ankerctl` | Printer keys and cloud token, camera token, Flask secret file, history and filament databases, timelapses, G-code archive (`--no-media` leaves the last two out). From ankerctl 1.19: the OctoPrint application keys, their HMAC secret and the UPnP UUID, so paired apps and Home Assistant keep working without pairing again (absent on older versions, then skipped). The secret files are installed `0600` for `pi` whatever the archive records |
| `caddy` | `/etc/caddy/Caddyfile` | The basic-auth password hash, which the provisioning script reuses |
| `ssh-host-keys` | `/etc/ssh/ssh_host_*_key{,.pub}` | The host keeps its SSH identity: no "host key changed" warning |
| `ssh-authorized` | `~pi/.ssh/authorized_keys` | Your SSH keys keep working |
| `tailscale` | `/var/lib/tailscale/tailscaled.state` | The same tailnet node, name, IP and HTTPS certificate, without logging in again |
| `wifi` | `/etc/NetworkManager/system-connections/*.nmconnection` | Wi-Fi profiles with their passwords |
| `logins` | password hashes of `pi` and `root`, `pi`'s groups | The same passwords on the new card |
| `broker` | `/etc/ankerctl-broker/state.env` and `ca.key` (root, `0600`), `/etc/mosquitto/ankerctl/ca.crt` (root, `0644`), `/etc/ankerctl-mqtt.password` (root, the service user's group, `0640`) | Only on hosts with the opt-in [local MQTT broker](local-mqtt-broker.md); absent files are skipped. The CA cannot be made again without the printer trusting a new one (see Notes) |
| `octoprint` | `~pi/.octoprint` | Only with `--with-octoprint` |

Every category can be left out with `--skip <category>`, or chosen with `--only <category>`.

## How it keeps the secrets safe

- The archive is encrypted with `gpg --symmetric --cipher-algo AES256`. The passphrase is asked
  twice (or read from a file readable only by its owner, `--passphrase-file`) and reaches gpg on a
  pipe, never on a command line.
- Plaintext is staged only in memory (`/dev/shm`) and removed afterwards. The tool prints paths,
  sizes and checksums, never contents.
- The import insists on a real, integrity-protected gpg decryption: an unencrypted file is
  refused.
- A SHA-256 manifest inside the archive is checked before anything is written; a damaged or
  altered archive is refused. Archive members that would escape the target directory are refused.
- The archive does not choose where files go or who owns them. Every path must match its
  category (for example only `/etc/ssh/ssh_host_*_key` for `ssh-host-keys`); owners and modes
  come from the category, with setuid, setgid, sticky and group/other write bits dropped;
  password hashes are accepted for `pi` and `root` only, and groups only from a fixed list.
- Files are written through directory handles that refuse symlinks, into exclusive `0600`
  temporary files that get their final mode and owner before they are renamed into place. A
  symlink planted at a target path is replaced, never written through.
- Every file the import replaces is kept as the hidden file `.<file>.bak-<time>` (hidden, so
  NetworkManager never loads a replaced Wi-Fi profile next to the restored one). The new file is
  written and synced completely before it replaces the old one in a single rename, so a failed
  write leaves the original in place.
- The archive is written with mode `0600`. Keep it off the card and out of any repository
  (`.gitignore` excludes `*.gpg` and `pi-state-*`).

!!! warning "One Tailscale identity, one card"
    After the import the new card **is** the old card's tailnet node. Never run both cards at the
    same time: power the old card off before the new one joins the network. The old card stays a
    rollback: swap it back in, with the new one out.

## Use

Copy `deploy/pi_state_transplant.py` to both cards (it needs only Python 3.9+ and `gpg`). On
the **old** card:

```sh
sudo python3 pi_state_transplant.py export --list   # what would go in; writes nothing
sudo python3 pi_state_transplant.py export          # writes ~pi/pi-state-<host>-<date>.tar.gpg
```

Copy the archive off the card (for example `scp <pi-host>:pi-state-*.tar.gpg .`) and keep it next
to your other backups. The export stages everything in RAM; if timelapses and the G-code archive
do not fit, it says so before asking for the passphrase, and `--no-media` leaves them out.

On the **new** card, after the first boot and before the provisioning script:

```sh
sudo python3 pi_state_transplant.py import pi-state-<host>-<date>.tar.gpg --dry-run
sudo python3 pi_state_transplant.py import pi-state-<host>-<date>.tar.gpg
```

Run the import over SSH on the LAN or at the local console, not over Tailscale SSH: on a card
where Tailscale already runs, the import stops `tailscaled` while it writes the node state, which
would cut that session.

The import stops `tailscaled`, `ankerctl` and `mosquitto` while it writes their files if they are running, and
starts them again afterwards (also when a write fails); services that were not running stay
stopped, and a service that will not stop aborts the import before anything is written. It
restarts SSH (if it runs) so the host keys take effect, reloads NetworkManager, and reloads Caddy
if it runs. Directories it has to create get the modes their readers need: `0755` (so the `caddy`
user reaches `/etc/caddy/Caddyfile`), `0700` for `~pi/.ssh`, `~pi/.config/ankerctl`,
`/var/lib/tailscale`, the NetworkManager connections and `/etc/ankerctl-broker`.

## Notes

- Databases are copied with SQLite's backup API, so a running ankerctl gives a consistent copy;
  stopping it first is not needed. If a database cannot be read consistently (locked, say), the
  export stops rather than copy a torn file. Stale `-wal`/`-shm` files next to a restored database
  are kept as backups, not replayed into it.
- The `pi` user must exist on the new card before the import (the first-boot configuration
  creates it): files owned by `pi` cannot be installed without it. For password hashes, a missing
  user is skipped with a warning.
- Backups the import leaves behind (`.<file>.bak-<time>`) are never exported again.
- A passphrase file must hold the passphrase on one line: gpg reads only the first.
- Groups that do not exist on the new card are left out; the rest are added to `pi`.
- The `broker` category carries only what cannot be rebuilt: the recorded settings (AP
  passphrase, the printer's MQTT login), the broker CA key and certificate, and ankerctl's broker
  password. The broker certificate, Mosquitto's password file and ACL, and the AP, DNS and
  Mosquitto configs are rendered again: after the import, run
  `provision_ankerctl_host.py --local-broker` on the new card; a broker certificate already on
  that card which the restored CA did not sign is reissued. If the service user has no group of
  its own name, ankerctl's broker password gets the user's primary group, never root's.
