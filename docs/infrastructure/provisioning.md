# Provisioning script

[`deploy/provision_ankerctl_host.py`](https://github.com/doublegate/OctoPrint-RPi/blob/main/deploy/provision_ankerctl_host.py)
turns a Raspberry Pi into a hardened ankerctl host. It builds everything **around** ankerctl
(units, proxy, logging, watchdog, firewall, remote access) and, with `--install-ankerctl`, also
clones ankerctl at a chosen ref and builds its virtualenv, so a freshly flashed card needs no
manual steps.

- **Raspberry Pi OS bookworm and trixie**, 32-bit (`armhf`) or 64-bit. The release is read from
  `/etc/os-release`; Tailscale and log2ram come from the repository suite that matches it.
- **Standard library only**, Python 3.9+; runs on the Pi's system Python.
- **Idempotent**: files are rewritten only when their content differs; generated secrets and
  the Caddy password hash are read back, never regenerated.
- **Safe**: every overwrite leaves a timestamped `.bak`; `--dry-run` changes nothing and needs no
  root.
- **Ordered**: packages before the units that need them, the env file before the service, the
  service before the proxy.

## Tasks, in order

| Task | What it does |
|---|---|
| `preflight` | checks the host model, the Python version, the service user and the ankerctl checkout (a missing checkout is fine with `--install-ankerctl`) |
| `prune-octoprint` | disables the OctoPi services that cannot drive an M5 (OctoPrint's own service, webcamd, streamer_select); skipped where there is no systemd |
| `packages` | installs ffmpeg, git, python3-venv, ustreamer and supporting utilities |
| `ankerctl-install` | only with `--install-ankerctl`: clones the fork (or fetches an existing clean checkout, which keeps its own `origin`), checks out `--ankerctl-ref` (a branch name means the fetched `origin/<branch>`), and builds `.venv` with the service user's `python3`, installing `requirements.lock` when the checked-out release has one (the exact versions CI tested) and `requirements.txt` otherwise. A lock with hashes (ankerctl 1.17 on) is installed in pip's hash-checking mode from wheels only, piwheels first and PyPI second (`pip install --only-binary=:all: --require-hashes --index-url https://www.piwheels.org/simple --extra-index-url https://pypi.org/simple -r requirements.lock`, as the fork's armv7 CI job), so a wheel that does not match its pinned hash is refused and no package build code runs; a lock without hashes (1.14 to 1.16) installs as before. Everything runs as the service user, never as root. The ref's `requires-python` is read **before** the checkout changes, so a ref that needs a newer Python (v1.14.0 needs 3.13 on a bookworm card) is refused with the deployed checkout untouched. A checkout with local changes is refused. Already at the ref with a matching venv: nothing is reinstalled. A venv built for another Python minor version is moved next to the checkout (`.ankerctl-venv.bak.<time>`) and rebuilt. After a change, a running `ankerctl.service` is restarted |
| `ankerctl-env` | writes `/etc/ankerctl.env` (`0600`) with persistent `FLASK_SECRET_KEY` and `ANKERCTL_API_KEY`, and the opt-in disk limits (see [Disk space](../operations/disk-space.md)) when they are chosen; limits recorded by an earlier run are kept. `ANKERCTL_LOG_DIR` stays unset (logs go to the journal) and no logrotate file is installed. No value is ever printed |
| `ankerctl-service` | renders the hardened `ankerctl.service` and restarts ankerctl so it runs on it. The web server and stop signal follow the checkout's version (table below); the limits (`MemoryHigh=448M`, `MemoryMax=640M`, `CPUQuota=300%`, `TasksMax=256`) and the sandboxing (`UMask=0077`, `ProtectKernelModules`, `LockPersonality` and the rest) are the same for every release |
| `caddy` | installs Caddy and renders the Caddyfile (TLS, basic auth, slicer exemption, log redaction, shared by every site); the `/ws/*` exemption only when the ankerctl checkout is 1.12 or later; with `--lan-site`, a LAN site on Caddy's local CA and a copy of its root at `/etc/caddy/local-ca-root.crt` |
| `journald` | keeps the journal in RAM with a 32 MB cap |
| `log2ram` | buffers `/var/log` in RAM, flushed daily; installed from azlux's suite for the running release and pinned there (`/etc/apt/preferences.d/log2ram-azlux`, priority 1001) |
| `watchdog` | enables the BCM2835 hardware watchdog through systemd (on trixie this drop-in overrides the image's own `40-rpi-enable-watchdog.conf`) |
| `sysctl` | writes `/etc/sysctl.d/90-ankerctl.conf` (`vm.min_free_kbytes = 16384`); trixie no longer reads `/etc/sysctl.conf` |
| `cgroup` | adds `cgroup_enable=memory` to `/boot/firmware/cmdline.txt` so the unit's memory limits are enforced; takes effect after a reboot |
| `ssh` | writes `/etc/ssh/sshd_config.d/10-ankerctl.conf` (read before cloud-init's `50-cloud-init.conf`; sshd keeps the first value): `PermitRootLogin no`, `X11Forwarding no`. Password logins are left to the system unless `--ssh-password-fallback` is given; then `PasswordAuthentication yes` is set on purpose (a later run without either flag keeps it; `--no-ssh-password-fallback` removes it), overriding Imager's "public-key only" (a fallback login, traded against password guessing wherever port 22 is reachable). Checked with `sshd -t` before the reload; on failure the previous state is restored. Skipped without openssh-server |
| `wifi-powersave` | writes `/etc/NetworkManager/conf.d/90-ankerctl-wifi-powersave.conf` (`wifi.powersave = 2`; power saving drops and delays packets on the Pi 3B) and runs `nmcli general reload conf`, which keeps connections up; it applies at the next Wi-Fi activation, at the latest after a reboot |
| `firewall` | adds UFW rules for SSH, HTTPS and UDP from each printer (any source port, to the ephemeral range; addresses read from ankerctl's config, no PPPP rule until one is configured); turns UFW on only with `--enable-firewall` |
| `tailscale` | installs Tailscale (only with `--install-tailscale`) from `pkgs.tailscale.com/stable/raspbian` on 32-bit Raspberry Pi OS or `.../debian` on 64-bit, for the running release |
| `tailscale-cert` | whenever tailscaled is installed: sets `TS_PERMIT_CERT_UID=caddy` in `/etc/default/tailscaled` exactly once (left alone when already right), so Caddy can fetch the `*.ts.net` certificate, then restarts tailscaled and reloads Caddy. Restarting tailscaled ends a Tailscale SSH session: run it over the LAN or the console |
| `backup` | nightly backup of `~/.config/ankerctl` (only with `--backup-dir`): archives are created `0600` but **not encrypted**, so the destination must be trusted |
| `verify` | reports service health and the remaining manual steps |

### Local MQTT broker tasks (opt-in)

Not in the default list: `--local-broker` inserts them ahead of `ankerctl-env` and moves the
`firewall` task ahead of them (SSH is allowed, and ufw enabled with `--enable-firewall`, before
the AP exists), and `--only` can
name them only together with `--local-broker`. A run without the flag renders exactly what
v1.17.0 rendered (a test compares the task list and `/etc/ankerctl.env` with golden copies).
Design: [ADR 0011](../design/adr/0011-printer-access-point-for-the-local-broker.md); runbooks:
[Local MQTT broker](../operations/local-mqtt-broker.md).

| Task | What it does |
|---|---|
| `printer-firewall` | ufw rules on the AP interface, comment `ankerctl printer-ap`: DHCP, DNS, NTP, MQTT (8789) and PPPP (UDP to the ephemeral range, tailscaled's port denied ahead of it) from the AP subnet, then SSH and everything else inbound on the interface denied, all inserted ahead of the global SSH/HTTPS allows; routed traffic in and out of the interface denied. Runs first in the group, before the AP exists; turns ufw on only with `--enable-firewall`, and only when the `firewall` task's SSH rule already exists; otherwise it leaves ufw to the `firewall` task, which allows SSH first (it adds no SSH rule of its own). Without ufw it is skipped, except with `--broker-printer-auth anonymous`, where it fails |
| `printer-ap` | a NetworkManager access point for the printer on `wlan0` (`/etc/NetworkManager/system-connections/ankerctl-printer-ap.nmconnection`, `0600`): WPA2-PSK, CCMP only, band `bg`, manual IPv4 on the AP subnet (no `shared` mode, so no NAT or forwarding), IPv6 off. Refuses the interface that carries the default route and a subnet that overlaps another interface. The passphrase is generated once (or read from `--printer-ap-psk-file`), recorded in `/etc/ankerctl-broker/state.env` (`0600`) and never printed |
| `printer-dns` | `dnsmasq` from `dnsmasq-base` under its own unit `ankerctl-printer-dns.service`, bound to the AP interface: DHCP (no router option; a reserved address with `--printer-mac`) and DNS answering Anker's MQTT names and the printer's time-server names with the Pi's AP address, NXDOMAIN for everything else, nothing forwarded. The config (`/etc/dnsmasq.d-available/ankerctl-printer-ap.conf`) is checked with `dnsmasq --test` before every start |
| `printer-time` | installs `chrony` (it replaces `systemd-timesyncd` as the Pi's own time client) and adds `/etc/chrony/conf.d/ankerctl-printer-ap.conf`: serve time to the AP subnet only, bound to the AP interface |
| `mosquitto` | OPS-19: installs Mosquitto and adds `/etc/mosquitto/conf.d/ankerctl-local-broker.conf`: TLS-only listeners on `127.0.0.1:8789` and the AP address, each also bound to its interface (`bind_interface lo` / `wlan0`), no anonymous clients, password file and ACL in `/etc/mosquitto/ankerctl/`. A local CA (RSA, 10 years, key in `/etc/ankerctl-broker/`, root only) issues the broker certificate (397 days; Anker's two MQTT names, `localhost`, `127.0.0.1`, the AP address); the weekly `ankerctl-broker-cert.timer` renews it within 30 days of expiry. ankerctl gets its own account `ankerctl` (password generated once into `/etc/ankerctl-mqtt.password`, `0640` root:service group, never the cloud credentials), the printer's login comes from `--broker-printer-credentials`; passwords are stored as PBKDF2-SHA512 hashes, never printed or passed on a command line. The password file is rewritten whenever a user or a password changes (each stored hash is verified against the current password), so a rotated login takes effect on the next run. With `--broker-printer-auth anonymous` the task refuses to run unless ufw is active and holds the AP's MQTT rule |

`--cloud-broker` is the one-step switch back: it stops and disables Mosquitto, the AP's DNS/DHCP
and the renewal timer, takes the AP down (autoconnect off), removes the chrony drop-in and the
ufw rules, then runs `ankerctl-env` (without the broker lines) and `ankerctl-service`. Files and
recorded settings stay, so `--local-broker` restores the same AP and CA.

## Options

| Option | Default | Meaning |
|---|---|---|
| `--dry-run` | off | print every action, change nothing |
| `--yes`, `-y` | off | no per-task confirmation |
| `--list` | | list the tasks and exit |
| `--only A,B` / `--skip A,B` | all | select tasks |
| `--ankerctl-dir` | `/home/pi/ankerctl` | the ankerctl checkout |
| `--service-user` | `pi` | the account ankerctl runs as |
| `--hostname` | the site already in `/etc/caddy/Caddyfile`, else `printer.lan` | Caddy's site name: use `<pi-host>.<tailnet>.ts.net`. A re-run without it keeps the existing name |
| `--lan-site ADDR[,ADDR]`, `--lan-cidr CIDR` | the LAN site already in the Caddyfile, else none | an optional second Caddy site for LAN devices without Tailscale: local CA certificate, only the given private network, the same auth rules ([details](../operations/caddy-and-slicer-access.md#from-the-lan-without-tailscale-optional)). `--no-lan-site` removes it |
| `--lan-auth basic\|ankerctl`, `--lan-ca caddy\|pi` | the recorded choice, else `basic` and `caddy` | the LAN site's sign-in (Caddy's password, or ankerctl's own sign-in only) and certificate (Caddy's internal CA, or this Pi's own CA name-constrained to the LAN addresses, renewed by a weekly timer) ([details](../operations/caddy-and-slicer-access.md#options-for-the-slicers-device-view-and-browsers)) |
| `--octoprint-pairing`, `--no-octoprint-pairing` | the recorded choice, else off | with ankerctl 1.19+, let OctoPrint's app-key pairing endpoints past Caddy's password, for Home Assistant; ankerctl still answers them only inside a pairing window a signed-in user opened ([details](../operations/caddy-and-slicer-access.md#pairing-is-opt-in)) |
| `--captures-dir`, `--backup-dir` | none | relocate timelapse captures; enable nightly backups |
| `--log2ram-size` | `40M` | size of the `/var/log` tmpfs |
| `--enable-firewall`, `--install-tailscale`, `--install-ankerctl` | off | opt-in tasks |
| `--ssh-password-fallback`, `--no-ssh-password-fallback` | keep the existing choice (off on a new host) | turn the SSH password fallback on or off (see the `ssh` task) |
| `--ankerctl-repo` | the doublegate fork | git URL `ankerctl-install` clones |
| `--ankerctl-ref` | `main` | tag, branch or commit `ankerctl-install` checks out |
| `--history-archive-max-mb MB` | not set | `PRINT_HISTORY_MAX_ARCHIVE_MB`: most MB of uploaded G-code kept for reprinting (`0`: no quota) |
| `--timelapse-max-storage-mb MB` | not set | `TIMELAPSE_MAX_STORAGE_MB`: most MB of timelapse media per printer (`0`: no quota) |
| `--min-free-mb MB` | not set | `ANKERCTL_MIN_FREE_MB`: free space ankerctl keeps (its default: 64; `0`: none) |
| `--timelapse-keep-raw-frames true\|false` | not set | `TIMELAPSE_KEEP_RAW_FRAMES`: keep a print's frames after its video is made (its default: `true`) |
| `--no-disk-quotas` | off | drop the disk limits recorded in `/etc/ankerctl.env` |
| `--local-broker` | off | add the local broker tasks and render the broker settings into `/etc/ankerctl.env` (recorded: later runs keep them) |
| `--cloud-broker` | off | switch back to Anker's cloud broker in one step (see above); not with `--only`/`--skip` |
| `--printer-ap-interface IFACE` | recorded, else `wlan0` | the AP's Wi-Fi interface; never the uplink |
| `--printer-ap-address ADDR/PREFIX` | recorded, else `10.207.0.1/24` | the Pi's address on the AP; a private network from /16 to /28 |
| `--printer-ap-ssid SSID`, `--printer-ap-channel 1-11` | recorded, else `ankerctl-printer` and 6 | the AP's name (printable ASCII, no backslash or semicolon) and 2.4 GHz channel |
| `--printer-ap-psk-file FILE` | recorded, else generated | the WPA2 passphrase (8 to 63 characters), read from a file so it never lands in `ps` or shell history |
| `--printer-mac MAC` | recorded, else none | reserve the first DHCP address for the printer, so ankerctl's saved address stays valid |
| `--broker-printer-credentials FILE` | recorded, else none | the printer's MQTT login, one line `username:password` (found in sprint 8.1) |
| `--broker-printer-auth password\|anonymous` | recorded, else `password` | `anonymous` admits clients without a login on the AP listener only (the fallback if the printer's login cannot be found), and only with ufw active and the AP rules in place (`--enable-firewall`); loopback always requires a login |
| `--renew-broker-cert` | off | only renew the broker certificate if due, then restart Mosquitto (the weekly timer's job) |

The disk limits need ankerctl 1.17 (older releases ignore them). Each is written to
`/etc/ankerctl.env` only when given, and a later run without the flag keeps the recorded value;
a value that is not a whole number of MB (or `true`/`false`) stops the run before any task.

## The unit by ankerctl version

The `ankerctl-service` task reads the version from the checkout's `pyproject.toml`:

| | ankerctl 1.17 and later | earlier, or version unknown |
|---|---|---|
| `ExecStart` | `... ankerctl.py -q webserver run --server gunicorn` | `... ankerctl.py -q webserver run` (Flask's development server) |
| Stop | `KillSignal=SIGTERM`, `KillMode=mixed`, `TimeoutStopSec=30` | `KillSignal=SIGINT`, `TimeoutStopSec=20` |
| `Documentation` | the fork | the fork |

Releases before 1.17 have neither the `--server` option nor a SIGTERM handler, so their unit keeps
the development server and SIGINT. How the server stops is described in
[Web server and stopping](../operations/web-server.md).

## Examples

```sh
python3 provision_ankerctl_host.py --list
python3 provision_ankerctl_host.py --dry-run --yes --hostname <pi-host>.<tailnet>.ts.net
sudo python3 provision_ankerctl_host.py --yes --only ankerctl-service,caddy --hostname <pi-host>.<tailnet>.ts.net
sudo python3 provision_ankerctl_host.py --yes --only ankerctl-env,ankerctl-service --timelapse-max-storage-mb 4096
python3 provision_ankerctl_host.py --list --local-broker
sudo python3 provision_ankerctl_host.py --dry-run --yes --local-broker --only printer-ap,printer-dns,printer-time,printer-firewall,mosquitto,ankerctl-env,ankerctl-service
sudo python3 provision_ankerctl_host.py --yes --cloud-broker
```

Without root, the dry run cannot preview `ankerctl-env`, which reads the root-only env file: it says so,
previews the other tasks, and ends with "preview incomplete". Run it with `sudo` for a full preview.

## Quality

The script passes `ruff check` and `ruff format --check` with Python 3.9 as the target, and CI runs
both on every change. Before a release that changes it, the full dry run is also checked inside a
Debian trixie container (`python:3.13-slim-trixie`), which has neither systemd nor procps: every
task previews, and the probes that need them skip instead of failing.
