# Getting started

This section takes a Raspberry Pi 3B from a fresh SD card to a working, hardened ankerctl host
that your browser and slicer can reach.

1. [**Hardware and prerequisites**](hardware.md): what you need before you start.
2. [**Install on the Pi**](install.md): install ankerctl, then run the provisioning script.
3. [**Connect a slicer**](connect-slicer.md): point OrcaSlicer (or another slicer) at the Pi.

## The shape of the result

- ankerctl runs as a systemd service under the `pi` user, listening on `127.0.0.1:4470` only.
- Caddy serves it over HTTPS at `https://<pi-host>.<tailnet>.ts.net`, with a password prompt
  for browsers and an API key for slicers.
- Tailscale makes the Pi reachable from your devices without opening ports to the internet.
- The journal lives in RAM, `/var/log` is buffered by log2ram, and a hardware watchdog reboots
  a wedged Pi.

!!! tip "Placeholders"
    These pages use placeholders for site-specific values: `<pi-host>` (the Pi's Tailscale
    machine name), `<tailnet>` (your tailnet name), `<pi-lan-ip>` and `<printer-lan-ip>`. Keep
    your real values in a git-ignored `site.local.env`; see
    [`deploy/site.local.env.example`](https://github.com/doublegate/OctoPrint-RPi/blob/main/deploy/site.local.env.example).
