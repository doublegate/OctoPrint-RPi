# Provisioning script

[`deploy/provision_ankerctl_host.py`](https://github.com/doublegate/OctoPrint-RPi/blob/main/deploy/provision_ankerctl_host.py)
turns a Raspberry Pi into a hardened ankerctl host. It builds everything **around** ankerctl
(units, proxy, logging, watchdog, firewall, remote access) and does not install ankerctl itself.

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
| `preflight` | checks the host model, the Python version, the service user and the ankerctl checkout |
| `prune-octoprint` | disables the OctoPi services that cannot drive an M5 (OctoPrint's own service, webcamd, streamer_select) |
| `packages` | installs ffmpeg, ustreamer and supporting utilities |
| `ankerctl-env` | writes `/etc/ankerctl.env` (`0600`) with persistent `FLASK_SECRET_KEY` and `ANKERCTL_API_KEY` |
| `ankerctl-service` | renders the hardened `ankerctl.service` (sandboxing, `KillSignal`, memory limits) |
| `caddy` | installs Caddy and renders the Caddyfile (TLS, basic auth, slicer exemption, log redaction) |
| `journald` | keeps the journal in RAM with a 32 MB cap |
| `log2ram` | buffers `/var/log` in RAM, flushed daily |
| `watchdog` | enables the BCM2835 hardware watchdog through systemd |
| `firewall` | adds UFW rules for SSH, HTTPS and UDP from each printer (source port 32108 to the ephemeral range; addresses read from ankerctl's config, no PPPP rule until one is configured); turns UFW on only with `--enable-firewall` |
| `tailscale` | installs Tailscale (only with `--install-tailscale`) |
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
| `--hostname` | `printer.lan` | Caddy's site name: use `<pi-host>.<tailnet>.ts.net` |
| `--captures-dir`, `--backup-dir` | none | relocate timelapse captures; enable nightly backups |
| `--log2ram-size` | `40M` | size of the `/var/log` tmpfs |
| `--enable-firewall`, `--install-tailscale` | off | opt-in tasks |

## Examples

```sh
python3 provision_ankerctl_host.py --list
python3 provision_ankerctl_host.py --dry-run --yes --hostname <pi-host>.<tailnet>.ts.net
sudo python3 provision_ankerctl_host.py --yes --only ankerctl-service,caddy --hostname <pi-host>.<tailnet>.ts.net
sudo systemctl restart ankerctl   # a changed unit takes effect on restart
```

Without root, the dry run cannot preview `ankerctl-env`, which reads the root-only env file: it says so,
previews the other tasks, and ends with "preview incomplete". Run it with `sudo` for a full preview.

## Quality

The script passes `ruff check` and `ruff format --check` with Python 3.9 as the target, and CI runs
both on every change.
