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
| `ssh` | writes `/etc/ssh/sshd_config.d/10-ankerctl.conf` (read before cloud-init's `50-cloud-init.conf`; sshd keeps the first value): `PermitRootLogin no`, `X11Forwarding no`. Password logins are left to the system unless `--ssh-password-fallback` is given; then `PasswordAuthentication yes` is set on purpose, overriding Imager's "public-key only" (a fallback login, traded against password guessing wherever port 22 is reachable). Checked with `sshd -t` before the reload; on failure the previous state is restored. Skipped without openssh-server |
| `wifi-powersave` | writes `/etc/NetworkManager/conf.d/90-ankerctl-wifi-powersave.conf` (`wifi.powersave = 2`; power saving drops and delays packets on the Pi 3B) and runs `nmcli general reload conf`, which keeps connections up; it applies at the next Wi-Fi activation, at the latest after a reboot |
| `firewall` | adds UFW rules for SSH, HTTPS and UDP from each printer (any source port, to the ephemeral range; addresses read from ankerctl's config, no PPPP rule until one is configured); turns UFW on only with `--enable-firewall` |
| `tailscale` | installs Tailscale (only with `--install-tailscale`) from `pkgs.tailscale.com/stable/raspbian` on 32-bit Raspberry Pi OS or `.../debian` on 64-bit, for the running release |
| `tailscale-cert` | whenever tailscaled is installed: sets `TS_PERMIT_CERT_UID=caddy` in `/etc/default/tailscaled` exactly once (left alone when already right), so Caddy can fetch the `*.ts.net` certificate, then restarts tailscaled and reloads Caddy. Restarting tailscaled ends a Tailscale SSH session: run it over the LAN or the console |
| `backup` | nightly backup of `~/.config/ankerctl` (only with `--backup-dir`): archives are created `0600` but **not encrypted**, so the destination must be trusted |
| `verify` | reports service health and the remaining manual steps |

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
| `--captures-dir`, `--backup-dir` | none | relocate timelapse captures; enable nightly backups |
| `--log2ram-size` | `40M` | size of the `/var/log` tmpfs |
| `--enable-firewall`, `--install-tailscale`, `--install-ankerctl` | off | opt-in tasks |
| `--ssh-password-fallback` | off | keep SSH password logins enabled as a fallback (see the `ssh` task) |
| `--ankerctl-repo` | the doublegate fork | git URL `ankerctl-install` clones |
| `--ankerctl-ref` | `main` | tag, branch or commit `ankerctl-install` checks out |
| `--history-archive-max-mb MB` | not set | `PRINT_HISTORY_MAX_ARCHIVE_MB`: most MB of uploaded G-code kept for reprinting (`0`: no quota) |
| `--timelapse-max-storage-mb MB` | not set | `TIMELAPSE_MAX_STORAGE_MB`: most MB of timelapse media per printer (`0`: no quota) |
| `--min-free-mb MB` | not set | `ANKERCTL_MIN_FREE_MB`: free space ankerctl keeps (its default: 64; `0`: none) |
| `--timelapse-keep-raw-frames true\|false` | not set | `TIMELAPSE_KEEP_RAW_FRAMES`: keep a print's frames after its video is made (its default: `true`) |
| `--no-disk-quotas` | off | drop the disk limits recorded in `/etc/ankerctl.env` |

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
```

Without root, the dry run cannot preview `ankerctl-env`, which reads the root-only env file: it says so,
previews the other tasks, and ends with "preview incomplete". Run it with `sudo` for a full preview.

## Quality

The script passes `ruff check` and `ruff format --check` with Python 3.9 as the target, and CI runs
both on every change. Before a release that changes it, the full dry run is also checked inside a
Debian trixie container (`python:3.13-slim-trixie`), which has neither systemd nor procps: every
task previews, and the probes that need them skip instead of failing.
