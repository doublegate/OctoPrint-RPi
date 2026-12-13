# OctoPrint-RPi

<div class="hero" markdown>
![OctoPrint-RPi: run ankerctl on a Raspberry Pi](assets/branding/banner-1500x500.png)
</div>

**OctoPrint-RPi** documents and automates running
[ankerctl](https://github.com/doublegate/ankermake-m5-protocol), local control software for
**AnkerMake M5** 3D printers, on a **Raspberry Pi 3B**. ankerctl gives the printer a web UI,
slicer uploads, camera and timelapse, Home Assistant integration and more. This repository is
everything around it:

- a **provisioning script** that turns a Pi into a hardened, self-healing printer host;
- **operations runbooks** for authentication, the reverse proxy, logging, backups and upgrades;
- **design specs** for the work ahead: getting off the AnkerMake cloud, an OctoPrint-compatible
  API, desktop apps and a full UI/UX overhaul;
- a **roadmap** from the fork's v1.11.1 to v2.0.0 and v3.0.0, with every finding of a
  multi-viewpoint audit mapped to the release that fixes it.

!!! note "Not affiliated"
    Despite the name, this project is not part of OctoPrint and is not endorsed by OctoPrint,
    Raspberry Pi Ltd or Anker. "OctoPrint" here means **OctoPrint compatibility**: ankerctl
    answers the OctoPrint API calls that slicers use, and the roadmap extends that.

## Why

<div class="grid cards" markdown>

-   :material-shield-lock-outline: **Run it safely on small hardware**

    ---

    A 1 GB Pi 3B behind Caddy and Tailscale, with an API key, persistent sessions bound to
    that key, log redaction, memory limits and a hardware watchdog.

    [:octicons-arrow-right-24: Architecture](architecture/index.md)

-   :material-cloud-off-outline: **Get off the AnkerMake cloud**

    ---

    Anker has stopped making 3D printers. Back up what the cloud issued, then move the printer
    to a local MQTT broker before the cloud goes away.

    [:octicons-arrow-right-24: Cloud independence](design/cloud-independence.md)

-   :material-api: **Work with OctoPrint tools**

    ---

    Slicers already upload through ankerctl's OctoPrint-style endpoints. The plan completes
    the OctoPrint REST API, then adds a Moonraker layer for Mainsail and Fluidd.

    [:octicons-arrow-right-24: OctoPrint-compatible API](design/octoprint-api.md)

-   :material-monitor-dashboard: **Control it from the desktop**

    ---

    A macOS menu-bar app and a Linux tray app, thin clients of the Pi, growing into full
    desktop apps.

    [:octicons-arrow-right-24: Desktop apps](design/desktop-apps.md)

</div>

## How it fits together

![Deployment topology: clients reach Caddy on the Pi over Tailscale; Caddy proxies to ankerctl on loopback; the printer is on an access point on the Pi's wlan0, its MQTT redirected to Mosquitto on the Pi, which ankerctl reaches over loopback; ankerctl talks to the printer over PPPP; the AnkerMake cloud remains for login and app setup.](assets/diagrams/deployment.svg){ .diagram }

Every client reaches the Pi over **Tailscale**. **Caddy** terminates TLS with Tailscale's
certificate, asks for a password (except on the two paths slicers need), redacts secrets from
its access log, and proxies to **ankerctl**, which listens only on `127.0.0.1:4470`. ankerctl
talks to the printer directly over **PPPP** (video, file transfer) and through an **MQTT broker**
(status and control): the AnkerMake cloud's by default, or, opt-in from v1.18.0, Mosquitto on
the Pi, with the printer on an access point on the Pi's `wlan0`. The diagram shows the reference
Pi, which runs the local broker since 2026-12-12
([Local MQTT broker](operations/local-mqtt-broker.md)).

## Where things stand

| Area | Status |
|---|---|
| Deployment on the Pi | <span class="status status--done">running</span> provisioned, hardened, watchdog, memory limits enforced |
| Slicer uploads (OrcaSlicer) | <span class="status status--done">working</span> through Caddy with an API key; uploads stream since 1.11.2, cap 100 MB |
| Authentication fix | <span class="status status--done">shipped</span> fork commits `a8910f2`, `2d176d6`: year-long sessions bound to the API key |
| Audit of the fork | <span class="status status--done">done</span> 122 findings plus 14 fork adoptions, all mapped to releases ([summary](reviews/agy-audit/index.md)) |
| Security fixes | <span class="status status--done">released</span> v1.12.0 (2026-12-08), coordinated with upstream, which shipped them on 2026-12-07 ([policy](https://github.com/doublegate/OctoPrint-RPi/blob/main/SECURITY.md)) |
| Releases v1.11.2 to v1.18.0 | <span class="status status--done">released</span> fixes, security, cloud safety net, modernization, performance, code quality, operations, local MQTT broker |
| Local MQTT broker (v1.18.0) | <span class="status status--done">released</span> 2026-12-13 ([notes](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.18.0)), opt-in; the printer runs on the Pi's broker on the reference Pi since 2026-12-12 ([ADR 0011](design/adr/0011-printer-access-point-for-the-local-broker.md), [ADR 0012](design/adr/0012-printer-ap-internet-and-mqtt-redirect.md)); the print with the cloud blocked and the 24-hour soak follow on v1.19.0 final (maintainer decision 2026-12-13) |
| OctoPrint-compatible API (v1.19.0) | <span class="status status--progress">in development</span> design decided ([ADR 0013](design/adr/0013-octoprint-compatible-api.md) to [0015](design/adr/0015-caddy-paths-for-octoprint-clients.md)); [`v1.19.0-rc.1`](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.19.0-rc.1) runs on the reference Pi since 2026-12-13 with the Caddy rules for OctoPrint clients; client tests next |
| OctoPrint connector plugin, desktop apps, Wi-Fi and features | <span class="status status--planned">planned</span> v1.20.0 to v1.22.0 |
| UI/UX overhaul | <span class="status status--planned">planned</span> v2.x, default in v3.0.0 |

See the [roadmap](roadmap.md) for the full release train.

## Start here

- New install: [Getting started](getting-started/index.md).
- Running it: [Operations](operations/index.md).
- Something broke: [Troubleshooting](operations/troubleshooting.md).
- What is coming: [Roadmap](roadmap.md) and [Design](design/index.md).
