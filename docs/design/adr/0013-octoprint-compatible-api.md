# ADR 0013: ankerctl serves OctoPrint's REST API as OctoPrint 2.0 serves it to unversioned clients

**Status:** accepted · **Date:** 2026-12-12 · **Tickets:** T-09.1-01, FEAT-04 (phase 9, v1.19.0);
part B timing for the end of sprint 9.1 (confirmed by the maintainer 2026-12-12: part B is v1.20.0)

## Context

Phase 9 part A makes ankerctl answer the OctoPrint REST API, so slicers, monitoring apps, Home
Assistant and the phase 10 desktop apps can use the M5 as if it were an OctoPrint printer.
ankerctl already has four OctoPrint-style routes (fork `dev/v1.18`):

- `GET /api/version`: a fixed `OctoPrint 1.9.0` banner, public.
- `POST /api/files/local`: upload; `print` defaults to false (the file goes to the printer
  without starting), `select` is ignored, and the reply is `200 {"status": "ok", …}` rather than
  OctoPrint's `201` shape.
- `GET /api/printer` and `GET /api/job`: temperatures, state flags, progress and times from MQTT
  (409 when no MQTT message arrived for 60 s).

Everything else a client may call is missing. The audit's FEAT-04 lists the gap; the fork survey
(§4, §5 item 2) records sabrsorensen's Cura/OctoPrint branch and why parts of it were rejected:
an application-key request endpoint that handed out the real API key to any unauthenticated
caller, an upload default of `print=true`, and a clamp on the expert G-code endpoint.

**What OctoPrint itself is now.** OctoPrint 2.0.0 shipped on 2026-11-16; the current release is
**2.0.3** (2026-12-08, a security release); the Pi has 2.0.2 installed (disabled). 2.0 introduced
API versioning: a client that sends `X-OctoPrint-Api-Version: 2.0.0` gets new shapes for
`/api/version`, `/api/connection`, `/api/job`, `/api/files`, uploads, `/api/printer` (`sd`
becomes `storage`) and `/api/settings`; **a client that sends no version header gets the pre-2.0
shapes**. 2.0 also replaced the serial-only connection with connectors, which changes
`/api/connection`, and stops generating the global API key.

**What clients actually call** (read in each client's source, 2026-12-12; details and gaps in
the table under Decision):

| Client | Calls | Notes |
|---|---|---|
| Cura OctoPrint plugin (`fieldOfView/Cura-OctoPrintPlugin`, `release` 67518c3) | `/api/version` (`server`), `/api/settings`, passive `/api/login`, `/api/printerprofiles`, polls `/api/printer` and `/api/job`, `POST /api/files/local` (`select`, `print`), `GET`/`POST /api/files/local/<path>`, `POST /api/job`, `POST /api/printer/command`, `POST /api/connection` | app-key flow; `X-Api-Key` plus optional basic auth; 409 on `/api/printer` means "printer not connected"; no push socket |
| OrcaSlicer (`OrcaSlicer/OrcaSlicer` `main` 44305b1, `src/slic3r/Utils/OctoPrint.cpp`) | `GET /api/version` (must have `api`; `text` must start with `OctoPrint`), `POST /api/files/local` (`print`, `path`, `plateindex`, `file`) | `X-Api-Key` only; never sends `select` |
| PrusaSlicer (`version_2.9.8`; `master` a765244) | same as OrcaSlicer without `plateindex` | the 3.0 code requires `api` to be a JSON string |
| Home Assistant `octoprint` (core `dev` 9685c49, `pyoctoprintapi` 7b54abc) | app-key flow (probe exactly 204, request exactly 201), `/api/settings` (`plugins.discovery.upnpUuid` is required, webcam URLs), polls `/api/job` and `/api/printer`, `POST /api/job`, `/api/printer/tool`, `/api/printer/bed`, `/api/connection`, `/api/server`, `POST /api/system/commands/core/*` | `X-Api-Key` only; treats 403 as unauthorized, 409 as printer offline |
| OctoPod (`gdombiak/OctoPod` `master` a2d0e5a) | most of the REST API plus many plugin APIs | live state needs OctoPrint's SockJS push socket (`/sockjs/websocket`) |
| Printoid, OctoApp | not verified (closed source) | expected to need the push socket like OctoPod; OctoApp also needs its companion plugin |

**Other emulators.** Moonraker's `octoprint_compat` emulates a small subset (version, server,
login, currentuser, settings, job, printer, printer command, printer profiles, upload, select)
"with the purpose of allowing uploading of sliced prints", reports `"text": "OctoPrint
(Moonraker <version>)"`, and implements neither application keys nor the push socket. Prusa-Link
reports `"text": "PrusaLink …"` and is accepted only by the slicers' PrusaLink host type.

## Decision

### Compatibility level

ankerctl implements the **OctoPrint REST API in the form OctoPrint 2.0.3 serves to clients that
send no `X-OctoPrint-Api-Version` header** (the pre-2.0 shapes; the same as 1.11). Every slicer
and app above sends no version header. The header is **ignored** (no 2.0 shapes); a test pins
that, and adopting the 2.0 shapes is a later, separate decision when a client needs them.

`GET /api/version` answers `{"api": "0.1", "server": "1.11.8", "text": "OctoPrint 1.11.8
(ankerctl <version>)"}`: `api` stays the string `"0.1"`, `text` starts with `OctoPrint` (both
required by OrcaSlicer and PrusaSlicer), and `server` names the last 1.x release because those
are the shapes served. It replaces the hard-coded `1.9.0` banner.

### Endpoints

Status: **implemented**, **partial** (the shape is complete, some fields are fixed or `null`,
or some commands answer 501), **501** (route exists, answers `501 Not Implemented`). Paths not
listed answer 404 as OctoPrint would for an unknown route. "MQTT" means ankerctl's per-printer
MQTT state (`MqttQueue.get_state()`); `?printer_index=` selects the printer as on every
ankerctl route, defaulting to the active printer.

| Endpoint | Methods | Source of each field | Status |
|---|---|---|---|
| `/api/version` | GET | constants above | implemented (exists; banner changes) |
| `/api/server` | GET | `version` as in `/api/version`, `safemode: null` | implemented |
| `/api/connection` | GET | `current.state` from MQTT (`Operational`, `Printing`, `Paused`, `Offline` when offline)[^impl]; `port` `ankermake-<index>`; `baudrate: null`; `printerProfile: "_default"`; `options` lists one port per configured printer | implemented |
| `/api/connection` | POST | `connect`: 204 when ankerctl holds the printer's MQTT connection (it owns the connection, so nothing is opened), 409 otherwise; `disconnect`, `repair`: 501 | partial |
| `/api/printer` | GET | `temperature.tool0`/`bed` `{actual, target, offset: 0}` from MQTT; `state.text` and all eleven flags (`operational, printing, cancelling, pausing, resuming, finishing, closedOrError, error, paused, ready, sdReady`) derived from the MQTT print state; `exclude` honoured; `history=true` returns an empty `history` list; no `sd` key (`feature.sdSupport` is false); 409 `Printer is not operational` when offline | partial (exists; flags and `exclude` completed) |
| `/api/printer/tool` | POST | `target` with `tool0` only, clamped to the hotend limit (260 °C, 300 °C all-metal) as the filament paths are; `select`, `offset`, `extrude`, `flowrate`: 501 | partial |
| `/api/printer/bed` | POST | `target`, clamped to 100 °C; `offset`: 501 | partial |
| `/api/printer/printhead` | POST | `home` (axes) and `jog` (relative moves, as G-code), both refused with 409 while printing; `feedrate`: 501 | partial |
| `/api/printer/command` | POST | `command` or `commands` (400 if combined with each other or with `script`), through the same path as ankerctl's G-code console with the **SEC-13 motion guard**: motion, homing, levelling, positioning-mode and stepper commands answer 409 while printing; the same 200-line cap; `script`: 501 | implemented |
| `/api/printer/chamber`, `/api/printer/sd` | GET, POST | the M5 has neither | 409, as OctoPrint answers for a missing chamber or SD support |
| `/api/job` | GET | `job.file.name`/`path` from MQTT's file name, `size`/`date` from the archive entry when the file is known, `estimatedPrintTime` = elapsed + remaining, `filament: null`; `progress.completion`, `printTime` (elapsed), `printTimeLeft` (remaining), `printTimeLeftOrigin: "estimate"`, `filepos: null`; `state` text | partial (exists; fields completed) |
| `/api/job` | POST | `pause` (`pause`, `resume`, `toggle`) and `cancel` through MQTT print control (2, 3, 4); `start` prints the selected file (see files); `restart`: 501 (the M5 cannot restart a job from the beginning); 409 when the state does not allow the command | partial |
| `/api/files`, `/api/files/local` | GET | the upload archive (every upload is archived, see below): `name, display, path, origin: "local", type: "machinecode", typePath, size, date, refs{resource, download}`, `gcodeAnalysis.estimatedPrintTime` when the slicer wrote one into the file's header; `recursive` accepted (the archive is flat); `free`/`total` from the archive quota | implemented |
| `/api/files/local` | POST | upload, see below | implemented (exists; reply shape changes) |
| `/api/files/local/<path>` | GET, DELETE | archive entry; DELETE refuses (409) while that file prints | implemented |
| `/api/files/local/<path>` | POST | `select` (with `print: true` it prints, sending the file to the printer as ankerctl's reprint does) and `unselect`; `slice`, `analyse`, `copy`, `move`, `refresh_thumbnails`, `uploadSd`: 501; unknown commands 400 | partial |
| `/api/files/sdcard`, `/api/files/printer` (OctoPrint origins) | any | the printer's own storage stays on ankerctl's native `/api/files/printer` routes, which already use that path with a different shape; the compatibility layer does not claim it | not provided (`sdcard`: 404) |
| `/api/settings` | GET | a fixed subset: `feature.sdSupport: false`, `webcam{webcamEnabled, streamUrl, snapshotUrl, flipH, flipV, rotate90, streamRatio}` from ankerctl's camera settings (URLs as in [ADR 0014](0014-octoprint-api-keys-and-scopes.md)), `plugins.discovery.upnpUuid` (a random UUID stored once per installation; Home Assistant uses it as the unique ID), `gcodeAnalysis.runAt: "never"`, `api.allowCrossOrigin: false`[^impl]; everything else absent | partial |
| `/api/settings` | POST | settings are changed in ankerctl's own UI | 501 |
| `/api/printerprofiles` | GET | one fixed profile `_default` (AnkerMake M5: 235 × 235 × 250 mm, heated bed, one extruder) | implemented |
| `/api/currentuser` | GET | `name` = the key's application name; `permissions` = the OctoPrint permission names its scopes map to ([ADR 0014](0014-octoprint-api-keys-and-scopes.md)); `groups: []` | implemented |
| `/api/login` | POST | `passive: true` with a valid key: the user record as in `/api/currentuser`, `active: true`, `apikey: null` (never echoed), no `session`; user name and password: 403 (ankerctl has no OctoPrint users) | partial |
| `/api/logout` | POST | nothing to end | 204 |
| `/api/system/commands` | GET | `{"core": [], "custom": [], "plugin": []}`[^impl], so apps offer no shutdown or reboot buttons | implemented |
| `/api/system/commands/<source>/<action>` | POST | ankerctl never shuts down or reboots the Pi for an API client | 404 |
| `/webcam/` | GET | `?action=stream`: the shared MJPEG broadcaster (`/api/camera/stream`); `?action=snapshot`: one JPEG (`/api/camera/frame`); the mjpg-streamer convention OctoPi uses, not an OctoPrint route | implemented |
| `/downloads/camera/current` | GET | OctoPrint's own snapshot route; one JPEG | implemented |
| `/plugin/appkeys/*` | | [ADR 0014](0014-octoprint-api-keys-and-scopes.md) | implemented |
| `/sockjs/*` (push socket) | | not in v1.19.0; OctoPod-class apps get REST snapshots only | 404 |

### Uploads

`POST /api/files/local` keeps ankerctl's established behaviour and gains OctoPrint's reply:

- `print` defaults to **false**. With `print=false` the file is transferred to the printer
  without starting (as today, which slicer users rely on). With `print=true` it is transferred
  and started (409 if the printer is busy, as today). `select=true` without `print` records the
  file as selected, so `POST /api/job {"command": "start"}` prints it.
- **Every upload is archived** (today only printed uploads are), within the archive's byte quota
  (v1.17.0), so `GET /api/files/local` lists it and it can be selected and printed later.
- The reply is **201** with a `Location` header and `{"files": {"local": {name, display, origin,
  path, refs}}, "done": true, "effectiveSelect": …, "effectivePrint": …}`. The existing keys
  (`status`, `upload_rate_mbps`, `upload_rate_source`) stay, for scripts that read them.
- Unknown form fields (OrcaSlicer's `plateindex`, `userdata`) are ignored. `path` and
  `filename` are rejected (400) when they contain CR, LF, other control characters, `..` or an
  absolute path, which OctoPrint 2.0.3 also fixed.

### Error semantics

On every route of this layer:

- **403** with a JSON body for a missing, wrong or insufficient key, as OctoPrint answers (Home
  Assistant recognises only 403; Cura treats 401 and 403 alike). ankerctl's native routes keep
  401. The lockout (429 with `Retry-After`) applies unchanged.
- **409** when the printer state does not allow the request (offline, busy, printing).
- **400** for malformed JSON, unknown commands or invalid values, **404** for unknown paths and
  files, **415** for selecting a file that is not G-code, **501** for a known but unsupported
  command or endpoint, **503** when ankerctl cannot reach the printer.
- Bodies are JSON `{"error": "<message>"}`, never HTML, and never contain a key.

### Code location and tests

- A Blueprint of its own, `web/routes/octoprint.py`, with the payload builders in
  `web/octoprint.py`. The four existing routes move into it. Like the other Blueprints it uses
  full paths, no `url_prefix`. The route inventory and auth-coverage tests are updated with it.
- Translation only: the Blueprint calls the same services as the native routes (MQTT queue,
  file transfer, archive, camera), so the guards and clamps live in one place.
- **Contract tests** (T-09.2-03): for every implemented endpoint, a recorded response from a real
  OctoPrint 2.0.3 (the bundled virtual printer, no version header), sanitised and committed as a
  fixture; the test compares ankerctl's response by key set, types and status code, not values.
  A second set pins what each client checks: OrcaSlicer's and PrusaSlicer's `/api/version`
  rule, Home Assistant's exact 204/201 app-key statuses and its `upnpUuid`, Cura's 409 reading.

### Part B timing (end of sprint 9.1): recommendation, for the maintainer to confirm

**Status: confirmed by the maintainer 2026-12-12.** Part B is v1.20.0, planned in
`to-dos/v1/phase-09b-v1.20.0-octoprint-connector.md` with its ticket IDs unchanged; the desktop
apps follow in v1.21.0 and the Wi-Fi signal and ranked features in v1.22.0. The recommendation
below is kept as written.

**Move part B (the connector plugin and OctoPrint on the Pi, sprints 9.4 and 9.5) to its own
minor release directly after v1.19.0.** v1.19.0 ships part A. Reasons:

- **Size.** Part A alone is about 25 routes, a new key store with scopes and an approval flow
  ([ADR 0014](0014-octoprint-api-keys-and-scopes.md)), Caddy changes
  ([ADR 0015](0015-caddy-paths-for-octoprint-clients.md)) and contract tests. Part B is a new
  repository, a PyPI package, an OctoPrint plugin-repository listing, a second service on the Pi
  and a real-printer soak with both services.
- **Dependency.** The plugin authenticates with a scoped application key and consumes ankerctl's
  API; building it against a released part A avoids designing both sides of an interface at once.
- **A young upstream API.** OctoPrint's connector API is weeks old: there is no connector guide
  yet, the official external connectors (Bambu, Moonraker) are marked work in progress, and the
  2.1 line already removes the global API key. A later start lets the plugin target 2.0.3 or newer
  with fewer surprises.
- **Memory.** OctoPrint 2.0.2 idled at about 70 MB on the Pi (2026-11-28); ankerctl peaked at
  71–99 MB RSS on print day (2026-12-11). The pair fits in 1 GB, but the unit limits for both
  services must be measured with OctoPrint actually connected, which is part B's own soak.
- **Security.** The Pi's OctoPrint 2.0.2 is affected by 2.0.3's fixes and must be upgraded before
  it is enabled. *(Note 2026-12-13: the current trixie card has no OctoPrint; the 2.0.2 install is on
  the rollback bookworm card. v1.20.0 installs 2.0.3 or newer fresh, T-09.5-04.)*

If confirmed, the roadmap renumbers the releases after v1.19.0 in a follow-up (the desktop apps,
which build on part A, may come before or after the bridge). Until then sprints 9.4 and 9.5 stay
in this phase file, marked as proposed to move.

## Consequences

- Slicer uploads keep working unchanged; Cura, Home Assistant and scripts gain status and job
  control; the phase 10 desktop apps get a documented API that also works against a real
  OctoPrint.
- Apps that need OctoPrint's push socket (OctoPod, probably Printoid and OctoApp) get REST
  snapshots only. A push socket is a candidate for the v2.1.0 realtime API (phase 13), not this
  release.
- Zeroconf (`_octoprint._tcp`) discovery is not offered: clients are configured with the URL.
- Uploads now always occupy archive space, bounded by the archive quota.
- Reporting `1.11.8` means a client that gates features on OctoPrint 2.0 will not use them; that
  is accurate, because the 2.0 shapes are not served.
- OctoPrint is AGPL-3.0: the layer re-implements documented behaviour and copies no OctoPrint
  code.

## Implementation notes (2026-12-13, sprint 9.2)

The decision above stands. Where the implementation (ankerctl `dev/v1.19`, fork PRs
[#111](https://github.com/doublegate/ankermake-m5-protocol/pull/111),
[#112](https://github.com/doublegate/ankermake-m5-protocol/pull/112),
[#114](https://github.com/doublegate/ankermake-m5-protocol/pull/114) and
[#115](https://github.com/doublegate/ankermake-m5-protocol/pull/115)) differs from the wording
above, it follows what a real OctoPrint 2.0.3 answers, recorded for the contract tests:

- `/api/connection`: the offline state is `Offline`, not `Closed`.
- `/api/settings`: `api.allowCrossOrigin: false` instead of `api.enabled: true`, which 2.0.3 does
  not send.
- `/api/system/commands` also returns `"plugin": []`.
- `/downloads/files/local/<path>` was added, so the `refs.download` URL in file entries works.
- `/api/login` with a user name and password answers 403, as the table says.
- `POST /api/logout` stays 204; 2.0.3 answers 200. A test documents the difference.
- On the compatibility paths a missing or wrong credential now answers 403 (it was 401 on the
  routes that existed before), and `POST /api/files/local?apikey=...` with the key only in the URL
  is refused, per [ADR 0014](0014-octoprint-api-keys-and-scopes.md).
- The contract tests found three keys missing that are now sent: `job.file.upload` in
  `/api/job`, and `user` and `statistics` in file entries (both empty: ankerctl keeps no
  per-file owner or print statistics).

Table cells changed to match are marked with a footnote.

[^impl]: Changed 2026-12-13 to match the implementation; see
    [Implementation notes](#implementation-notes-2026-12-13-sprint-92).

## Implementation notes (2026-12-13, sprint 9.3)

Where the write side deliberately differs from what a recorded OctoPrint 2.0.3 answers, it follows
this ADR's rules, and a test pins each case:

- **Bad upload names** (control characters, `..`, absolute paths) answer **400**. OctoPrint 2.0.3
  strips them instead and answers 201 (`../outside` becomes the folder `outside`).
- **`POST /api/job` `start` with nothing selected** answers **409**, and a **target for an unknown
  tool** answers **400**; OctoPrint 2.0.3 answers 204 to both.
- **Archive quota full** (not in the table above): an upload without `print` answers **507** before
  anything is sent to the printer; an upload with `print=true` still prints but is not archived.
  The newest print request per printer is protected from pruning for up to an hour, until the
  printer reports the start.
- **`POST /api/job` `start`** answers only after the file has been sent to the printer again (as
  Reprint does), so it can take as long as an upload.
- **Fans** have no OctoPrint endpoint; clients send `M106`/`M107` through `/api/printer/command`.

## Sources

Accessed 2026-12-12.

- OctoPrint REST API (docs for the current release line): <https://docs.octoprint.org/en/main/api/index.html>,
  including [general and versioning](https://docs.octoprint.org/en/main/api/general.html),
  [version](https://docs.octoprint.org/en/main/api/version.html),
  [connection](https://docs.octoprint.org/en/main/api/connection.html),
  [printer](https://docs.octoprint.org/en/main/api/printer.html),
  [job](https://docs.octoprint.org/en/main/api/job.html),
  [files](https://docs.octoprint.org/en/main/api/files.html),
  [settings](https://docs.octoprint.org/en/main/api/settings.html),
  [printer profiles](https://docs.octoprint.org/en/main/api/printerprofiles.html),
  [authentication and login](https://docs.octoprint.org/en/main/api/authentication.html).
- OctoPrint 2.0.2 and 2.0.3 source as published on PyPI (<https://pypi.org/project/OctoPrint/2.0.3/>),
  read for the response shapes, status codes and the 2.0.3 upload-name fix; release notes
  <https://github.com/OctoPrint/OctoPrint/releases/tag/2.0.0>, <https://github.com/OctoPrint/OctoPrint/releases/tag/2.0.3>;
  migration guide <https://docs.octoprint.org/en/main/plugins/migration_2_0_0.html>.
- Clients, at the commits in the table: <https://github.com/fieldOfView/Cura-OctoPrintPlugin>,
  <https://github.com/OrcaSlicer/OrcaSlicer/blob/main/src/slic3r/Utils/OctoPrint.cpp>,
  <https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.8/src/slic3r/Utils/OctoPrint.cpp>,
  <https://github.com/home-assistant/core/tree/dev/homeassistant/components/octoprint>,
  <https://github.com/rfleming71/pyoctoprintapi>, <https://github.com/gdombiak/OctoPod>.
- Emulators: Moonraker `octoprint_compat`
  (<https://github.com/Arksine/moonraker/blob/master/moonraker/components/octoprint_compat.py>, 73e8d79),
  Prusa-Link (<https://github.com/prusa3d/Prusa-Link>, 2dcf3ba).
- Connectors for part B: <https://docs.octoprint.org/en/main/modules/printer.html>,
  <https://github.com/OctoPrint/OctoPrint-BambuConnector>, <https://github.com/OctoPrint/OctoPrint-MoonrakerConnector>.
- [FEAT-04](../../reviews/agy-audit/viewpoints/features.md), [fork survey](../../reviews/fork-survey/index.md) §4 and §5,
  [ADR 0001](0001-pi-stays-the-server.md), [ADR 0006](0006-octoprint-connector-plugin.md),
  [OctoPrint bridge design](../octoprint-bridge.md).
