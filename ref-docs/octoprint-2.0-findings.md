# OctoPrint 2.0: research findings for phase 9

Reference notes compiled on 2026-12-12 from the sprint 9.1 research (phase 9, v1.19.0). They back
the decisions in [ADR 0013](../docs/design/adr/0013-octoprint-compatible-api.md) (API scope),
[ADR 0014](../docs/design/adr/0014-octoprint-api-keys-and-scopes.md) (application keys) and
[ADR 0015](../docs/design/adr/0015-caddy-paths-for-octoprint-clients.md) (Caddy), and the connector
plugin planned in [`docs/design/octoprint-bridge.md`](../docs/design/octoprint-bridge.md).

Each finding carries how it was established:

- **[source]**: verified in the code at the version or commit named;
- **[docs]**: read in the documentation;
- **[inferred]**: reasoned from other findings, not verified.

Everything here is a summary. OctoPrint is AGPL-3.0: ankerctl emulates its behaviour and never
copies its code. Facts are as of the access date; recheck versions before relying on them.

## Sources

| Source | Version or commit | Accessed |
|---|---|---|
| [OctoPrint on PyPI](https://pypi.org/project/OctoPrint/) (2.0.2 and 2.0.3 wheels, unpacked and read) | 2.0.2 (2026-11-25), 2.0.3 (2026-12-08) | 2026-12-12 |
| [OctoPrint documentation](https://docs.octoprint.org/en/main/) (`/en/main/`; `/en/latest/` is a 404, `/en/master/` redirects) | live | 2026-12-12 |
| [2.0.0 release notes](https://github.com/OctoPrint/OctoPrint/releases/tag/2.0.0), [2.0.3 release notes](https://github.com/OctoPrint/OctoPrint/releases/tag/2.0.3), [2.0 plugin migration guide](https://docs.octoprint.org/en/main/plugins/migration_2_0_0.html) | | 2026-12-12 |
| Local sparse clone `ref-docs/external/octoprint/` | `dev` @ `fd4f947` (2026-11-26) | the `dev` branch is heading for 2.1, so 2.0.x behaviour was taken from the PyPI source |
| [OctoPrint-BambuConnector](https://github.com/OctoPrint/OctoPrint-BambuConnector), [OctoPrint-MoonrakerConnector](https://github.com/OctoPrint/OctoPrint-MoonrakerConnector) | `dc3d08a` (v0.1.1), `c0d84ae` | 2026-12-12 |
| [Cura OctoPrint plugin](https://github.com/fieldOfView/Cura-OctoPrintPlugin) | `67518c3306` | 2026-12-12 |
| [OrcaSlicer](https://github.com/SoftFever/OrcaSlicer) `src/slic3r/Utils/OctoPrint.cpp` (identical in the local clone `95893d3`) | `44305b1178` | 2026-12-12 |
| [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer) | tag `version_2.9.8`, master `a765244dc9` | 2026-12-12 |
| [OctoPod](https://github.com/gdombiak/OctoPod) | `a2d0e5a27b` | 2026-12-12 |
| [Home Assistant core](https://github.com/home-assistant/core) (`octoprint` integration) and [pyoctoprintapi](https://github.com/rfleming71/pyoctoprintapi) | `9685c491aa`, `7b54abce97` | 2026-12-12 |
| [Moonraker](https://github.com/Arksine/moonraker) (`octoprint_compat`; docs also in the local clone `b559b9a`) | `73e8d79766` | 2026-12-12 |
| [Prusa-Link](https://github.com/prusa3d/Prusa-Link) | `2dcf3bab41` | 2026-12-12 |
| sabrsorensen's ankerctl fork, branches `cura_octoprint_and_other_fixes` and `pr/cura-octoprint-compat` (see the [fork survey](../docs/reviews/fork-survey/index.md)) | `a43ff7f504`, `7f0a86cc62` | 2026-12-12 |
| [Caddy `basic_auth`](https://caddyserver.com/docs/caddyfile/directives/basic_auth) and [`forward_auth`](https://caddyserver.com/docs/caddyfile/directives/forward_auth) (also the local clone `caddy-website` `fef9d0c`) | live | 2026-12-12 |

## Releases and what 2.0 changed

- **[source] Release dates** (PyPI): 2.0.0 on 2026-11-16, 2.0.1 on 2026-11-18, 2.0.2 on 2026-11-25,
  2.0.3 on 2026-12-08. The last 1.x release is 1.11.8 (2026-06-23).
- **[docs] 2.0.3 is a security release.** It fixes G-code injection through a newline in an upload's
  file name (GHSA-5rrm-jgq6-q357), remote code execution through event handlers in shell mode
  (GHSA-mjp6-rj4p-85g7), and an XSS. The reference Pi runs 2.0.2 (still disabled), so it must be
  upgraded before OctoPrint is enabled (T-09.5-04).
- **[source] The REST API is versioned from 2.0.** A client that sends `X-OctoPrint-Api-Version: 2.0.0`
  (or an `api_version` request value) gets the new shapes; without it the server keeps the pre-2.0
  shapes. Versioned routes: `/api/version`, `/api/connection`, `GET /api/job`, `GET /api/files[/<origin>]`,
  the upload, `/api/printer` (`sd` becomes `storage`) and `/api/settings`.
- **[docs] Moved or removed in 2.0:** `/api/logs/*` to `/plugin/logging/logs/*`, `/api/users/*` to
  `/api/access/users/*`, the plugin manager's API under `/plugin/pluginmanager/`; the user record lost
  `admin`/`user` (use `groups`); websocket `subscribe` no longer takes regular expressions;
  `accessControl.trustRemoteUser` became `trustedAuthProxies`.
- **[docs] The global API key** is no longer generated in 2.0 and may be empty; the live docs say it is
  removed in 2.1.0. Plugins use their own `plugin_apikey`.
- **[source] Storage names:** `local` and `printer`; `sdcard` is an alias of `printer`.
  [inferred] `/api/files/sdcard` answers 404 on 2.0.
- **[docs]** Blueprint plugin endpoints are CSRF-protected in 2.0. Python 3.9 or newer.
- Bearer authentication is not new in 2.0; it was documented and implemented before.

## REST shapes (as served to clients without the version header) [source]

| Route | Permission | Shape and behaviour |
|---|---|---|
| `GET /api/version` | STATUS | `{server, api: "0.1", text: "OctoPrint <version>"}`; the 2.0 form drops `api` |
| `GET /api/server` | | `{version, safemode}` |
| `GET /api/connection` | STATUS | `current{state, port, baudrate, printerProfile}`, `options{ports, baudrates, printerProfiles[{id, name}], portPreference, baudratePreference, printerProfilePreference, autoconnect}`; the 2.0 form has connectors and parameters instead of ports |
| `POST /api/connection` | CONNECTION | `connect`, `disconnect`, `repair`; 204; 412 when the connector's preconditions are not met; in the pre-2.0 form `connect` means the serial connector |
| `GET /api/printer` | STATUS | 409 "Printer is not operational" when not connected; `exclude=temperature,storage,sd,state`; `history=true&limit=N`; `temperature{tool0, bed, chamber: {actual, target, offset}}`; `sd{ready}` only with SD support; `state{text, flags, error}` with flags `operational, printing, cancelling, pausing, resuming, finishing, closedOrError, error, paused, ready, sdReady` |
| `/api/printer/tool`, `/bed`, `/chamber`, `/printhead`, `/command` | CONTROL | 204; 409 when not operational (and for `extrude` while printing, or a missing bed or chamber); `/command` takes exactly one of `command`, `commands`, `script` (400 if mixed); `/api/printer/sd` is an alias of `/storage` |
| `GET /api/job` | STATUS | `job{file{name, path, display, origin, size, date}, estimatedPrintTime, filament{tool0{length, volume}}, user, lastPrintTime}`, `progress{completion, filepos, printTime, printTimeLeft, printTimeLeftOrigin}`, `state`, optional `error`; 2.0 adds `printer` as a `printTimeLeftOrigin` |
| `POST /api/job` | PRINT | 409 for "not operational" is checked before the permission (403); `start` (409 if a job runs), `restart` (409 unless paused), `pause{action: toggle, pause, resume}`, `cancel` (409 unless printing or paused); optional `params` passed to the connector; 204 |
| `GET /api/files[/<origin>]` | FILES_LIST | ETag and Last-Modified; `recursive`, `filter`, `force`; `{files[], free, total}`; entries carry `name, display, origin, path, user, date, size, type, typePath, prints, refs{resource, download, model}, gcodeAnalysis, statistics`; folders have `children` |
| `POST /api/files/{local,printer}` | FILES_UPLOAD | multipart `file`; fields `path, filename, select, print` (default **false**), `userdata, noOverwrite`; select and print are downgraded silently and reported as `effectiveSelect`/`effectivePrint` (no 409 for that); 409 when overwriting the printing file or with `noOverwrite`; 400 for a bad name; **201** with `Location` and `{files{local{name, display, origin, path, refs}}, done, effectiveSelect, effectivePrint}`; `foldername` creates a folder; default limit 1 GB |
| `POST /api/files/<storage>/<path>` | varies | `select{print?, params?}`, `unselect`, `slice`, `analyse`, `refresh_thumbnails`, `copy`, `move`, deprecated `uploadSd`; 415 for non-G-code; 409 when not ready. `DELETE` (FILES_DELETE): 409 in use, 404 missing |
| `GET /api/settings` | filtered by permission | `webcam` only with WEBCAM: `webcamEnabled, timelapseEnabled, webcams[], defaultWebcam, snapshotWebcam`, plus the read-only legacy keys `streamUrl, snapshotUrl, flipH, flipV, rotate90, streamRatio` from the default webcam |
| `GET /api/currentuser` | | `{name, permissions[], groups[]}` |
| `POST /api/login` | | `{user, pass, remember}` or `{passive: true}`; 200 with the user record and `session`; wrong credentials **403**; 400 without either. Clients use a passive login with an API key to get the `session` for the push socket's `auth` message. `POST /api/logout` returns the anonymous user (the docs say 204) |

## Authentication [source]

- The key is read from the `apikey` request value, then the `X-Api-Key` header, then
  `Authorization: Bearer <key>`.
- **Every denial is 403**, anonymous requests included (`Permissions.X.require(403)`).
- Permissions in 2.0.2: ADMIN, STATUS, CONNECTION, WEBCAM, SYSTEM, FILES_LIST, FILES_UPLOAD,
  FILES_DOWNLOAD, FILES_DELETE, FILES_SELECT, PRINT, GCODE_VIEWER, MONITOR_TERMINAL, CONTROL, SLICE,
  the TIMELAPSE ones, SETTINGS_READ, SETTINGS; the app-keys plugin adds PLUGIN_APPKEYS_GRANT and
  PLUGIN_APPKEYS_ADMIN.

## Application keys (the bundled `appkeys` plugin) [docs and source]

1. `GET /plugin/appkeys/probe`: 204 means the flow is available (otherwise clients ask for a key by hand).
2. `POST /plugin/appkeys/request {app, user?}`: 201 with `{app_token, auth_dialog}` and
   `Location: /plugin/appkeys/request/<app_token>`.
3. `auth_dialog` is a login-and-confirm page, `/plugin/appkeys/auth/<app_token>` (since 1.8.0).
4. The client polls `GET /plugin/appkeys/request/<app_token>`: 202 pending, 200 `{api_key}`, 404 denied
   or expired. Poll about once a second; a request not polled for 5 s is dropped (`POLL_TIMEOUT = 5`).
5. The decision is `POST /plugin/appkeys/decision/<user_token>` with `{decision: bool}` (204). The user
   token goes only to the UI; it needs PLUGIN_APPKEYS_GRANT and a recent credentials check.
6. `GET /api/plugin/appkeys` lists keys and pending requests; `POST /api/plugin/appkeys
   {command: generate | revoke, app, user?}`.

Probe, request and poll are unauthenticated by design; a key is only released after a logged-in user
approves. OctoPrint stores the keys **in plain text** (`keys.yaml`) and its list API returns them;
ADR 0014 stores only a keyed hash instead.

## The 2.0 connector API, for the plugin (part B) [source]

- Base class `octoprint.printer.connection.ConnectedPrinter` (with `ConnectedPrinterMixin` and
  `CommonPrinterMixin`), documented under [printer](https://docs.octoprint.org/en/main/modules/printer.html);
  there is no dedicated guide yet.
- Registration is by metaclass: any subclass with a `connector` class attribute registers itself;
  the plugin imports its module in `initialize()`.
- Class level: `connector`, `name`, `connection_options()`, `connection_preconditions_met(params)`
  (false gives 412 on connect).
- Instance level: connect and disconnect; `set_state(ConnectedPrinterState, error)` with states
  DETECTING, CONNECTING, OPERATIONAL, STARTING, PRINTING, PAUSING, PAUSED, RESUMING, CANCELLING,
  FINISHING, CLOSED, ERROR, CLOSED_WITH_ERROR, TRANSFERRING_FILE; `job_progress`, `supports_job`,
  `create_job`; start, pause, resume and cancel print; `set_temperature`; jog, home, extrude, change
  tool; `commands`; `emergency_stop`; `firmware_info`, `error_info`;
  `printer_capabilities = ConnectedPrinterCapabilities(job_on_hold, temperature_offsets)`.
- Events through `ConnectedPrinterListenerMixin`: state changes, temperature updates, job started,
  progress, done, cancelled, paused and resumed, files available and refreshed, upload start and
  done, logs, errors, firmware info, disconnect.
- Printer-side storage through `PrinterFilesMixin` (list, upload with a progress callback, download,
  delete, copy, move, thumbnails, refresh) and `storage_capabilities`; it appears as storage `printer`.
- Only the `serial` connector is bundled. The official external connectors are work in progress:
  BambuConnector (AGPL-3.0, v0.1.1, Python 3.11 or newer) and MoonrakerConnector (needs 2.0.0).
  2.0.3 warns when connector plugins run alongside OctoKlipper.
- **The Bambu connector is the closest model for the M5:** it prints files already on the printer
  (`supports_job` only for the `printer` storage), passes per-job `params` to `start_print`, returns
  `{}` from `connection_options()` and keeps its settings in plugin settings. Packaging: pyproject,
  the `octoprint.plugin` entry point, `__plugin_pythoncompat__`, and a software-update hook.

## Webcam [source]

- `WebcamProviderPlugin.get_webcam_configurations()` returns `Webcam` entries (name, display name,
  snapshot support, flip and rotate, and `compat{stream, snapshot, streamRatio}`), plus
  `take_webcam_snapshot(name)`. The bundled `classicwebcam` has an empty default stream.
- OctoPrint's own snapshot route is `GET /downloads/camera/current` (permission-checked).
- [inferred] `/webcam/?action=stream|snapshot` is mjpg-streamer's convention, wired by OctoPi's
  haproxy, not an OctoPrint route.

## What each client calls [source unless marked]

### Cura OctoPrint plugin

- Discovery by Zeroconf `_octoprint._tcp.local.` (TXT `path`, `version`) or a manual instance with an
  optional user and password.
- Every request sends `X-Api-Key`; with a user and password it also sends a Basic `Authorization`
  header (for reverse proxies).
- App keys: probe 204; request `{"app": "Cura"}` accepting 201 or 202; polls the `Location`; then
  checks the key with `GET /api/settings` (200 valid, 401 invalid, 502/503 "not running").
- On connect: `/api/settings`, `/api/version` (reads `server`; a 404 is tolerated), a passive
  `/api/login` (reads `name`), `GET /api/printerprofiles`.
- Polls `/api/printer` (flags and tool/bed temperatures) and `/api/job` (state, completion, times, file
  name). 409 on `/api/printer` means "reachable, printer not connected", and it may then send
  `POST /api/connection {"command": "connect"}`.
- Reads settings: `feature.sdSupport`, `webcam.streamUrl`, `gcodeAnalysis.runAt`, some `plugins.*`
  (the UFP package switches it to `.ufp` files).
- Uploads to `/api/files/local` with `path`, `file` and optionally `select=true`, `print=true`; 409 means
  "same name as the printing file". Its "wait for analysis" option polls `GET /api/files/local/<path>`
  and then posts `select` with `print`. Controls through `POST /api/job` and `/api/printer/command`.
  No push socket.

### OrcaSlicer

- Connection test: `GET /api/version`; it fails without `api`, and `text` must start with "OctoPrint"
  (a missing `text` passes). Every upload runs the test first.
- Uploads to `/api/files/local` always with `print=true|false`, `path`, optionally its own `plateindex`,
  and `file`; never `select`. Any non-error status counts as success; the body is only logged.
- The device tab adds `X-API-Key` only to `window.fetch()`: page loads, images, MJPEG streams, XHR and
  WebSockets carry no key (why ankerctl's device page needs the LAN site or Caddy's exemptions).

### PrusaSlicer

- 2.9.8 OctoPrint host: as OrcaSlicer without `plateindex`; `api` required, `text` starting with
  "OctoPrint"; `X-Api-Key` only. On master (3.0 alphas) `api` must be a JSON **string**.
- Its PrusaLink host type accepts `text` "PrusaLink" or "OctoPrint", uses `X-Api-Key` or Digest, and
  uploads with `PUT /api/v1/files/<storage>/<path>` or `POST /api/files/<storage>`.

### OctoPod (iOS)

- `X-Api-Key`, optional Basic authentication and custom headers; supports the app-key flow.
- Uses most of the REST API (version, settings, printer and its sub-resources, job, connection, files,
  printer profiles, login, system commands, timelapse, many plugin APIs).
- **Live state needs the push socket** (`/sockjs/websocket`, authenticated with the `session` from a
  passive login), which ankerctl does not plan to emulate in v1.19.0.

### Home Assistant (`octoprint` integration, pyoctoprintapi)

- `X-Api-Key` only. Setup takes host, port, path, SSL options and a **required user name** (for the
  app-key request); [inferred] there is no field to paste a key, so the app-key flow is required.
- App keys: probe must be exactly **204** and request exactly **201** (the token is read from the last
  segment of `Location`); 202 is not accepted.
- The unique ID comes from `GET /api/settings` `plugins.discovery.upnpUuid`: setup fails without it.
  Zeroconf TXT `uuid` and `path`; SSDP too.
- Polls `/api/job` and `/api/printer`; **409 means the printer is offline** (entities unavailable);
  **403 means unauthorised**; 401 gets no special handling.
- Reads the state text, flags, temperatures (actual, target, offset), progress, file name, and the
  camera from `settings.webcam.{webcamEnabled, streamUrl, snapshotUrl, flipH, flipV}`.
- Buttons: `POST /api/job` pause, resume and cancel; `POST /api/system/commands/core/{shutdown,
  reboot, restart}` (expects 204). Also `/api/connection`, `/api/printer/tool`, `/api/printer/bed`,
  `/api/server`. No push socket.

### Printoid and OctoApp [not verified]

Closed source. [inferred] Both use an API key and the push socket like OctoPod; OctoApp also speaks
Moonraker natively and relies on its companion plugin. Out of scope for the emulation.

## How other projects emulate OctoPrint

- **Moonraker** (`octoprint_compat`) [source]: `/api/version` answers
  `{"server": "1.5.0", "api": "0.1", "text": "OctoPrint (Moonraker <version>)"}`; also `/api/server`,
  a fixed admin user for login and currentuser, `/api/settings` with the webcam (and the UFP plugin
  entry when enabled), `/api/job`, `/api/printer`, `/api/printer/command`, `/api/printerprofiles`, upload
  to `/api/files/local`, select through its own storage path. No app keys and no push socket.
- **Prusa-Link** [source]: `/api/version` answers `api: "2.0.0"` and `text: "PrusaLink <version>"`
  ([inferred] so it fails the slicers' OctoPrint host type); login, printer, printer/sd,
  printer/ready, job, files; `X-Api-Key` or Digest.
- **sabrsorensen's ankerctl branches** [source]: a `/webcam` ffmpeg MJPEG proxy, the app-key probe,
  request and poll, settings, printer, job, currentuser, passive login, and `/api/version` claiming
  1.9.0. An earlier revision of its app-key request released a key without any approval step; it was
  closed in `9bf701bd` (2026-06-14) by requiring the key for the request, which also makes the flow
  pointless. Its upload defaulted `print` to true. The fork survey rejects these parts, and ADR 0014
  designs the flow around an explicit approval instead.

## ankerctl's starting point (fork `dev/v1.18`, 2026-12-12) [source]

- `GET /api/version` is public and hard-coded to OctoPrint 1.9.0.
- `POST /api/files/local`: `print` defaults to false, `select` is ignored, 409 when busy, 503 without
  MQTT; it answers 200 with its own `{status, upload_rate_mbps, upload_rate_source}`, not OctoPrint's
  201 shape. The upload is read into memory and sent over PPPP; it is archived only when printing.
- `GET /api/printer`: tool and bed temperatures, `sd.ready=false`, state text Offline, Paused, Printing
  or Operational; 409 when offline (no MQTT for 60 s).
- `GET /api/job`: name and path from the last file name, size and date null, the estimate is elapsed
  plus remaining; always 200.
- Missing: `/api/connection`, `/api/server`, `/api/login`, `/api/currentuser`, `/api/settings`,
  `/webcam`, the app-key plugin, the file list and per-file commands, `POST /api/job`, and the
  `/api/printer/{command,tool,bed,printhead}` controls.
- Auth: a single key (`ANKERCTL_API_KEY`) in `X-Api-Key` or the query string. The SEC-13 guard on
  `POST /api/printer/gcode` blocks motion and homing commands while printing; temperature clamps
  exist only on the filament paths (nozzle 260 °C, 300 °C with an all-metal hotend; bed 100 °C).
- Camera: `/api/camera/stream` (shared MJPEG broadcaster), `/api/camera/frame`, `/api/snapshot`, `/video`.
- MQTT state: print state (idle, preparing, pre-print, printing, paused, failed), progress, elapsed,
  remaining, file name, nozzle and bed temperatures and targets, fan; no layer or speed. Job control:
  pause, resume, stop. Printer storage: `GET /api/files/printer?source=onboard|usb` and printing a
  stored file.
- gunicorn runs one worker with 32 threads; every stream or websocket holds a thread.

## Caddy [docs]

- `basic_auth` takes a matcher, so a named matcher such as "no `X-Api-Key` header" can limit the prompt
  to requests without a key. The header's presence proves nothing: ankerctl must still validate it.
- `forward_auth` sends a copy of each request to an authorisation upstream and continues only on a 2xx;
  [inferred] it could let Caddy check keys with ankerctl, at the cost of a second request per call on
  the Pi 3B (ADR 0015 rejects it for that cost).

## Gotchas

- `/api/version` needs `api` as a **string** and `text` starting with "OctoPrint" (OrcaSlicer,
  PrusaSlicer); Cura reads `server`.
- OctoPrint answers **403** for every authentication failure; Home Assistant only recognises 403, and
  Cura treats 401 like 403. **409** on `/api/printer` means "printer not connected" (Cura, Home
  Assistant).
- App keys: Home Assistant needs exactly 204 and 201; Cura accepts 201 or 202.
- Upload fields differ per client (OrcaSlicer's `plateindex`, Cura's `select`); Cura's analysis wait
  needs `GET`/`POST /api/files/local/<path>`.
- Only OctoPod-class apps need the push socket.
- Home Assistant needs `plugins.discovery.upnpUuid`, and Zeroconf TXT `uuid`/`path` for discovery.
- OrcaSlicer's device tab adds the key to `fetch()` only.
- ankerctl's native routes share prefixes with OctoPrint's: `/api/files/printer` (native list; also
  OctoPrint 2.0's storage name), native `/api/printer/*` subpaths, and native `/api/settings/*` subpaths
  (OctoPrint uses the exact `/api/settings`).
- OctoPrint 2.0.2 is affected by 2.0.3's security fixes. The reference Pi's current trixie card has no
  OctoPrint (only the rollback bookworm card has 2.0.2), so v1.20.0 installs 2.0.3 or newer fresh.
- Cura sends a Basic `Authorization` header when a user and password are set; the compatibility layer
  must ignore it rather than treat it as a failed login.

## Not verified

- Printoid's and OctoApp's calls (closed source).
- OctoPod without the push socket, and slicers' Basic authentication through `user:pass@` URLs: read
  in code, not tested.
- The status code of `/api/printer/sd` when unsupported (assumed 409, like the chamber route).
- Whether Home Assistant accepts relative webcam URLs.
- Nothing above was tested against a live OctoPrint; the contract tests (T-09.2-03) record real 2.0.3
  responses.
