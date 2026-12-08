# Phase 9: v1.19.0, OctoPrint integration in both directions

**Release:** v1.19.0 (minor)
**Goal:** OctoPrint and the M5 work together both ways:

- **A. ankerctl speaks OctoPrint's API.** OctoPrint clients (Cura's OctoPrint plugin, monitoring
  apps, scripts) drive the printer through ankerctl. This API is also the base the desktop apps
  in phase 10 are built on.
- **B. OctoPrint drives the M5 through ankerctl.** An **OctoPrint 2.0 connector plugin** makes the
  M5 a first-class printer in OctoPrint's own UI, so OctoPrint, its plugins and its apps work with
  it. The M5 has no USB serial printing, so OctoPrint could never connect to it directly; OctoPrint
  2.0's connector API (`ConnectedPrinter`) is what makes this possible. Design:
  [`docs/design/octoprint-bridge.md`](../../docs/design/octoprint-bridge.md).

If B outgrows this release, it moves to its own minor release inserted after v1.19.0; decide at
the end of sprint 9.1.
**Entry criteria:** v1.18.0 released; phase 6's web-layer decomposition done (the API lands as
its own Blueprint).

## Sources

- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-04 (complete
  OctoPrint REST compatibility: endpoint list, effort, security gate).
- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 2: sabrsorensen's
  Cura/OctoPrint compatibility branch; §4 its **rejected** parts (the unauthenticated app-key
  request endpoint, the `print="true"` default, the command-line clamp on `/api/printer/gcode`).
- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md)
  (Viewpoint 7 and the Caddy-exemption notes in Viewpoint 3).
- **Security**: [`viewpoints/security.md`](../../docs/reviews/agy-audit/viewpoints/security.md),
  for what an exempted path exposes (relevant to which new paths may skip Caddy's prompt).
- Today's slicer path: [`docs/operations/caddy-and-slicer-access.md`](../../docs/operations/caddy-and-slicer-access.md)
  (`/api/version` and `/api/files/local` only).
- The OctoPrint REST API documentation (upstream; pin the version targeted in the ADR).

## Sprint 9.1: design

- [ ] **T-09.1-01** FEAT-04: ADR on which OctoPrint API version and endpoints to implement (`/api/version`,
      `/api/server`, `/api/connection`, `/api/printer` with sub-resources, `/api/job`,
      `/api/files`, `/api/settings` subset, `/api/currentuser`, `/api/login`, `/webcam/`),
      the mapping of each to ankerctl and MQTT state, and what returns `501`.
- [ ] **T-09.1-02** Authentication design: `X-Api-Key` and `Authorization: Bearer`, keys issued
      only from an **authenticated** web-UI page (OctoPrint's app-key flow with approval in the
      UI, never the unauthenticated request endpoint sabrsorensen added), scoped and revocable keys.
- [ ] **T-09.1-03** Which new paths, if any, Caddy lets past its password prompt, and why each
      is safe (extends the current two-path exemption).

## Sprint 9.2: read endpoints

- [ ] **T-09.2-01** `/api/server`, `/api/connection`, `/api/printer` (temperatures, state,
      flags), `/api/job` (progress, times), `/api/files` (list, metadata).
- [ ] **T-09.2-02** `/webcam/?action=stream|snapshot` on the shared MJPEG broadcaster
      (T-05.4-02).
- [ ] **T-09.2-03** Contract tests against recorded responses from a real OctoPrint for each
      endpoint.

## Sprint 9.3: write endpoints

- [ ] **T-09.3-01** Job control (start, pause, resume, cancel), file upload and select
      (`print` defaults to **false**), temperature and fan commands, with the phase 2 motion
      guard (SEC-13) applied to `/api/printer/command`.
- [ ] **T-09.3-02** Test with Cura's OctoPrint plugin, OrcaSlicer, PrusaSlicer and one
      monitoring app; record results in `docs/operations/octoprint-clients.md`.

## Sprint 9.4: OctoPrint connector plugin (B)

OctoPrint 2.0.2 is already installed on the Pi (upgraded from 1.11.8 on 2026-11-28; backup in
`~/octoprint-backup-2026-11-28/`) and stays disabled until this sprint.

- [ ] **T-09.4-01** ADR: plugin repository (`doublegate/OctoPrint-AnkerMake`, its own repo and
      PyPI-installable package, recommended) and the ankerctl API surface it uses (the phase 9A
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
      `/opt/octopi/oprint`, renders a hardened unit (`MemoryHigh`/`MemoryMax` sized for both
      services together on 1 GB), and enables it.
- [ ] **T-09.5-02** Caddy: serve OctoPrint on its own HTTPS port (for example `:8443`) with
      OctoPrint's own login, behind the tailnet. OctoPrint's legacy global API key is already
      removed (it was flagged by OctoPrint 2.0's health check); use per-user application keys.
- [ ] **T-09.5-03** End-to-end on the real printer: connect, temperatures, upload and print a
      test model, pause, resume, cancel; one-week soak with both services running.

## Sprint 9.6: release v1.19.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [ ] Update the Caddyfile template and provisioning script for any new exempt paths and the
      OctoPrint site.
- [ ] Publish the connector plugin (GitHub release; OctoPrint plugin repository listing).
