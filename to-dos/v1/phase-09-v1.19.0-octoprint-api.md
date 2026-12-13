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
**Sprint 9.1 recommendation (for the maintainer to confirm):** move B (sprints 9.4 and 9.5) to its
own minor release directly after v1.19.0, which ships A; reasons in
[ADR 0013](../../docs/design/adr/0013-octoprint-compatible-api.md)
(size, B builds on A's scoped keys, OctoPrint's young connector API, memory on the 1 GB Pi, and the
Pi's OctoPrint 2.0.2 needing 2.0.3's security fixes). Once confirmed, the roadmap renumbers the
later releases in a follow-up; until then sprints 9.4 and 9.5 stay here.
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

- [x] **T-09.1-01** FEAT-04: ADR on which OctoPrint API version and endpoints to implement (`/api/version`,
      `/api/server`, `/api/connection`, `/api/printer` with sub-resources, `/api/job`,
      `/api/files`, `/api/settings` subset, `/api/currentuser`, `/api/login`, `/webcam/`),
      the mapping of each to ankerctl and MQTT state, and what returns `501`.
      Decided 2026-12-12 ([#45](https://github.com/doublegate/OctoPrint-RPi/pull/45)): [ADR 0013](../../docs/design/adr/0013-octoprint-compatible-api.md),
      OctoPrint 2.0.3's shapes for clients without a version header (`server` reported as 1.11.8),
      an endpoint table with field sources and statuses, 403 for auth failures on this layer.
- [x] **T-09.1-02** Authentication design: `X-Api-Key` and `Authorization: Bearer`, keys issued
      only from an **authenticated** web-UI page (OctoPrint's app-key flow with approval in the
      UI, never the unauthenticated request endpoint sabrsorensen added), scoped and revocable keys.
      Decided 2026-12-12 ([#45](https://github.com/doublegate/OctoPrint-RPi/pull/45)): [ADR 0014](../../docs/design/adr/0014-octoprint-api-keys-and-scopes.md),
      application keys with scopes `read`, `files`, `control`, stored as keyed hashes, valid only on
      the compatibility layer; the app-key flow answers only inside a pairing window opened by a
      signed-in user, and approval needs a session.
- [x] **T-09.1-03** Which new paths, if any, Caddy lets past its password prompt, and why each
      is safe (extends the current two-path exemption).
      Decided 2026-12-12 ([#45](https://github.com/doublegate/OctoPrint-RPi/pull/45)): [ADR 0015](../../docs/design/adr/0015-caddy-paths-for-octoprint-clients.md),
      the compatibility routes only with an `X-Api-Key` or Bearer header, the webcam routes only
      with a token, the pairing endpoints only with the opt-in `--octoprint-pairing`.

## Sprint 9.2: read endpoints

- [ ] **T-09.2-01** `/api/server`, `/api/connection`, `/api/printer` (temperatures, state,
      flags), `/api/job` (progress, times), `/api/files` (list, metadata).
- [ ] **T-09.2-02** `/webcam/?action=stream|snapshot` on the shared MJPEG broadcaster
      (T-05.4-02).
- [ ] **T-09.2-03** Contract tests against recorded responses from a real OctoPrint for each
      endpoint: OctoPrint 2.0.3 with its virtual printer, no `X-OctoPrint-Api-Version` header,
      fixtures sanitised; compare key sets, types and status codes (ADR 0013), plus the checks
      each client makes (OrcaSlicer/PrusaSlicer `/api/version`, Home Assistant's 204/201 and
      `upnpUuid`, Cura's 409).
- [ ] **T-09.2-04** FEAT-04: the `octoprint` Blueprint (`web/routes/octoprint.py`, builders in
      `web/octoprint.py`): move `/api/version`, `/api/printer`, `/api/job` and
      `/api/files/local` into it; JSON errors (403, 409, 400, 404, 415, 501, 503) per ADR 0013;
      the new version banner; a test that `X-OctoPrint-Api-Version` is ignored; route inventory
      and auth-coverage tests updated.
- [ ] **T-09.2-05** Application keys (ADR 0014): a 0600 store of keyed hashes with name, scopes,
      created, last use; scopes `read`, `files`, `control`; `X-Api-Key` and
      `Authorization: Bearer` (both must match when both are sent), `?apikey=` only on GET/HEAD,
      Basic ignored; 403 on the compatibility layer; failures count toward the lockout; Settings
      section to create (shown once), list and revoke; audit log lines; redaction of the new
      tokens; the store covered by the state transplant and backups (this repository's
      `deploy/pi_state_transplant.py` allowlist).
- [ ] **T-09.2-06** The app-key flow (ADR 0014): pairing window (5 minutes, one key) opened from
      Settings; `probe` 204 inside it and 404 outside; `request` 201 with `app_token`,
      `auth_dialog`, `Location`; poll 202/200/404 with the 5 s poll timeout; decision only from a
      signed-in, same-origin session, never with a key header; at most 3 pending, one request per
      address per 10 s, 4 KB bodies; tests that no key is ever issued without that decision.
- [ ] **T-09.2-07** FEAT-04: remaining read endpoints of ADR 0013: `/api/server`, `/api/connection`,
      `/api/settings` subset (`plugins.discovery.upnpUuid` stored once; webcam URLs with the
      per-key webcam token), `/api/printerprofiles`, `/api/currentuser`, passive `/api/login`
      (`apikey: null`), `/api/logout`, `GET /api/system/commands` (empty lists),
      `/downloads/camera/current`.

## Sprint 9.3: write endpoints

- [ ] **T-09.3-01** Job control (start, pause, resume, cancel), file upload and select
      (`print` defaults to **false**), temperature and fan commands, with the phase 2 motion
      guard (SEC-13) applied to `/api/printer/command`.
- [ ] **T-09.3-02** Test with Cura's OctoPrint plugin, OrcaSlicer, PrusaSlicer and one
      monitoring app; record results in `docs/operations/octoprint-clients.md`.
- [ ] **T-09.3-03** FEAT-04: uploads and files (ADR 0013): `POST /api/files/local` answers 201 with
      `Location`, `files.local`, `done`, `effectiveSelect` and `effectivePrint` (existing keys
      kept); every upload archived within the archive quota; `select` without `print` selects for
      `POST /api/job start`; `path`/`filename` with control characters, `..` or absolute paths
      rejected; `GET`/`DELETE`/`POST` (`select`, `unselect`) on `/api/files/local/<path>`.
- [ ] **T-09.3-04** Caddy (this repository, ADR 0015): header-gated exemption for the listed
      compatibility paths (`X-Api-Key` or Bearer), Bearer accepted on the upload exemption,
      token-gated `/webcam/` and `/downloads/camera/current`, opt-in `--octoprint-pairing`
      (recorded; 4 KB bodies), 64 KB cap on the JSON routes, `token` added to the access-log
      redaction, rendered only for ankerctl v1.19.0 or later; a test that renders the Caddyfile
      and checks every ADR 0013 route; `docs/operations/caddy-and-slicer-access.md` updated.
- [ ] **T-09.3-05** Operations docs: application keys and pairing in
      `docs/operations/authentication-and-sessions.md`, with the recommendation to give each
      slicer and app its own key instead of the admin key.

## Sprint 9.4: OctoPrint connector plugin (B)

Proposed to move to its own minor release after v1.19.0 (sprint 9.1 recommendation, above).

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
- [ ] **T-09.5-04** Upgrade the Pi's OctoPrint from 2.0.2 to 2.0.3 or newer (2.0.3 fixes
      upload-name G-code injection and event-handler command execution) before enabling it.
- [ ] **T-09.5-03** End-to-end on the real printer: connect, temperatures, upload and print a
      test model, pause, resume, cancel; one-week soak with both services running.

## Sprint 9.6: release v1.19.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [ ] Update the Caddyfile template and provisioning script for any new exempt paths and the
      OctoPrint site.
- [ ] Publish the connector plugin (GitHub release; OctoPrint plugin repository listing).
