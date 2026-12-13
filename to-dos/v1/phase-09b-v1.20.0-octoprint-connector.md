# Phase 9b: v1.20.0, OctoPrint connector plugin (phase 9 part B)

**Release:** v1.20.0 (minor). The connector plugin is a new artifact, released with this version.
**Goal:** OctoPrint drives the M5 through ankerctl. An **OctoPrint 2.0 connector plugin**
(`ConnectedPrinter`, `connector = "ankermake"`) makes the M5 a first-class printer in OctoPrint's
own UI, so OctoPrint, its plugins and its apps work with it. The M5 has no USB serial printing, so
OctoPrint could never connect to it directly. Design:
[`docs/design/octoprint-bridge.md`](../../docs/design/octoprint-bridge.md),
[ADR 0006](../../docs/design/adr/0006-octoprint-connector-plugin.md).
**Why its own release:** part B was planned inside v1.19.0 (phase 9); sprint 9.1 recommended
moving it ([ADR 0013](../../docs/design/adr/0013-octoprint-compatible-api.md): size, B builds on
part A's scoped keys, OctoPrint's young connector API, memory on the 1 GB Pi, the Pi's OctoPrint
2.0.2 needing 2.0.3's security fixes) and the maintainer confirmed it on 2026-12-12.
**Ticket IDs:** the sprints keep phase 9's numbers (9.4, 9.5, T-09.4-xx, T-09.5-xx) because ticket
IDs are stable once minted; only the release changed.
**Entry criteria:**

- v1.19.0 released (phase 9 part A: the OctoPrint-compatible API and its scoped application keys,
  which the plugin uses).
- OctoPrint 2.0.3 or newer installed on the Pi (T-09.5-04) before it is enabled.
- Memory measured with both services running (ankerctl and OctoPrint on the 1 GB Pi), which sizes
  the units' `MemoryHigh`/`MemoryMax` (T-09.5-01) and gates the soak (T-09.5-03).

## Sources

- [`docs/design/octoprint-bridge.md`](../../docs/design/octoprint-bridge.md) and
  [ADR 0006](../../docs/design/adr/0006-octoprint-connector-plugin.md): the bridge design and the
  decision to build a connector plugin.
- [ADR 0013](../../docs/design/adr/0013-octoprint-compatible-api.md) (part B timing) and
  [ADR 0014](../../docs/design/adr/0014-octoprint-api-keys-and-scopes.md) (the scoped keys the
  plugin uses; its native routes are decided in T-09.4-01).
- [ADR 0015](../../docs/design/adr/0015-caddy-paths-for-octoprint-clients.md): the plugin runs on
  the Pi and talks to ankerctl on `127.0.0.1`, so it needs no Caddy exemption.
- [`ref-docs/octoprint-2.0-findings.md`](../../ref-docs/octoprint-2.0-findings.md): OctoPrint 2.0's
  connector API and the 2.0.3 security fixes.
- [Phase 9](phase-09-v1.19.0-octoprint-api.md): part A, which this release builds on.

## Sprint 9.4: OctoPrint connector plugin (B)

OctoPrint is not installed on the current trixie card (checked 2026-12-13). The 2.0.2 install
(upgraded from 1.11.8 on 2026-11-28) is on the bookworm card kept as rollback; sprint 9.5 installs
2.0.3 or newer fresh.

- [ ] **T-09.4-01** ADR: plugin repository (`doublegate/OctoPrint-AnkerMake`, its own repo and
      PyPI-installable package, recommended) and the ankerctl API surface it uses (the phase 9 part A
      API where it fits; the existing websocket state stream for live updates).
- [ ] **T-09.4-02** `ConnectedPrinter` subclass (`connector = "ankermake"`): connection options
      (ankerctl URL, scoped app key, printer index), state mapping, temperatures, job progress,
      pause/resume/cancel, G-code commands through ankerctl with the SEC-13 motion guard.
- [ ] **T-09.4-03** Printer-side storage: list, upload (streamed to ankerctl, which hands it to
      the printer over PPPP), select and print.
- [ ] **T-09.4-04** Webcam: OctoPrint's webcam integration on ankerctl's shared MJPEG broadcaster
      (T-05.4-02).
- [ ] **T-09.4-05** Tests: unit tests against a fake ankerctl; an integration test that runs
      OctoPrint 2.0 with the plugin against a recorded ankerctl session.

## Sprint 9.5: OctoPrint on the Pi (B)

- [ ] **T-09.5-01** Provisioning: an `octoprint` task that installs the plugin into
      its own virtualenv (fresh install; the trixie card has no OctoPrint), renders a hardened unit (`MemoryHigh`/`MemoryMax` sized for both
      services together on 1 GB), and enables it.
- [ ] **T-09.5-02** Caddy: serve OctoPrint on its own HTTPS port (for example `:8443`) with
      OctoPrint's own login, behind the tailnet. OctoPrint's legacy global API key is already
      removed (it was flagged by OctoPrint 2.0's health check); use per-user application keys.
- [ ] **T-09.5-04** Install OctoPrint 2.0.3 or newer on the Pi (2.0.3 fixes upload-name G-code
      injection and event-handler command execution; the bookworm card's 2.0.2 is not carried over).
- [ ] **T-09.5-03** End-to-end on the real printer: connect, temperatures, upload and print a
      test model, pause, resume, cancel; 24-hour soak (shortened from one week by the maintainer, 2026-12-13) with both services running.

## Sprint 9.7: release v1.20.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [ ] Update the Caddyfile template and provisioning script for the OctoPrint site (T-09.5-02).
- [ ] Publish the connector plugin (GitHub release; OctoPrint plugin repository listing).
