# The Pi host

## Reference hardware and OS

| | Value (measured 2026-12-13) |
|---|---|
| Board | Raspberry Pi 3 Model B Rev 1.2, `armhf` (32-bit) |
| Memory | 920 MiB total; about 690 MiB available with everything running (ankerctl on the local broker) |
| Storage | 32 GB microSD, root 13% used |
| OS | Raspberry Pi OS Lite trixie (Debian 13), kernel 6.18 (rpt-rpi-v7) |
| Python | 3.13.5 (system) |
| Caddy | 2.11.9 |
| Tailscale | 1.106.5 |
| Mosquitto, dnsmasq, chrony | 2.0.21, 2.91, 4.6.1 (the local broker stack) |
| ffmpeg | 7.1 (camera snapshots, timelapse assembly) |
| ustreamer | 5.4 |
| OctoPrint | not installed (installed fresh with the connector plugin, v1.20.0) |

The Pi has run **Raspberry Pi OS Lite trixie** since 2026-12-06, on a fresh SD card built with the
provisioning script, which v1.14.0's Python 3.13 floor requires. The original bookworm card
(Python 3.11, kernel 6.12, OctoPrint 2.0.2 installed but disabled) is kept as the rollback
([ADR 0003](../design/adr/0003-rebuild-pi-on-trixie.md),
[ADR 0007](../design/adr/0007-python-313-and-trixie-in-v1.14.md),
[Rebuilding the Pi on trixie](../operations/rebuild-on-trixie.md)).

## Network interfaces

| Interface | Role on the reference Pi |
|---|---|
| `eth0` | the uplink: home LAN and internet, the primary default route |
| `wlan0` | the printer's access point (`ankerctl-printer`, `10.207.0.1/24`) since the local broker went live on 2026-12-12; before that, a fallback Wi-Fi connection to the home network, now kept with autoconnect off and restored by `--cloud-broker` |
| `tailscale0` | the tailnet: the HTTPS site and SSH |

With the default cloud broker, `wlan0` stays a normal Wi-Fi client (or unused) and the printer is
on the home network ([Network and access](network.md)).

## Services

| Unit | State | Purpose |
|---|---|---|
| `ankerctl.service` | enabled, active | ankerctl on `127.0.0.1:4470` |
| `caddy.service` | enabled, active | HTTPS reverse proxy |
| `tailscaled.service` | enabled, active | tailnet access and certificates |
| `log2ram.service`, `log2ram-daily.timer` | enabled, active | `/var/log` in RAM, flushed daily |
| `ufw.service` | enabled, active | host firewall |
| `ankerctl-lan-cert.timer` | enabled (LAN site with `--lan-ca pi`) | weekly reissue of the LAN site's certificate ([Caddy and slicer access](../operations/caddy-and-slicer-access.md)) |
| `octoprint.service` | disabled | until the connector plugin (phase 9b, v1.20.0) |

With the local broker (`--local-broker`, live on the reference Pi since 2026-12-12):

| Unit | State | Purpose |
|---|---|---|
| NetworkManager profile `ankerctl-printer-ap` | autoconnect on | the printer's WPA2 access point on `wlan0` |
| `ankerctl-printer-dns.service` | enabled, active | `dnsmasq`: DHCP and DNS for the AP subnet |
| `ankerctl-printer-nat.service` | enabled, active (after ufw) | loads the nftables table `ankerctl_printer`: MQTT redirect, NAT to the internet, forward filter |
| `/etc/sysctl.d/91-ankerctl-printer-ap.conf` | applied at boot | IPv4 forwarding for the AP subnet |
| `chrony.service` | enabled, active | the Pi's time client, and NTP for the AP subnet |
| `mosquitto.service` | enabled, active | the MQTT broker for the printer and ankerctl |
| `ankerctl-broker-cert.timer` | enabled | weekly check; renews the broker certificate within 30 days of expiry |
| `nftables.service` | disabled | not needed: the table belongs to `ankerctl-printer-nat` |

All of them come back by themselves after a reboot, and the printer reconnects
([Local MQTT broker](../operations/local-mqtt-broker.md#power-cycles-and-reboots)).
| `ankerctl-backup.timer` | not installed | the script's `backup` task needs a `--backup-dir`; phase 3 replaces it with the export/restore design |

## Resource limits on `ankerctl.service`

| Setting | Value | Why |
|---|---|---|
| `KillSignal` | `SIGTERM` (ankerctl 1.17+), `SIGINT` (earlier) | gunicorn stops its worker gracefully on `SIGTERM`; releases before 1.17 have no `SIGTERM` handler, and `SIGINT` runs their normal teardown ([Web server and stopping](../operations/web-server.md)) |
| `KillMode` | `mixed` (1.17+) | the signal goes to gunicorn only; anything left in the cgroup is killed at the end |
| `TimeoutStopSec` | 30 s (1.17+), 20 s (earlier) | then systemd escalates |
| `MemoryHigh` | 448 MiB | soft limit: the kernel throttles and reclaims above it instead of killing |
| `MemoryMax` | 640 MiB | hard stop for a runaway; leaves about 230 MB for the OS, Caddy and Tailscale |
| `CPUQuota` | 300 % | three of the four cores at most, so SSH and Caddy stay responsive during a timelapse assembly |
| `TasksMax` | 256 | far above the threads ankerctl uses; bounds a thread leak |
| `UMask` | `0077` | files ankerctl creates are readable by its user only |

The limits cover ankerctl's child processes too, including `ffmpeg` for timelapse assembly
(up to 275 MB measured) and the camera. The unit also sets `ProtectKernelModules=true` and
`LockPersonality=true` beside the earlier sandboxing; the [provisioning script](provisioning.md#the-unit-by-ankerctl-version)
renders the version-dependent lines from the checkout's version.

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
- The G-code archive and timelapses can be size-limited from ankerctl 1.17 (opt-in, see
  [Disk space](../operations/disk-space.md)); ankerctl keeps 64 MB free by default.

## Watchdog

systemd's hardware watchdog is on: `RuntimeWatchdogSec=15`, `RebootWatchdogSec=2min`. A Pi that
stops scheduling reboots itself without anyone present.
