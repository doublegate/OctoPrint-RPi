# Cloud independence

![Printer and Pi inside a home boundary, the cloud cut off outside it](../assets/illustrations/cloud-independence.webp){ .diagram }

**Releases:** v1.13.0 (safety net), v1.18.0 (local broker) ·
**Plans:** [phase 3](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-03-v1.13.0-cloud-safety-net.md),
[phase 8](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-08-v1.18.0-local-mqtt-broker.md)

## Why

Anker has stopped making 3D printers. The AnkerMake cloud does three things this setup depends
on, and any of them could stop:

| Cloud function | Used for | Without it |
|---|---|---|
| Login and config API | ankerctl fetches the printer's MQTT key and PPPP identity at setup | a new install cannot be configured |
| MQTT broker | the printer publishes state and receives commands through it | no status, no remote start, no Home Assistant |
| Firmware updates | printer firmware | no updates (acceptable) |

PPPP (video, file transfer) is direct on the LAN and does not need the cloud.

## Step 1: the safety net (v1.13.0)

1. **Document** which config fields the cloud issued and which LAN operation needs
   (`docs/reference/` gains the field list, never values).
2. **Back up now**: an encrypted copy of `~/.config/ankerctl` off the Pi, before any code
   ([Backup and restore](../operations/backup-and-restore.md)).
3. **Export and import** built into ankerctl: `config export` (config plus consistent SQLite
   snapshots, optional passphrase encryption) and `config import`, also in the Setup tab, with
   no cloud call.
4. **Manual configuration**: `ankerctl config manual` and an "Offline / manual" Setup option:
   enter SN, MQTT key, PPPP DUID and key, and LAN IP directly (after bigminer's fork, with
   attribution).
5. **Graceful degradation**: features that need the cloud say so, instead of failing.

## Step 2: a local broker (v1.18.0)

```mermaid
flowchart LR
    subgraph home["Pi and printer"]
        P["M5 printer<br/>on the Pi's AP (wlan0)"] -- "MQTT over TLS<br/>(redirected by DNS and by address)" --> M["Mosquitto on the Pi"]
        M -- "MQTT over TLS (loopback)" --> A["ankerctl"]
        A -- "PPPP" --> P
        D["DNS, DHCP, time<br/>(dnsmasq, chrony on the Pi)"] -.-> P
    end
    C["AnkerMake cloud"] -. "MQTT not used;<br/>app setup via NAT" .- P
```

The printer connects to Anker's broker by **hostname**, and falls back to the broker's
**address** when the name does not answer. Sprint 8.1 (2026-12-12, firmware V8111) settled the
open questions, and the design is recorded in two ADRs:

- **Where the redirect lives:** on the Pi, not the home router. The printer joins an access
  point on the Pi's `wlan0`; `dnsmasq` answers Anker's MQTT names with the Pi, and an nftables
  table redirects TCP 8789 to any address onto the Pi
  ([ADR 0011](adr/0011-printer-access-point-for-the-local-broker.md),
  [ADR 0012](adr/0012-printer-ap-internet-and-mqtt-redirect.md)).
- **A broker the printer accepts:** **go**. Its TLS client checks the host name, so a local
  CA's certificate carrying Anker's MQTT names is accepted; its login (`eufy_fdm_<serial>`) is
  stable and its topics stay inside four `maker` trees, so Mosquitto gives it a per-printer ACL.
- **Internet on the AP:** the printer finishes its Wi-Fi setup only on an access point with
  internet, so the AP routes it to the internet only (never the LAN or the tailnet);
  `--printer-ap-internet off` removes that after onboarding.
- **Correct time:** chrony on the Pi serves the AP.
- **A one-step switch back:** `--cloud-broker`.

The reference Pi runs the printer on its own broker since 2026-12-12
([Local MQTT broker](../operations/local-mqtt-broker.md)).

## Verification

- v1.13.0: with the cloud blocked at the firewall, restore from an export and print from
  OrcaSlicer, view the camera, see status.
- v1.18.0: one week with the cloud blocked: prints, camera, status, controls and Home Assistant
  all working through the local broker.
  Done on 2026-12-12: camera, light, uploads and status through the local broker, recovery after
  a printer power cycle and a Pi reboot. Still to do: a print with the cloud blocked, the AP
  without internet, the firmware-update host names, and the week (T-08.3-03).

## Open questions

- Which host names the printer uses for firmware updates, and whether updates should be
  allowed through the AP or blocked (T-08.3-03).
- Whether the printer keeps working on the broker for weeks with the AP's internet off.
