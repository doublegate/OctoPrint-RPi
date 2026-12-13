# Roadmap

Two release trains take the ankerctl fork from **v1.11.1** to **v2.0.0** and then **v3.0.0**.
Each release is a matched pair: the fork and this repository carry the same version number.
A release ships when its phase's exit criteria are met, not on a date.

The plan of record, with every sprint and ticket, lives in the repository's
[`to-dos/`](https://github.com/doublegate/OctoPrint-RPi/tree/main/to-dos) folder; this page is
the overview.

## Train 1: v1.11.1 → v2.0.0

| Release | Theme | Highlights |
|---|---|---|
| v1.11.2 | Critical fixes | upload memory, database safety, PPPP port |
| v1.12.0 | Security and correctness | coordinated disclosure to upstream |
| v1.13.0 | Cloud safety net | export, restore, manual config |
| v1.14.0 | Modernization | Python 3.13+ (breaking), dependencies, front-end libraries, Pi rebuild on trixie |
| v1.15.0 | Performance | PPPP hot path, caching, SQLite |
| v1.16.0 | Code quality | break up the 6,000-line web module |
| v1.17.0 | Operations | production server, quotas |
| v1.18.0 | Local MQTT broker | full cloud independence |
| v1.19.0 | OctoPrint integration, part A | complete OctoPrint REST API, scoped application keys |
| v1.20.0 | OctoPrint integration, part B | OctoPrint 2.0 connector plugin, OctoPrint on the Pi |
| v1.21.0 | Desktop apps | macOS menu bar, Linux tray |
| v1.22.0 | Wi-Fi signal and features | last 1.x feature release |
| **v2.0.0** | Breaking changes | migration guide, release, deployment |

## Train 2: v2.0.0 → v3.0.0 (provisional)

| Release | Theme | Highlights |
|---|---|---|
| v2.1.0 | API-first backend | versioned API, OpenAPI, one event stream |
| v2.2.0 | UX and design system | research, information architecture, components, stack decision |
| v2.3.0 | Camera wall | multi-printer camera page |
| v2.4.0 | Browser-native cameras | HLS, WebRTC |
| v2.5.0 | Full desktop apps | plus a Windows tray app |
| v2.6.0 | Home Assistant | HACS integration |
| v2.7.0 | Protocol tooling | printer-model support |
| v2.8.0 | New web portal (beta) | alongside the classic UI |
| v2.9.0 | Refinements | from beta feedback |
| **v3.0.0** | New UI by default | Moonraker and Mainsail compatibility |

## Where the audit findings land

Every one of the audit's 122 findings and the fork survey's 14 adoption candidates is mapped to
a ticket; the chart shows the first release that addresses each.

![Bar chart of findings closed per release; v1.12.0 closes the most (the security and correctness phase), followed by v1.16.0 (code quality) and v1.15.0 (performance).](assets/charts/findings-by-release.svg){ .chart }

The full mapping is
[`to-dos/traceability.md`](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/traceability.md),
generated from the phase files by `scripts/gen_traceability.py`.

## Rules every release follows

- **Definition of done** per ticket: a test that failed before and passes after (or a measured
  benchmark), the full gate green, docs updated, the traceability row updated.
- **Release ceremony**: clean tree, tests on every supported Python, lint and docs build, no
  open advisories, consistent versions, a staging run on the Pi with a soak, an annotated tag
  and release notes in both repositories, and a confirmed rollback path.
- **Security fixes** are built on a private track and released in coordination with upstream
  (see [ADR 0002](design/adr/0002-coordinated-disclosure.md)).
- Anything that breaks compatibility waits for a major release.
