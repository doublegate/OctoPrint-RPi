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
    subgraph home["Home network"]
        P["M5 printer"] -- "MQTT over TLS<br/>(redirected by DNS)" --> M["Mosquitto on the Pi"]
        M -- "MQTT" --> A["ankerctl"]
        A -- "PPPP" --> P
        D["DNS + time<br/>(router or Pi)"] -.-> P
    end
    C["AnkerMake cloud"] -. "not used" .- P
```

The printer connects to Anker's broker by **hostname**, so a local broker needs:

- **DNS** that resolves the broker's hostname to the Pi, either on the home router or on the
  Pi with `dnsmasq` (an open decision, recorded as an ADR in sprint 8.1);
- **a broker the printer accepts**: whether and how the M5 verifies the broker's TLS
  certificate decides feasibility. bigminer's fork documents a working setup; sprint 8.1
  confirms it on the real printer **before** anything is built, and a "no-go" keeps the
  safety net as the fallback;
- **correct time** (the printer's TLS checks depend on it);
- a **one-step switch back** to the cloud broker.

## Verification

- v1.13.0: with the cloud blocked at the firewall, restore from an export and print from
  OrcaSlicer, view the camera, see status.
- v1.18.0: one week with the cloud blocked: prints, camera, status, controls and Home Assistant
  all working through the local broker.

## Open questions

- DNS redirect on the router or on the Pi (sprint 8.1).
- Whether current M5 firmware still accepts a local broker (sprint 8.1 go/no-go).
