# Roadmap

The plan of record is in [`to-dos/`](to-dos/README.md): one file per phase, each split into
sprints with ticket IDs (`T-<phase>.<sprint>-<n>`), plus
[finding traceability](to-dos/traceability.md) for every audit finding. This page is the entry
point: where each release stands. Each release is a matched pair of an
[ankerctl fork](https://github.com/doublegate/ankermake-m5-protocol) release and an
OctoPrint-RPi release with the same number ([ADR 0005](docs/design/adr/0005-matched-version-numbers.md),
[ADR 0009](docs/design/adr/0009-fork-versions-contain-upstream.md)).

Updated 2026-12-12.

## Train 1: v1.11.1 to v2.0.0

| Phase | Release | Theme | Status |
|---|---|---|---|
| 1 | v1.11.2 | Critical fixes (data loss, OOM, packet stealing) | Released 2026-11-28 (promoted 2026-12-06). Open: T-01.1-04, upload timings on the Pi with the printer on |
| 2 | v1.12.0 | Security and correctness, cheap fork adoptions | Released 2026-12-08. BUG-19 and BUG-21 fixed for v1.14.0. T-02.9-03 proposed upstream (Django1982#142) |
| 3 | v1.13.0 | Cloud-independence safety net | Released 2026-12-08; patch releases 1.13.1 to 1.13.3 from the Pi console (sprint 3.6) |
| 4 | v1.14.0 | Modernization, Python 3.13+, Pi rebuild on trixie | [Released 2026-12-11](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.14.0) after rc.1's staging and print day; runs on the Pi (trixie); soak cut short after the print day, the full week moved to T-07.4-04 |
| 5 | v1.15.0 | Performance | [Released 2026-12-11](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.15.0) and running on the Pi; the printer-on staging run was waived (comparison in T-07.4-04) |
| 6 | v1.16.0 | Code quality and structure | [Released 2026-12-12](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.16.0) and running on the Pi: 36 PRs; web split into blueprints and ES modules, lint 589 → 0, coverage 81% → 85%, mypy; follow-ups in sprint 7.6 |
| 7 | v1.17.0 | Operations and deployment | [Released 2026-12-12](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.17.0) and running on the Pi: gunicorn with clean `SIGTERM` shutdown, unit limits, disk quotas, health and metrics endpoints, hash-verified installs, non-root container, HA app least privilege, release gate. Open: the 24-hour soak T-07.4-04 (maintainer schedules it) |
| 8 | v1.18.0 | Local MQTT broker (full cloud independence) | [Released 2026-12-13](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.18.0), opt-in. The printer joins a Pi-hosted access point (ADR 0011); provisioning tasks, runbooks and the switch-back are built, and the state transplant carries the broker's CA and settings. Sprint 8.1 (2026-12-12) is a **go**: the M5 accepts the Pi's broker, but needs internet on the AP and falls back to Anker's broker by IP, so the AP gets NAT and an MQTT redirect by address (ADR 0012); those follow-ups and the broker hardening are built (T-08.2-06 to T-08.2-09, T-08.3-05). The reference Pi runs the printer on its own broker since the 2026-12-12 switch-over (camera, light, uploads, LAN search, power cycle and reboot recovery verified). Released without a print on the local broker (maintainer decision 2026-12-13); the print with the cloud blocked, the AP without internet and the 24-hour soak (T-08.3-03) run on v1.19.0 final, and the firmware-update block (T-08.2-11) waits for the update host names |
| 9 | v1.19.0 | OctoPrint integration, part A: ankerctl's OctoPrint-compatible API, scoped application keys | In progress. Sprint 9.1 (design) done 2026-12-12: ADRs 0013 to 0015. Sprints 9.2 and 9.3's server side done; [`v1.19.0-rc.1`](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.19.0-rc.1) is a pre-release, running on the Pi since 2026-12-13 with the Caddy rules for OctoPrint clients; client tests next. A printer-on session on v1.19.0 final covers the print, uploads and the 24-hour soak, for v1.18.0 too (maintainer decision 2026-12-13). Part B moved to its own release, v1.20.0 (maintainer decision 2026-12-12) |
| 9b | v1.20.0 | OctoPrint integration, part B: OctoPrint 2.0 connector plugin, OctoPrint on the Pi | Planned; sprints 9.4 and 9.5 keep phase 9's ticket IDs |
| 10 | v1.21.0 | Desktop apps (macOS menu bar, Linux tray), on v1.19.0's API | Planned |
| 11 | v1.22.0 | PPPP Wi-Fi signal and ranked features | Planned |
| 12 | v2.0.0 | Breaking changes, migration, release and deployment | Planned |

## Train 2: v2.0.0 to v3.0.0

Provisional; each phase confirms its scope when it starts. Themes: API-first backend (v2.1.0),
UX research and design system (v2.2.0), camera wall (v2.3.0), browser-native cameras (v2.4.0),
native desktop apps (v2.5.0), Home Assistant integration (v2.6.0), protocol tooling (v2.7.0),
new web portal beta (v2.8.0), refinements (v2.9.0), and v3.0.0 with the new UI by default and a
Moonraker/Mainsail layer. Details: [`to-dos/README.md`](to-dos/README.md#train-2-v200--v300).
