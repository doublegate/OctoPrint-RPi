# Phase 9: v1.19.0, OctoPrint integration in both directions (part A)

**Release:** v1.19.0 (minor), part A only
**Goal:** OctoPrint and the M5 work together both ways, in two releases:

- **A. ankerctl speaks OctoPrint's API** (this release). OctoPrint clients (Cura's OctoPrint
  plugin, monitoring apps, scripts) drive the printer through ankerctl. This API is also the base
  the desktop apps in phase 10 (v1.21.0) are built on.
- **B. OctoPrint drives the M5 through ankerctl** (v1.20.0, its own release). An **OctoPrint 2.0
  connector plugin** makes the M5 a first-class printer in OctoPrint's own UI. The M5 has no USB
  serial printing, so OctoPrint could never connect to it directly; OctoPrint 2.0's connector API
  (`ConnectedPrinter`) is what makes this possible. Design:
  [`docs/design/octoprint-bridge.md`](../../docs/design/octoprint-bridge.md); plan:
  [phase 9b](phase-09b-v1.20.0-octoprint-connector.md).

**Part B has its own release (confirmed by the maintainer 2026-12-12).** Sprint 9.1 recommended
moving B (sprints 9.4 and 9.5) to its own minor release directly after v1.19.0, which ships A;
reasons in [ADR 0013](../../docs/design/adr/0013-octoprint-compatible-api.md) (size, B builds on
A's scoped keys, OctoPrint's young connector API, memory on the 1 GB Pi, and the Pi's OctoPrint
2.0.2 needing 2.0.3's security fixes). The maintainer confirmed it on 2026-12-12: sprints 9.4 and
9.5 moved to [phase 9b, v1.20.0](phase-09b-v1.20.0-octoprint-connector.md) with their ticket IDs
unchanged, and the later v1 releases moved up one minor version (desktop apps v1.21.0, Wi-Fi and
features v1.22.0).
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

- [x] **T-09.2-01** `/api/server`, `/api/connection`, `/api/printer` (temperatures, state,
      flags), `/api/job` (progress, times), `/api/files` (list, metadata).
      Done 2026-12-13 in [#114](https://github.com/doublegate/ankermake-m5-protocol/pull/114) (`c1ccf59`) on `dev/v1.19`: the read endpoints, the archive
      as OctoPrint's `local` storage.
- [x] **T-09.2-02** `/webcam/?action=stream|snapshot` on the shared MJPEG broadcaster
      (T-05.4-02).
      Done 2026-12-13 in [#114](https://github.com/doublegate/ankermake-m5-protocol/pull/114) (`c1ccf59`): `/webcam/` stream and snapshot on the shared
      broadcaster, authenticated by the per-key webcam token.
- [x] **T-09.2-03** Contract tests against recorded responses from a real OctoPrint for each
      endpoint: OctoPrint 2.0.3 with its virtual printer, no `X-OctoPrint-Api-Version` header,
      fixtures sanitised; compare key sets, types and status codes (ADR 0013), plus the checks
      each client makes (OrcaSlicer/PrusaSlicer `/api/version`, Home Assistant's 204/201 and
      `upnpUuid`, Cura's 409).
      Done 2026-12-13 in [#115](https://github.com/doublegate/ankermake-m5-protocol/pull/115) (`65e38ec`): 30 contract tests on 37 responses recorded from a
      real OctoPrint 2.0.3; differences in the
      [ADR 0013 implementation notes](../../docs/design/adr/0013-octoprint-compatible-api.md#implementation-notes-2026-12-13-sprint-92).
- [x] **T-09.2-04** FEAT-04: the `octoprint` Blueprint (`web/routes/octoprint.py`, builders in
      `web/octoprint.py`): move `/api/version`, `/api/printer`, `/api/job` and
      `/api/files/local` into it; JSON errors (403, 409, 400, 404, 415, 501, 503) per ADR 0013;
      the new version banner; a test that `X-OctoPrint-Api-Version` is ignored; route inventory
      and auth-coverage tests updated.
      Done 2026-12-13 in [#111](https://github.com/doublegate/ankermake-m5-protocol/pull/111) (`6e29d2e`): the Blueprint, JSON errors and the version banner.
- [x] **T-09.2-05** Application keys (ADR 0014): a 0600 store of keyed hashes with name, scopes,
      created, last use; scopes `read`, `files`, `control`; `X-Api-Key` and
      `Authorization: Bearer` (both must match when both are sent), `?apikey=` only on GET/HEAD,
      Basic ignored; 403 on the compatibility layer; failures count toward the lockout; Settings
      section to create (shown once), list and revoke; audit log lines; redaction of the new
      tokens; the store covered by the state transplant and backups (this repository's
      `deploy/pi_state_transplant.py` allowlist).
      Done 2026-12-13 in [#112](https://github.com/doublegate/ankermake-m5-protocol/pull/112) (`8b85f7d`): key store, scopes, Settings section; the state
      transplant carries the store, its secret and the UPnP UUID since
      [OctoPrint-RPi #53](https://github.com/doublegate/OctoPrint-RPi/pull/53).
- [x] **T-09.2-06** The app-key flow (ADR 0014): pairing window (5 minutes, one key) opened from
      Settings; `probe` 204 inside it and 404 outside; `request` 201 with `app_token`,
      `auth_dialog`, `Location`; poll 202/200/404 with the 5 s poll timeout; decision only from a
      signed-in, same-origin session, never with a key header; at most 3 pending, one request per
      address per 10 s, 4 KB bodies; tests that no key is ever issued without that decision.
      Done 2026-12-13 in [#112](https://github.com/doublegate/ankermake-m5-protocol/pull/112) (`8b85f7d`): pairing window, app-key flow and Setup "OctoPrint
      apps".
- [x] **T-09.2-07** FEAT-04: remaining read endpoints of ADR 0013: `/api/server`, `/api/connection`,
      `/api/settings` subset (`plugins.discovery.upnpUuid` stored once; webcam URLs with the
      per-key webcam token), `/api/printerprofiles`, `/api/currentuser`, passive `/api/login`
      (`apikey: null`), `/api/logout`, `GET /api/system/commands` (empty lists),
      `/downloads/camera/current`.
      Done 2026-12-13 in [#114](https://github.com/doublegate/ankermake-m5-protocol/pull/114) (`c1ccf59`), with `/downloads/files/local/<path>` added so
      `refs.download` works.

## Sprint 9.3: write endpoints

- [x] **T-09.3-01** Job control (start, pause, resume, cancel), file upload and select
      (`print` defaults to **false**), temperature and fan commands, with the phase 2 motion
      guard (SEC-13) applied to `/api/printer/command`.
      Done (2026-12-13): fork [#117](https://github.com/doublegate/ankermake-m5-protocol/pull/117) (`fd4d448`): `POST /api/job` (pause, resume, toggle, cancel, start; `restart` 501), `POST /api/connection` connect (204 online / 409), tool and bed targets clamped (260/300 °C, bed 100 °C; `tool0` only), printhead home/jog (409 while printing), `/api/printer/command` through the G-code console path with the shared SEC-13 `motion_blocked()` guard; fans via `M106`/`M107` on `/api/printer/command`; scope `control`; write responses contract-tested against a recorded OctoPrint 2.0.3.
- [ ] **T-09.3-02** Test with Cura's OctoPrint plugin, OrcaSlicer, PrusaSlicer and one
      monitoring app; record results in `docs/operations/octoprint-clients.md`.
      With the printer off, on `v1.19.0-rc.1`: connection, version, keys, pairing and file
      lists. Uploads that reach the printer and printing are checked in the printer-on session
      on v1.19.0 final (sprint 9.6).
- [x] **T-09.3-03** FEAT-04: uploads and files (ADR 0013): `POST /api/files/local` answers 201 with
      `Location`, `files.local`, `done`, `effectiveSelect` and `effectivePrint` (existing keys
      kept); every upload archived within the archive quota; `select` without `print` selects for
      `POST /api/job start`; `path`/`filename` with control characters, `..` or absolute paths
      rejected; `GET`/`DELETE`/`POST` (`select`, `unselect`) on `/api/files/local/<path>`.
      Done (2026-12-13): fork [#118](https://github.com/doublegate/ankermake-m5-protocol/pull/118) (`cc404e3`): every upload archived (`archived_uploads`, within quota, retention and entry limits; quota-full uploads without `print` answer 507), 201 reply with `Location`, `files.local`, `done`, `effectiveSelect`, `effectivePrint` (existing keys kept), `select` for `POST /api/job start`, bad names 400, per-file `select`/`unselect`/`DELETE`; and [#119](https://github.com/doublegate/ankermake-m5-protocol/pull/119) (`53ccbca`): backups carry the OctoPrint state (app keys only in encrypted archives, records validated, store reloaded on import, restored keys listed for review).
- [x] **T-09.3-04** Caddy (this repository, ADR 0015): header-gated exemption for the listed
      compatibility paths (`X-Api-Key` or Bearer), Bearer accepted on the upload exemption,
      token-gated `/webcam/` and `/downloads/camera/current`, opt-in `--octoprint-pairing`
      (recorded; 4 KB bodies), 64 KB cap on the JSON routes, `token` added to the access-log
      redaction, rendered only for ankerctl v1.19.0 or later; a test that renders the Caddyfile
      and checks every ADR 0013 route; `docs/operations/caddy-and-slicer-access.md` updated.
      Done 2026-12-13 ([#52](https://github.com/doublegate/OctoPrint-RPi/pull/52)): rendered for
      ankerctl 1.19+ only (golden Caddyfiles keep 1.18 byte-identical); both rendered v1.19
      Caddyfiles (pairing off and on) parsed with Caddy 2.11.9 (`caddy adapt`, 2026-12-13, 0
      warnings); live path matching to be checked at the v1.19 staging install.
- [x] **T-09.3-05** Operations docs: application keys and pairing in
      `docs/operations/authentication-and-sessions.md`, with the recommendation to give each
      slicer and app its own key instead of the admin key.
      Done 2026-12-13 ([#52](https://github.com/doublegate/OctoPrint-RPi/pull/52)).

## Sprints 9.4 and 9.5: moved to v1.20.0

The connector plugin (sprint 9.4, T-09.4-01 to T-09.4-05) and OctoPrint on the Pi (sprint 9.5,
T-09.5-01 to T-09.5-04) are part B and ship in their own release: see
[phase 9b, v1.20.0](phase-09b-v1.20.0-octoprint-connector.md). The ticket IDs did not change.

## Sprint 9.6: release v1.19.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [x] Update the Caddyfile template and provisioning script for the new exempt paths of
      ADR 0015 (T-09.3-04).
      Done: [#52](https://github.com/doublegate/OctoPrint-RPi/pull/52) and
      [#54](https://github.com/doublegate/OctoPrint-RPi/pull/54).
- [x] Staging on the Pi uses a release candidate: tag `v1.19.0-rc.1` with `pyproject.toml`
      version `1.19.0rc1` (pre-release, like `v1.14.0-rc.1`), install it, then re-run
      `--only caddy`. The provisioning script's Caddy gate reads major.minor from the checkout's
      `pyproject.toml` (`ankerctl_version()`), so development builds that still say 1.17.0 keep
      OctoPrint clients behind the password; test OctoPrint clients (T-09.3-02) only on the rc.
      Done 2026-12-13: [`v1.19.0-rc.1`](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.19.0-rc.1)
      published as a pre-release and installed on the reference Pi (printer off, local broker
      kept), then `--only caddy --octoprint-pairing`. Live checks over HTTPS: the listed
      OctoPrint paths pass with `X-Api-Key` or a Bearer key (200; `/api/printer` 409 with the
      printer off, as OctoPrint answers) and get Caddy's password prompt without one; a wrong key
      gets 403 from ankerctl; ankerctl's own routes that share a prefix (`/api/files/printer`,
      `/api/settings/camera`, `/api/printer/gcode`) and `/` keep the password even with a key;
      `/downloads/files/local/*` needs a key; `/webcam/` needs the token; the pairing endpoints
      answer 404/403 while no pairing window is open, and approving keeps the password; a JSON
      body over 64 KiB gets 413. The LAN site leaves the gate to ankerctl (403 without a key).
- [ ] Printer-on session on v1.19.0 final (maintainer decision 2026-12-13: the printer stays off
      until then): T-08.3-03's print with the cloud blocked, status, controls and Home Assistant;
      uploads from the OctoPrint clients of T-09.3-02; the 24-hour soak. Failures go into
      v1.19.1.
- [ ] Part B's release items (the OctoPrint site in Caddy, publishing the connector plugin) are
      in [phase 9b](phase-09b-v1.20.0-octoprint-connector.md)'s release sprint.
