# Infrastructure

The reference deployment is one Raspberry Pi 3B, provisioned from this repository.

- [The Pi host](pi-host.md): hardware, OS, services, resource limits, SD-card care.
- [Network and access](network.md): Tailscale, Caddy, the firewall, the printer on the LAN.
- [Provisioning script](provisioning.md): every task the script performs, and how to run it.

## Source of truth

Everything on the host that is not data comes from this repository:

| On the Pi | Rendered from |
|---|---|
| `/etc/systemd/system/ankerctl.service` | `deploy/provision_ankerctl_host.py` (task `ankerctl-service`) |
| `/etc/caddy/Caddyfile` | `deploy/provision_ankerctl_host.py` (task `caddy`) |
| `/etc/ankerctl.env` | `deploy/provision_ankerctl_host.py` (task `ankerctl-env`): variable names from the template, secret values generated once and kept |
| journald, log2ram, watchdog, UFW settings | their tasks in the same script |
| `/boot/firmware/cmdline.txt` memory flags | currently a manual step; managed by the script from v1.17.0 (T-07.1-04) |

Change the repository copy, re-run the task, then compare: a change made only on the host is
invisible and gets overwritten by the next run.
