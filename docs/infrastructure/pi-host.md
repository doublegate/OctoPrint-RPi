# The Pi host

## Reference hardware and OS

| | Value (measured 2026-11-28) |
|---|---|
| Board | Raspberry Pi 3 Model B Rev 1.2, armv7l |
| Memory | 869 MB usable; about 650 MB available with everything running |
| Storage | 32 GB microSD, root about 16% used |
| OS | Raspbian GNU/Linux 12 (bookworm), kernel 6.12 (rpt-rpi-v7) |
| Python | 3.11.2 (system) |
| Caddy | 2.11.9 |
| Tailscale | 1.104.7 |
| OctoPrint | 2.0.2 (installed, disabled) |
| ffmpeg | 5.1 (camera snapshots, timelapse assembly) |

The OS moves to **Raspberry Pi OS trixie** (Debian 13, Python 3.13) in v1.14.0, which requires
Python 3.13, by building a
fresh SD card with the provisioning script and keeping the bookworm card as rollback
([ADR 0003](../design/adr/0003-rebuild-pi-on-trixie.md),
[ADR 0007](../design/adr/0007-python-313-and-trixie-in-v1.14.md)).

## Services

| Unit | State | Purpose |
|---|---|---|
| `ankerctl.service` | enabled, active | ankerctl on `127.0.0.1:4470` |
| `caddy.service` | enabled, active | HTTPS reverse proxy |
| `tailscaled.service` | enabled, active | tailnet access and certificates |
| `log2ram.service`, `log2ram-daily.timer` | enabled, active | `/var/log` in RAM, flushed daily |
| `ufw.service` | enabled, active | host firewall |
| `octoprint.service` | disabled | until the connector plugin (phase 9) |
| `ankerctl-backup.timer` | not installed | the script's `backup` task needs a `--backup-dir`; phase 3 replaces it with the export/restore design |

## Resource limits on `ankerctl.service`

| Setting | Value | Why |
|---|---|---|
| `KillSignal` | `SIGINT` | ankerctl has no `SIGTERM` handler yet; `SIGINT` runs its normal teardown, so stops are clean |
| `MemoryHigh` | 448 MiB | soft limit: the kernel throttles and reclaims above it instead of killing |
| `MemoryMax` | 640 MiB | hard stop for a runaway; leaves about 230 MB for the OS, Caddy and Tailscale |
| `TimeoutStopSec` | 20 s | then systemd escalates |

The limits cover ankerctl's child processes too, including `ffmpeg` for timelapse assembly
(150–300 MB measured) and the camera.

!!! warning "Enable the memory controller"
    Raspberry Pi firmware boots the kernel with `cgroup_disable=memory`, which silently turns
    `MemoryHigh`/`MemoryMax` into no-ops. Appending `cgroup_enable=memory cgroup_memory=1` to
    `/boot/firmware/cmdline.txt` (the later flag wins) and rebooting enables enforcement. Check:
    `grep memory /sys/fs/cgroup/cgroup.controllers`.

## SD-card care

- The journal is volatile (`Storage=volatile`, `SystemMaxUse=32M`): logs live in RAM and are
  gone after a reboot.
- log2ram buffers `/var/log` in RAM and writes it back daily.
- Timelapse captures can be relocated off the card (`--captures-dir`).
- The G-code archive and timelapses are not yet size-limited; quotas arrive in v1.17.0.

## Watchdog

systemd's hardware watchdog is on: `RuntimeWatchdogSec=15`, `RebootWatchdogSec=2min`. A Pi that
stops scheduling reboots itself without anyone present.
