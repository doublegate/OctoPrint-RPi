# Hardware and prerequisites

## The printer

An **AnkerMake M5** on your home network, already set up with the AnkerMake app and signed in to
an AnkerMake account. ankerctl needs that account once, to fetch the printer's keys from the
AnkerMake cloud; after [phase 3](../design/cloud-independence.md) you can back those keys up and
restore them without the cloud. The M5C differs in places; see the fork's documentation.

## The Pi

| Item | Reference setup | Notes |
|---|---|---|
| Board | Raspberry Pi 3 Model B (1 GB RAM, armv7l) | Newer Pis work and have more headroom; the limits in these docs are sized for the 3B |
| Storage | 32 GB microSD, A1 or better | The provisioning script reduces SD writes (volatile journal, log2ram) |
| Power | official 2.5 A supply | Under-voltage causes random USB and Wi-Fi faults |
| Network | Ethernet preferred; required for the local broker | PPPP video and file transfer are UDP on the LAN; Wi-Fi works but adds loss. The [local broker](../operations/local-mqtt-broker.md) turns the Pi's Wi-Fi (`wlan0`) into the printer's access point, so Ethernet must carry the uplink |
| OS | Raspberry Pi OS **bookworm** (Debian 12) today; **trixie** from v1.14.0 | See [ADR 0003](../design/adr/0003-rebuild-pi-on-trixie.md), [ADR 0007](../design/adr/0007-python-313-and-trixie-in-v1.14.md) |
| Python | 3.11 (bookworm's) today; 3.13 on trixie | ankerctl v1.14.0 requires 3.13 or newer |

A spare SD card is worth having: OS upgrades in this project are done by building a fresh card
and keeping the old one as an instant rollback.

## Accounts and services

- **Tailscale** account; the Pi and every device that should reach it join the same tailnet.
  MagicDNS and HTTPS certificates must be enabled in the tailnet's admin console.
- **GitHub** access to clone the [ankerctl fork](https://github.com/doublegate/ankermake-m5-protocol).
- An AnkerMake account (email and password) for the first config fetch. Two-factor or CAPTCHA
  prompts are handled in the ankerctl web UI.

## On your workstation

- An SSH key you can install on the Pi (`ssh-copy-id`), and an `~/.ssh/config` entry for it.
- A slicer with an OctoPrint host type: OrcaSlicer, PrusaSlicer, SuperSlicer or Bambu Studio.
