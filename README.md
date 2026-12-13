<div align="center">

<img src="docs/assets/branding/octoprint-rpi-mark-256.png" alt="OctoPrint-RPi mark: a 3D-printer hot end above a circuit-board chip" width="128">

<img src="docs/assets/branding/banner-1500x500.png" alt="OctoPrint-RPi: run ankerctl on a Raspberry Pi: deploy, harden, extend" width="100%">

[![Docs](https://github.com/doublegate/OctoPrint-RPi/actions/workflows/docs.yml/badge.svg)](https://doublegate.github.io/OctoPrint-RPi/)
[![CI](https://github.com/doublegate/OctoPrint-RPi/actions/workflows/ci.yml/badge.svg)](https://github.com/doublegate/OctoPrint-RPi/actions/workflows/ci.yml)
[![agy review](https://img.shields.io/badge/PR%20review-Antigravity%20(agy)-1F9D63)](.github/AGY-REVIEWER.md)
[![License: GPL-3.0-only](https://img.shields.io/badge/license-GPL--3.0--only-FF8C1A)](LICENSE)
![Raspberry Pi 3B](https://img.shields.io/badge/hardware-Raspberry%20Pi%203B-0E1419)
![AnkerMake M5](https://img.shields.io/badge/printer-AnkerMake%20M5-0E1419)
![OctoPrint 2.0](https://img.shields.io/badge/OctoPrint-2.0%20connector%20(planned)-5B6B7C)

**[Documentation](https://doublegate.github.io/OctoPrint-RPi/)** ·
**[Roadmap](ROADMAP.md)** ·
**[Security](SECURITY.md)** ·
**[ankerctl fork](https://github.com/doublegate/ankermake-m5-protocol)**

</div>

**OctoPrint-RPi** is the deployment, operations and roadmap project for running
[ankerctl](https://github.com/doublegate/ankermake-m5-protocol), local control software for
**AnkerMake M5** 3D printers, on a **Raspberry Pi 3B**. ankerctl provides the web UI, slicer
uploads, camera, timelapse and Home Assistant integration; this repository provides everything
around it: a provisioning script that hardens the Pi, runbooks, design specs, and a release plan
from ankerctl v1.11.1 to v3.0.0.

> **Not affiliated** with OctoPrint, Raspberry Pi Ltd or Anker. "OctoPrint" in the name means
> OctoPrint compatibility: ankerctl answers the OctoPrint API that slicers use, and the roadmap
> adds an OctoPrint 2.0 connector plugin so OctoPrint itself can drive the M5.

## Highlights

- **Hardened Pi host in one script:** ankerctl on loopback behind Caddy (HTTPS with a Tailscale
  certificate, basic auth, secret-redacting access log), a sandboxed systemd unit with memory
  limits and clean shutdown, a RAM journal and log2ram for the SD card, a hardware watchdog,
  UFW and Tailscale. Idempotent, with `--dry-run`, and ruff-clean.
- **Plug-and-play SD card** (used for the trixie rebuild, 2026-12-06): a fresh Raspberry Pi
  OS trixie card is built to become the same host. One
  command installs ankerctl at a chosen release (as the service user) and everything around it;
  an encrypted state transplant carries the keys, tokens, Tailscale identity, logins and data
  across (and, where it is set up, the local MQTT broker's CA and settings). The old card stays an instant rollback.
- **Slicer uploads that just work:** OrcaSlicer, PrusaSlicer and friends connect with a URL and an
  API key; browser logins last a year and are bound to that key.
- **Measured, not guessed:** a seven-viewpoint audit of the fork (122 findings, adversarially
  calibrated) plus a survey of sibling forks (14 adoptions), every item mapped to the release that
  fixes it.
- **Getting off the AnkerMake cloud:** Anker has stopped making 3D printers; the plan backs up
  what the cloud issued, then moves the printer to a local MQTT broker.
- **A path to OctoPrint and the desktop:** a complete OctoPrint-compatible API, an OctoPrint 2.0
  connector plugin, macOS and Linux desktop apps, and a full UI/UX overhaul in v3.0.0.

## How it fits together

```mermaid
flowchart LR
    subgraph clients["Your devices (tailnet)"]
        B["Browser"]
        S["Slicer"]
        D["Desktop apps"]
    end
    subgraph pi["Raspberry Pi 3B"]
        C["Caddy :443<br/>TLS · basic auth · log redaction"]
        A["ankerctl<br/>127.0.0.1:4470"]
        O["OctoPrint 2.0<br/>(connector plugin, planned)"]
    end
    P["AnkerMake M5"]
    K["AnkerMake cloud<br/>(default MQTT broker)"]
    B & S & D -- "Tailscale" --> C
    C --> A
    O -. "API" .-> A
    A -- "PPPP · LAN or the Pi's AP" --> P
    A -- "MQTT" --> K
    P -- "MQTT" --> K
    A -. "MQTT (opt-in)" .-> M["Mosquitto on the Pi<br/>(local broker, v1.18)"]
    P -. "MQTT via the Pi's AP" .-> M
```

## Status

| Area | Status |
|---|---|
| Deployment on the Pi | running: provisioned, hardened, memory limits enforced, watchdog on, UFW active |
| Rebuild on trixie | done 2026-12-06 on a new SD card ([runbook](https://doublegate.github.io/OctoPrint-RPi/operations/rebuild-on-trixie.html), [state transplant](https://doublegate.github.io/OctoPrint-RPi/operations/state-transplant.html)); the bookworm card kept as rollback; the 24-hour soak (T-07.4-04) is to be scheduled |
| Fork modernization (v1.14.0) | [released 2026-12-11](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.14.0) and running on the Pi, after rc.1's staging and a print day (the full soak moved to a later release): Python 3.13+, `requirements.lock`, armv7 CI, ruff ratchet, current front-end libraries, hardened container, BUG-19/BUG-21 fixes |
| Performance (v1.15.0) | [released 2026-12-11](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.15.0) and running on the Pi: on the Pi 3B, PPPP packets 2x cheaper, a 50 MiB backlog drains 4.4x faster, history pages 8-10x faster at 5,000 rows, no config reads per request, one camera transcode for any number of viewers ([numbers](https://doublegate.github.io/OctoPrint-RPi/reference/performance.html#on-the-pi)); version shown in the web footer |
| Code quality (v1.16.0) | [released 2026-12-12](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.16.0) and running on the Pi: `web/__init__.py` 7,192 → 275 lines in Flask blueprints, the page script in ES modules with one request helper, ruff 589 → 0 findings as a blocking gate, test coverage 81% → 85% with a CI floor, mypy on the public interfaces, one registry for all 76 environment variables; no intended behaviour change |
| Operations (v1.17.0) | [released 2026-12-12](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.17.0) and running on the Pi: gunicorn production server with a clean `SIGTERM` stop, a shipped systemd unit with CPU/task/memory limits, opt-in disk quotas and self-rotating logs, `/api/health/details` and Prometheus `/metrics` behind the API key, hash-verified installs (piwheels included), a non-root container, the Home Assistant app on least privilege for Supervisor 2026.12, a release pipeline that runs the full gate first ([monitoring](https://doublegate.github.io/OctoPrint-RPi/operations/monitoring.html), [web server](https://doublegate.github.io/OctoPrint-RPi/operations/web-server.html)) |
| Slicer uploads | working; 1.11.2 streams uploads (peak ~1.5x the file on the Pi), cap 100 MB |
| Authentication fix | shipped in the fork (`a8910f2`, `2d176d6`) |
| Audit of the fork | done and published with v1.12.0: [summary](docs/reviews/agy-audit/index.md), [full report](docs/reviews/agy-audit/report.md), [traceability](to-dos/traceability.md) |
| Security fixes | released in ankerctl 1.12.0 (2026-12-08), coordinated with upstream, which shipped them on 2026-12-07 ([policy](SECURITY.md)) |
| OctoPrint | not on the current Pi card; installed fresh (2.0.3 or newer) with the connector plugin (v1.20.0) |
| Cloud safety net (v1.13.0) | released 2026-12-08: backup, restore and setup without a cloud account ([runbook](https://doublegate.github.io/OctoPrint-RPi/operations/cloud-gone.html)); patch releases 1.13.1 to 1.13.3 from the Pi's console with the printer off |
| Local MQTT broker (v1.18.0) | [released 2026-12-13](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.18.0), opt-in: the printer runs on the Pi's broker on the reference Pi since 2026-12-12 ([ADR 0011](docs/design/adr/0011-printer-access-point-for-the-local-broker.md), [ADR 0012](docs/design/adr/0012-printer-ap-internet-and-mqtt-redirect.md), [runbook](https://doublegate.github.io/OctoPrint-RPi/operations/local-mqtt-broker.html)); the print with the cloud blocked and the 24-hour soak follow on v1.19.0 final (maintainer decision 2026-12-13) |
| OctoPrint API (v1.19.0) | [`v1.19.0-rc.1`](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.19.0-rc.1) pre-release, running on the reference Pi since 2026-12-13 with the Caddy rules for OctoPrint clients ([ADR 0015](docs/design/adr/0015-caddy-paths-for-octoprint-clients.md)); client tests next |
| Connector plugin, desktop apps, UI overhaul | planned (v1.20.0 → v3.0.0) |

## Quick start

On a Raspberry Pi with ankerctl already cloned and configured (see
[Install on the Pi](https://doublegate.github.io/OctoPrint-RPi/getting-started/install.html)):

```sh
python3 deploy/provision_ankerctl_host.py --list
python3 deploy/provision_ankerctl_host.py --dry-run --yes --hostname <pi-host>.<tailnet>.ts.net
sudo python3 deploy/provision_ankerctl_host.py --hostname <pi-host>.<tailnet>.ts.net
```

To have the script install ankerctl too, add the install flags to the run itself; the ref is a
tag, branch or commit of the fork:

```sh
sudo python3 deploy/provision_ankerctl_host.py --install-ankerctl --ankerctl-ref v1.18.0 \
    --hostname <pi-host>.<tailnet>.ts.net
```

For a whole new SD card, follow
[Rebuilding on trixie](https://doublegate.github.io/OctoPrint-RPi/operations/rebuild-on-trixie.html).

Then point your slicer at `https://<pi-host>.<tailnet>.ts.net` with host type **OctoPrint** and
your API key ([Connect a slicer](https://doublegate.github.io/OctoPrint-RPi/getting-started/connect-slicer.html)).

## Documentation

The full documentation is published at **<https://doublegate.github.io/OctoPrint-RPi/>**
(sources in [`docs/`](docs/)):

| Section | Covers |
|---|---|
| [Getting started](docs/getting-started/index.md) | hardware, installation, connecting a slicer |
| [Architecture](docs/architecture/index.md) | components, data flows, security model |
| [Infrastructure](docs/infrastructure/index.md) | the Pi host, network and access, the provisioning script |
| [Operations](docs/operations/index.md) | authentication, Caddy, logging, backups, upgrades, troubleshooting |
| [Design](docs/design/index.md) | feature specs and decision records |
| [Reference](docs/reference/index.md) | environment variables, endpoints, files, glossary |

## Roadmap

Two release trains, each release a matched pair with the ankerctl fork:

- **v1.11.2 → v2.0.0:** critical fixes, security and correctness, the cloud safety net,
  modernization, performance, code quality, operations and a Pi rebuild on trixie, a local MQTT
  broker, OctoPrint integration in both directions, desktop apps, then v2.0.0.
- **v2.1.0 → v3.0.0:** an API-first backend, a design system, camera features, full desktop
  apps, a native Home Assistant integration (Marketplace), protocol tooling, and a new web portal that becomes the default in
  v3.0.0 alongside a Moonraker/Mainsail-compatible layer.

![Findings closed per release](docs/assets/charts/findings-by-release.svg)

Plan of record: [`to-dos/`](to-dos/README.md); release status: [`ROADMAP.md`](ROADMAP.md).

## Repository layout

```text
deploy/          provisioning script and configuration templates
docs/            documentation site (Zensical), diagrams, generated graphics
to-dos/          roadmap, phase and sprint plans, finding traceability
scripts/         graphics build, traceability generator, reference fetcher, repo setup, agy reviewer
assets/          logo source and AI-generated source art (see assets/README.md)
ref-docs/        upstream reference material (fetched, git-ignored) and its index
.github/         CI, docs deployment, Dependabot, issue and PR templates, agy PR reviewer
```

## Contributing

Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Pull requests are reviewed
by the [Antigravity (agy) reviewer](.github/AGY-REVIEWER.md) and CI. Report security problems
privately, as described in [SECURITY.md](SECURITY.md).

## License

[GPL-3.0-only](LICENSE), matching the ankerctl fork.

## Acknowledgments

- [Ankermgmt/ankermake-m5-protocol](https://github.com/Ankermgmt/ankermake-m5-protocol), the
  original reverse engineering of the M5's protocols and ankerctl, and
  [Django1982/ankermake-m5-protocol](https://github.com/Django1982/ankermake-m5-protocol), the
  actively maintained line the fork builds on.
- Sibling forks whose work informs the roadmap, credited per item in the
  [fork survey](docs/reviews/fork-survey/index.md).
- [OctoPrint](https://octoprint.org), [Caddy](https://caddyserver.com),
  [Tailscale](https://tailscale.com) and [Zensical](https://zensical.org).
