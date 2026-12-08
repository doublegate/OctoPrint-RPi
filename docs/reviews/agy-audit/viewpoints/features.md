# Viewpoint 7: Feature Enhancements & Ecosystem Comparison (`FEAT-`)

**Target Repository:** `doublegate/ankermake-m5-protocol` (`ankerctl`) at commit `2d176d6`  
**Audit Date:** 2026-11-28  
**Deployment Context:** Raspberry Pi 3B (ARMv7, Raspbian 12 Bookworm, Python 3.11.2, systemd `ankerctl.service`, bound to `127.0.0.1:4470`), fronted by Caddy over Tailscale HTTPS (`https://<pi-host>.<tailnet>.ts.net`) with HTTP Basic Auth + slicer path exemptions (`/api/version`, `/api/files/local`) and `ANKERCTL_API_KEY` enforcement.

---

## 1. Executive Summary

`doublegate/ankermake-m5-protocol` at `2d176d6` inherits a mature feature baseline from `Django1982/ankermake-m5-protocol` (v1.11.1 era: multi-printer services, SQLite print history with GCode archives, timelapse assembly, Apprise alerts, Home Assistant MQTT Discovery, filament profiles + guided swap wizard, bed-level heatmap, and API-key authentication) and adds critical production hardening (`a8910f2` persistent sessions, `2d176d6` API-key-bound session fingerprints, and `1856632` SQLite `_connect()` lock-race fix).

Comparing the codebase against upstream forks (`Django1982`, `Ankermgmt`, `anselor`), modern 3D-printer slicer/companion ecosystems (OctoPrint and Moonraker APIs), and Raspberry Pi 3B + Caddy operational realities surfaces **15 concrete enhancement proposals (`FEAT-01` through `FEAT-15`)** across four high-leverage themes:

1. **Immediate Upstream Reliability & UX Bugfixes (`FEAT-01`, `FEAT-02`, `FEAT-03`, `FEAT-08`):**
   - `static/ankersrv.js` drops error details over HTTP/2 (Caddy) because `resp.statusText` is empty (`docs/operations/authentication-and-sessions.md:97-98`, `static/ankersrv.js:2342`).
   - Upstream `Django1982` has **4 high-signal open PRs (#124, #126, #128, #114)** fixing real-world bugs still present at `2d176d6`: HA entities flapping `unavailable` every ~6.5 min, MQTT reconnects during heat-up corrupting print history with false completions, `mqtt_connected`/`pppp_connected` HA sensors permanently stuck `OFF`, offline stack TLS healthchecks, and a leftover German UI string (`Punkt`).
   - Absence of `ProxyFix`, configurable `SESSION_COOKIE_SECURE`, and `ANKERCTL_PUBLIC_URL` causes the Instructions tab to display `<pi-host>.<tailnet>.ts.net:80` behind HTTPS Caddy (`web/__init__.py:2911-2915`, `static/tabs/instructions.html:75`) and causes HA discovery to advertise `http://127.0.0.1:4470/api/snapshot` without `?apikey=` (`web/service/homeassistant.py:553-570`).
   - `static/tabs/home.html:323` caps manual nozzle input using `'M5C' in printer.model`—which is **always false** because hardware model codes are `V8110`/`V8111`, and ignores the per-printer `all_metal_hotend` 300°C setting (`web/__init__.py:1235`).
2. **Slicer & Companion Ecosystem Compatibility (`FEAT-04`, `FEAT-07`):**
   - `ankerctl` implements only **2** OctoPrint endpoints (`GET /api/version`, `POST /api/files/local`) and **0** Moonraker endpoints. Expanding OctoPrint parity (`/api/server`, `/api/connection`, `/api/printer`, `/api/job`, `/api/files`, spec-compliant HTTP `201` upload response, `/api/printer/command|tool|bed`) unlocks Cura, OctoApp, and HA OctoPrint with minimal Pi 3B overhead. A phased Moonraker shim (informed by `Ankermgmt` PR #115) further unlocks OrcaSlicer's live Device tab, Mobileraker, and Fluidd/Mainsail.
   - **Security invariant for Caddy:** Every new `GET` endpoint added for slicers or companion apps **must** be added to `_PROTECTED_GET_PATHS` (`web/__init__.py:6001-6037`) before exempting it from Caddy `basic_auth`, because `_check_api_key()` allows unauthenticated `GET` requests by default.
3. **Raspberry Pi 3B SD-Card & CPU Safeguards (`FEAT-05`, `FEAT-06`, `FEAT-13`):**
   - GCode archives (`web/service/history.py:232-249`) and timelapse videos/snapshots (`web/service/timelapse.py:1108-1133`) have **count/age caps only—zero byte-size disk quotas** and no free-space preflight checks (500 archived GCode files at 40 MB each = 20 GB on an SD card).
   - Timelapse assembly (`web/service/timelapse.py:1289-1301`) invokes `libx264` with default `medium` preset and a 120 s timeout, and `/api/camera/stream` (`web/__init__.py:4626-4728`) spawns a separate 720p `ffmpeg` transcoder per HTTP client with no fan-out or frame cache—both heavy CPU hazards on a quad-core ARMv7 Pi 3B.
   - Bare-metal Linux deployments lack official `systemd`, `logrotate`, and English `.env.example` templates (`packaging/` only has `pyinstaller/`, and `.env.example:62` documents a dead `ANKERCTL_PRINT_CONTROLS` env var).
4. **Operator Productivity & Integrations (`FEAT-09` through `FEAT-15`):**
   - Exposing already-specified MQTT commands (fan speed, print speed, onboard file delete) and HA control buttons (Pause/Resume/Cancel/Cooldown); extracting GCode filament weight/cost into History + Spoolman sync; adding `/api/health/details` + Prometheus `/metrics`; adding consistent backup/export; and adding PWA manifest/mobile UX polish.

---

## 2. Upstream Fork Comparison

### 2.1 Local Git Remotes & Tracking Branches (`$WT` at `2d176d6`)

Read-only inspection of all local remote-tracking refs in `$WT` against `HEAD` (`2d176d6`):

| Remote / Ref | Commit | Status vs `HEAD` (`2d176d6`) | Assessment |
|---|---|---|---|
| `origin/main` | `2d176d6` | Identical (`HEAD`) | 20 fork commits ahead of `django/master` (`51ef4d9`), adding CI/Docker retargeting, curated `AGENTS.md`, persistent API-key sessions (`a8910f2`), API-key fingerprint binding (`2d176d6`), and SQLite `_connect()` lock fix (`1856632`). |
| `django/master` (local ref) | `51ef4d9` | 0 commits ahead of `HEAD` | Baseline adopted at `b1a94e4` (2026-09-12). **Stale relative to live GitHub `Django1982/master` (`0c34c9e`).** |
| `django/codex/add-fan-telemetry` | `8265d72` | **Already merged** (`git diff 54ee458 8265d72` is empty) | Squash-merged into `django/master` via PR #95 (`54ee458`, v1.11.0). Fan telemetry, filament material display, hotend bounds, and PPPP hardening are all present in `HEAD`. |
| `django/fix/forward-to-ha-phantom-complete` | `b173f8a` | **Already merged** | Guard `progress >= 100 and self._state == PrintState.PRINTING` is verified present at `web/service/mqtt.py:1354`. |
| `django/fix/mqtt-cpu-hotloop` | `e2be753` | **Already merged** | Merged into `django/master` via PR #89 (`b0f82c5`, v1.10.10): 10 ms floor removed from `PPPPService`, UDP ACK draining, 90 s MQTT silence watchdog with 5 min backoff, and Reconnect button. |
| `upstream/main` (`anselor`) | `88131a5` | 0 commits ahead of `HEAD` | Historical "exiles" line (last pushed 2025-01-23). All unique M5C/login/IP/temp features were superseded by the `Django1982` baseline. |
| `upstream/exiles-1.1-rebased` | `2e19017` | 0 commits ahead of `HEAD` | Already incorporated historically. |
| `upstream/exiles` | `91eafbe` | 1 historical commit (`Added NaN checks for other numeric fields` in `static/ankersrv.js`, Nov 2024) | Superseded by `Django1982`'s rewritten `static/ankersrv.js` (which already uses `isNaN`/`Number.isFinite` guards). No unique unmerged features remain in `anselor`. |

### 2.2 Live GitHub Upstream Activity (Read-Only `gh api` Snapshot, 2026-11-28)

#### A. `Django1982/ankermake-m5-protocol` (Active Tracked Upstream)

**Merged on `master` after our `51ef4d9` baseline (3 commits):**
1. **`0c34c9e` (2026-09-30) — [PR #110](https://github.com/Django1982/ankermake-m5-protocol/pull/110):** *"Fix uploads failing while another printer records a timelapse"* (`P0k3sm0t`, +136/-27 across `libflagship/ppppapi.py`, `tests/test_protocol_pppp.py`, `README.md`, `documentation/issue77_code_fix.md`).
   - Assigns separate ephemeral local UDP ports for LAN sessions vs discovery sockets and drops UDP replies from non-matching printer IPs/DUIDs.
   - **Important trade-off for this fork:** Switching LAN sessions away from fixed local UDP port `32108` changes stateful firewall (`ufw`) behavior documented in `README.md:270-287`, and the PR author noted *"Testing with physical printers is still pending."* Evaluate carefully before cherry-picking on single-printer Pi 3B installs; high value for multi-printer installs.
2. **`3f5ed1b` (2026-09-30) — [PR #111](https://github.com/Django1982/ankermake-m5-protocol/pull/111)** and **`f5f0c26` (2026-09-30) — [PR #112](https://github.com/Django1982/ankermake-m5-protocol/pull/112):** Python and GitHub Actions dependency updates.

**Open Issues & PRs on `Django1982` (11 open items, Oct–Nov 2026):**

| # | Type | Updated | Author | Summary & Relevance to `doublegate` | URL |
|---|---|---|---|---|---|
| **#128** | PR | 2026-11-27 | `ronschaeffer` | **High value (supersedes #127):** Fixes `HomeAssistantService.update_state()` dropping early updates while `_connected=False` (`web/service/homeassistant.py:325`), sets `mqtt_connected` on first printer MQTT message (not merely broker connect), and reports `pppp_connected` from `PPPPService`. (+102/-3, 6 files incl. tests). | [PR #128](https://github.com/Django1982/ankermake-m5-protocol/pull/128) |
| **#127** | PR | 2026-11-17 | `ronschaeffer` | Earlier polling-based version of #128 (polls `PPPPService.connected` every 5 s). Prefer #128's event-driven approach. | [PR #127](https://github.com/Django1982/ankermake-m5-protocol/pull/127) |
| **#126** / **#125** | PR / Issue | 2026-11-17 | `ronschaeffer` | **High value:** Preserves `PREPARING`/`PRE_PRINT` state across MQTT silent-watchdog reconnects during heat-up (`PENDING_START_RECONNECT_KEEP_SEC=900`) and holds progress=100 for 300 s grace (`PROGRESS_COMPLETE_GRACE_SEC`) so pre-print progress doesn't log a phantom finished print. | [PR #126](https://github.com/Django1982/ankermake-m5-protocol/pull/126) / [Issue #125](https://github.com/Django1982/ankermake-m5-protocol/issues/125) |
| **#124** / **#123** | PR / Issue | 2026-11-17 | `ronschaeffer` | **High value:** Keeps HA MQTT bridge online during silent-printer watchdog restarts (`_watchdog_restart` flag), stopping all HA entities from flapping `unavailable` every ~6.5 min when idle/powered off. | [PR #124](https://github.com/Django1982/ankermake-m5-protocol/pull/124) / [Issue #123](https://github.com/Django1982/ankermake-m5-protocol/issues/123) |
| **#121** | PR | 2026-11-16 | `P0k3sm0t` | Multi-camera side-by-side popup viewer (`cameras.html`/`cameras.js`) with live telemetry overlay, independent MQTT/PPPP/VIDEO/CTRL badges, LAN discovery fallback for camera/upload, and Windows Firewall helper. (+900 LOC across 22 files). | [PR #121](https://github.com/Django1982/ankermake-m5-protocol/pull/121) |
| **#115** | PR | 2026-10-08 | `meowteusz` | Adds 5 AnkerMake PLA+ default filament profiles (Basic, Matte, Metallic, Silk, Glitter) extracted from eufyMake Studio. (+235/-3). | [PR #115](https://github.com/Django1982/ankermake-m5-protocol/pull/115) |
| **#114** | PR | 2026-10-08 | `meowteusz` | **High value (tiny diff +8/-2):** Fixes Mosquitto offline healthcheck TLS (`--cafile`), pins `make-mqtt[-eu].ankermake.com` via `extra_hosts`, replaces leftover German `"Punkt"` string (`static/ankersrv.js:1670`), and documents M5C (`V8110`, fw V3.1.56) offline MQTT verification. | [PR #114](https://github.com/Django1982/ankermake-m5-protocol/pull/114) |
| **#122**, **#118** | PR | 2026-11-23 | `dependabot` | Python (7 updates) and `docker/login-action` (4.6.0→4.7.0) dependency bumps. | [PR #122](https://github.com/Django1982/ankermake-m5-protocol/pull/122) / [PR #118](https://github.com/Django1982/ankermake-m5-protocol/pull/118) |

#### B. `Ankermgmt/ankermake-m5-protocol` (Original Upstream)

- **[PR #115](https://github.com/Ankermgmt/ankermake-m5-protocol/pull/115)** (`chrivers/webserver-mainsail-rpc`, +3453/-358 across 50 files) & **[PR #124](https://github.com/Ankermgmt/ankermake-m5-protocol/pull/124)** (`billyjbryant`, `server.webcams.list`): Original author Christian Iversen built an experimental **Moonraker JSON-RPC + REST API layer** (`web/moonraker/rpc/printer.py`, `server/`, `machine/`), a **Job Queue service** (`web/service/jobqueue.py`), and **multi-slicer GCode metadata parsers** (`web/lib/gcodemeta/ankerslicer.py`, `prusaslicer.py`, `superslicer.py`) to connect Mainsail and slicers. Never merged into `Ankermgmt` or `Django1982`, making it a prime architectural reference for `FEAT-07` and `FEAT-10`.
- **[PR #174](https://github.com/Ankermgmt/ankermake-m5-protocol/pull/174)** (`Django1982`, 2026-09-30): Django1982's full fork PR back to Ankermgmt (already our baseline).
- **Recurring Community Issues:** PPPP firewall/connectivity ([Issue #142](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/142), [#156](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/156), [#171](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/171)), eufyMake Studio `login.json` migration ([#167](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/167), [#161](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/161)), M5C protocol/camera gaps ([#137](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/137), [#149](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/149)), Home Assistant ([#130](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/130), [#173](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/173)), Mainsail/Moonraker support ([#87](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/87)), and PyPI packaging ([#92](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/92)).

#### C. `anselor/ankermake-m5-protocol` & `doublegate/ankermake-m5-protocol`
- `anselor`: Dormant since 2025-01-23; only 1 open PR ([PR #12](https://github.com/anselor/ankermake-m5-protocol/pull/12), already superseded by `HEAD`).
- `doublegate`: 0 open issues/PRs.

---

## 3. Slicer & Companion Ecosystem API Compatibility Matrix

### 3.1 Current `ankerctl` Implementation Audit (`web/__init__.py`)

Only **two** OctoPrint-compatible routes exist today:

1. **`GET /api/version`** (`web/__init__.py:3074-3082`):
   - Returns HTTP `200`: `{"api": "0.1", "server": "1.9.0", "text": "OctoPrint 1.9.0"}`.
   - Unauthenticated `GET` (not in `_PROTECTED_GET_PATHS`), exempted in Caddy (`docs/operations/caddy-and-slicer-access.md:31`).
2. **`POST /api/files/local`** (`web/__init__.py:3260-3308`):
   - Accepts multipart `file` and form `print` (`"true"`/`"false"`, defaults `"false"`).
   - **Gaps / non-conformance confirmed in code:**
     - **Missing `file` returns HTML 400:** `fd = request.files["file"]` (`web/__init__.py:3275`) raises Werkzeug `BadRequestKeyError` (HTML error page) instead of OctoPrint JSON `{"error": "No file part"}`.
     - **Non-standard response payload & status code:** Returns HTTP `200` `{"status": "ok", "upload_rate_mbps": ..., "upload_rate_source": ...}` (`web/__init__.py:3304-3308`) instead of OctoPrint's HTTP `201` `{"files": {"local": {"name": ..., "path": ..., "origin": "local", "refs": {...}}}, "done": true}`. Clients such as Cura's OctoPrint plugin and OctoApp inspect `done` / `files.local`.
     - **`select` and `path` form fields ignored:** Slicers pass `select=true` and optional `path=subfolder/`.
     - **Upload-only (`print=false`) limitation:** `FileTransferService.send_bytes()` (`web/service/filetransfer.py:100,148-160`) skips both `history.archive_upload()` and `FileTransfer.END`. On AnkerMake M5 firmware, PPPP transfers without `END` are not reliably persisted as browsable jobs (hence `README.md:162` advises *"use Send and Print — jobs are uploaded for immediate printing rather than stored for later"*). Staging upload-only files into a local `ankerctl` library (with one-click print later) would make `print=false` genuinely useful.

### 3.2 OctoPrint vs Moonraker vs `ankerctl` Compatibility Matrix

| Capability | OctoPrint API | Moonraker API | `ankerctl` (`2d176d6`) | Clients Requiring It |
|---|---|---|---|---|
| **Handshake / Version** | `GET /api/version`, `GET /api/server` | `GET /server/info`, `GET /printer/info` | `/api/version` only (`web/__init__.py:3074`) | OrcaSlicer, PrusaSlicer, SuperSlicer, Bambu Studio, Cura, OctoApp, Mobileraker, HA |
| **Connection State** | `GET /api/connection` | `GET /printer/info` (`state: ready`) | **Missing** | Cura OctoPrint plugin, OctoApp, HA OctoPrint |
| **File Upload & Print** | `POST /api/files/local` (`file`, `select`, `print`, `path` -> `201` + `files.local`) | `POST /server/files/upload` (`file`, `print`, `root=gcodes` -> `201` + `item`) | Partial `/api/files/local` (`200` non-spec JSON; `print=false` not staged) | All slicers (OctoPrint or Klipper/Moonraker host types) |
| **File Listing & Delete** | `GET /api/files`, `GET /api/files/local`, `DELETE /api/files/local/<path>` | `GET /server/files/list`, `DELETE /server/files/gcodes/<path>` | **Missing** (ankerctl uses `/api/files/printer` + `/api/history`) | Cura, OctoApp, Fluidd, Mainsail, Mobileraker, OrcaSlicer Device tab |
| **Live Printer Temps & State** | `GET /api/printer` (`temperature.tool0`, `bed`, `state.flags`) | `GET /printer/objects/query?heater_bed&extruder&fan` | **Missing** (data exists in `MqttQueue.get_state()` at `web/service/mqtt.py:1709`) | Cura monitor, OctoApp, HA OctoPrint, OrcaSlicer Device tab, Mobileraker |
| **Active Job & Progress** | `GET /api/job` (`job.file`, `progress.completion`, `printTime`, `printTimeLeft`) | `GET /printer/objects/query?print_stats&display_status&virtual_sdcard` | **Missing** (data exists in `MqttQueue.get_state()`) | Cura monitor, OctoApp, HA OctoPrint, Mobileraker, Fluidd/Mainsail |
| **Job Control (Pause/Resume/Cancel)** | `POST /api/job` (`command: pause\|cancel\|start\|restart`) | `POST /printer/print/pause`, `/resume`, `/cancel`, `/start` | **Missing** (ankerctl uses `/api/printer/control`) | Cura, OctoApp, Mobileraker, HA OctoPrint, Fluidd/Mainsail |
| **Raw GCode & Temp Set** | `POST /api/printer/command`, `/api/printer/tool`, `/api/printer/bed`, `/api/printer/printhead` | `POST /printer/gcode/script` | **Missing** (ankerctl uses `/api/printer/gcode`) | Cura, OctoApp, Mobileraker, Mainsail/Fluidd |
| **Webcam Discovery** | `GET /api/settings` (`webcam.streamUrl`, `snapshotUrl`) | `GET /server/webcams/list` | **Missing** (ankerctl uses `/api/camera/stream`, `/api/camera/frame`) | Cura, OctoApp, Mobileraker, Mainsail/Fluidd |
| **Live Push Updates** | SockJS `/sockjs` (optional; most clients poll) | JSON-RPC 2.0 `/websocket` (`notify_status_update`) | Native `/ws/mqtt` only | Mainsail, Fluidd, Mobileraker, OrcaSlicer Device tab |

### 3.3 Caddy Reverse-Proxy & Authentication Security Interaction

In this deployment (`docs/operations/caddy-and-slicer-access.md:30-36`), Caddy enforces `basic_auth` globally except for explicitly exempted slicer paths:
```caddyfile
@protected not path /api/version /api/files/local
```
**Critical architectural constraint:** `ankerctl`'s `_check_api_key()` (`web/__init__.py:6111-6182`) allows **unauthenticated `GET`** requests unless the path is listed in `_PROTECTED_GET_PATHS` (`web/__init__.py:6001-6037`) or matches an explicit prefix check (`is_debug_path`, `is_timelapse_path`).
- **Rule for any new OctoPrint/Moonraker endpoint:** Every new `GET` endpoint (except `GET /api/version` / `GET /api/health` liveness banners) **MUST** be protected inside `_PROTECTED_GET_PATHS` (or a new `_PROTECTED_GET_PREFIXES` tuple covering `/api/printer`, `/api/job`, `/api/files`, `/api/connection`, `/api/server`, `/api/settings`, `/server/`, `/printer/`, `/machine/`) **before** adding those paths to Caddy's `@protected` exemption!
- Because both OctoPrint clients (OrcaSlicer, PrusaSlicer, Cura, OctoApp, HA) and Moonraker clients (OrcaSlicer Klipper mode, Mobileraker, HA Moonraker) support the `X-Api-Key` header, protecting all new endpoints with `ankerctl`'s existing `X-Api-Key` check (`web/__init__.py:6149-6151`) keeps the Pi 3B deployment defense-in-depth intact even when Caddy exempts those paths from `basic_auth`.

---

## 4. Prioritized Feature Roadmap Table

Ranked by impact-to-effort ratio for this fork and the Raspberry Pi 3B + Caddy + Tailscale deployment:

| Rank | ID | Title | Priority | Effort | Status | Pi 3B Suitability |
|---|---|---|---|---|---|---|
| 1 | **FEAT-01** | Fix HTTP/2 Empty `statusText` Error Reporting & Shared JS Fetch Helper | High | S (2–3 h) | `CONFIRMED` | Excellent (zero runtime overhead) |
| 2 | **FEAT-02** | Adopt Upstream `Django1982` Reliability Fixes (PRs #124, #126, #128, #114) | High | S (3–5 h) | `CONFIRMED` | Excellent (reduces HA churn/CPU) |
| 3 | **FEAT-03** | First-Class Reverse-Proxy Support (`ProxyFix`, `SESSION_COOKIE_SECURE`, `ANKERCTL_PUBLIC_URL`) | High | S (3–4 h) | `CONFIRMED` | Essential for Caddy/Tailscale |
| 4 | **FEAT-05** | Byte-Size Disk Quotas, Free-Space Guards & Pi-Friendly Timelapse Encoding | High | M (6–8 h) | `CONFIRMED` | Critical (protects SD card & CPU) |
| 5 | **FEAT-04** | Complete OctoPrint REST API Compatibility Layer (Slicers, Cura, OctoApp, HA) | High | M (6–10 h) | `CONFIRMED` | Excellent (in-memory state reads) |
| 6 | **FEAT-06** | Shared MJPEG Broadcaster, Short-TTL Frame Cache & Pi Stream Caps | High | M (5–8 h) | `CONFIRMED` | Critical (eliminates multi-ffmpeg CPU spikes) |
| 7 | **FEAT-08** | Fix M5/M5C Hardware Capability Parity & Home-Tab Nozzle Temp Limit Bug | Medium | S (3–4 h) | `CONFIRMED` | Excellent (zero overhead) |
| 8 | **FEAT-11** | Rich `/api/health/details` Readiness Endpoint & Prometheus `/metrics` | Medium | S (3–4 h) | `CONFIRMED` | Excellent (lightweight text scrape) |
| 9 | **FEAT-13** | Official Bare-Metal Linux Packaging (`systemd`, `logrotate`, `.env.example` cleanup) | Medium | S (3–4 h) | `CONFIRMED` | Essential (reproducible Pi ops) |
| 10 | **FEAT-12** | Consistent Config & SQLite Backup / Export / Restore (API + CLI) | Medium | S (3–5 h) | `CONFIRMED` | High (SD-card disaster recovery) |
| 11 | **FEAT-09** | Expose Unused MQTT Controls (Fan, Speed, File Delete) & HA Action Buttons | Medium | S (4–6 h) | `CONFIRMED` | Excellent (MQTT-only) |
| 12 | **FEAT-10** | GCode Filament Weight/Cost Analytics in History + Optional Spoolman Sync | Medium | S (4–6 h) | `CONFIRMED` | Good (one-time header scan on upload) |
| 13 | **FEAT-07** | Thin Moonraker HTTP + Optional JSON-RPC Shim (OrcaSlicer Device Tab / Mainsail) | Medium | L (16–24 h) | `CONFIRMED` | Good (Phase 1 HTTP is trivial on Pi) |
| 14 | **FEAT-15** | Adopt Upstream PLA+ Filament Profiles (PR #115) & Selective PR #121 Badge Fixes | Low | S (2–3 h) | `CONFIRMED` | Good (keep multi-cam opt-in on Pi) |
| 15 | **FEAT-14** | PWA Manifest, Mobile Touch Polish & Explicit Session-Expiry Re-Auth UX | Low | S (3–4 h) | `CONFIRMED` | Excellent (client-side only) |

---

## 5. Detailed Feature Proposals

### FEAT-01: Fix HTTP/2 Empty `statusText` Error Reporting & Shared JS Fetch Helper
- **Priority:** High | **Effort:** S (2–3 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `docs/operations/authentication-and-sessions.md:97-98` explicitly flags the open bug (`HTTP Error 401: ` over HTTP/2).
  - `static/ankersrv.js:2342`: `flash_message(\`HTTP Error ${resp.status}: ${resp.statusText}\`, "danger");` never parses the JSON `error` field on non-2xx login responses.
  - `static/ankersrv.js:5433`, `5509`, `5916`: `data.error || resp.statusText` collapses to an empty string whenever a reverse proxy (Caddy) returns a non-JSON 401/502/504 over HTTP/2 (RFC 9113 omits reason phrases).
- **Value / Impact (Pi 3B Suitability):** Immediate UX improvement for every browser write failure behind Caddy HTTP/2; zero CPU/RAM cost on Pi 3B. Also clarifies 401 errors by pointing users to re-authenticate via `?apikey=...`.
- **Concrete Implementation Sketch:**
  1. Add a shared helper `extractHttpError(resp, data)` in `static/ankersrv.js` that resolves `data?.error || data?.message || resp.statusText || \`HTTP ${resp.status}\`` (and appends a hint on HTTP `401` when API key auth is active).
  2. Replace lines `2342`, `5433`, `5509`, `5916` (and audit all remaining `fetch()` callers in `static/ankersrv.js`) to parse `await resp.json().catch(() => ({}))` and route through `extractHttpError()`.
  3. Add a unit/static check in `tests/` ensuring no `resp.statusText` is interpolated without a numeric `resp.status` fallback.

---

### FEAT-02: Adopt Upstream `Django1982` Reliability Fixes (PRs #124, #126, #128, #114) & Evaluate PR #110
- **Priority:** High | **Effort:** S (3–5 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - **PR #128** ([link](https://github.com/Django1982/ankermake-m5-protocol/pull/128)): Confirmed in `web/service/homeassistant.py:325` (`if not self._enabled or not self._connected: return` drops early `mqtt_connected=True` updates before `connect_async()` finishes) and `web/service/homeassistant.py:67` (`pppp_connected` is initialized `False` and never updated anywhere in the repo).
  - **PR #124** ([link](https://github.com/Django1982/ankermake-m5-protocol/pull/124), fixes [Issue #123](https://github.com/Django1982/ankermake-m5-protocol/issues/123)): Confirmed in `web/service/mqtt.py` — silent-printer watchdog `ServiceRestartSignal` calls `worker_stop()` -> `self._ha.stop()`, publishing `offline` every ~390 s when idle/powered off.
  - **PR #126** ([link](https://github.com/Django1982/ankermake-m5-protocol/pull/126), fixes [Issue #125](https://github.com/Django1982/ankermake-m5-protocol/issues/125)): Confirmed in `web/service/mqtt.py` — `worker_start()` unconditionally resets `PREPARING`/`PRE_PRINT` state on watchdog reconnect, causing pre-print `ct=1001` progress=100 to log a phantom finished print.
  - **PR #114** ([link](https://github.com/Django1982/ankermake-m5-protocol/pull/114)): Confirmed leftover German string `Auto-Leveling… Punkt ${escapeHtml(point)} / ${total}` at `static/ankersrv.js:1670`, plus `docker-compose_offline.yaml` Mosquitto healthcheck missing `--cafile`.
  - **PR #110** ([link](https://github.com/Django1982/ankermake-m5-protocol/pull/110), merged on `django/master` as `0c34c9e`): Multi-printer PPPP UDP socket port isolation.
- **Value / Impact (Pi 3B Suitability):** Eliminates three real production bugs (false print completions, HA unavailability flapping, dead HA connectivity sensors) and lowers reconnect/HA-discovery churn on Pi 3B. Keep PR #110 behind explicit evaluation/config flag (`PPPP_FIXED_LOCAL_PORT=32108` default or opt-in ephemeral ports) so strict `ufw` setups do not regress.
- **Concrete Implementation Sketch:**
  1. Port PR #124 (`_watchdog_restart` flag in `MqttQueue.worker_run()`/`worker_stop()`), PR #126 (`_reset_print_state_for_reconnect()` + `PROGRESS_COMPLETE_GRACE_SEC=300`), and PR #128 (cache state in `HomeAssistantService.update_state()` even before `_connected`, publish in `_on_connect()`, update `mqtt_connected` on first printer message, update `pppp_connected` in `PPPPService`).
  2. Apply PR #114's 3-file diff (`docker-compose_offline.yaml`, `static/ankersrv.js:1670`, `static/i18n/en_EN.json`).
  3. Port each PR's regression tests into `tests/test_mqttqueue_service.py`, `tests/test_homeassistant_service.py`, and `tests/test_service_recovery_paths.py`.

---

### FEAT-03: First-Class Reverse-Proxy Support (`ProxyFix`, `SESSION_COOKIE_SECURE`, `ANKERCTL_PUBLIC_URL`)
- **Priority:** High | **Effort:** S (3–4 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `web/__init__.py:287-294,621-628`: No `ProxyFix` middleware (`Werkzeug<3.2` is already in `requirements.txt:13`); `SESSION_COOKIE_SECURE` is never configured (so cookies lack the `Secure` attribute behind Caddy TLS termination, verified in `docs/operations/authentication-and-sessions.md:47`).
  - `web/__init__.py:2911-2915` + `static/tabs/instructions.html:75`: When `request.host` has no `:port` (standard HTTPS on 443 via Caddy), `app_root()` hardcodes `request_port = "80"`, rendering `<kbd id="octoPrintHost"><pi-host>.<tailnet>.ts.net:80</kbd>`—which fails in OrcaSlicer/PrusaSlicer!
  - `web/service/homeassistant.py:553-558,587-590`: Builds HA camera URLs from `FLASK_HOST`/`FLASK_PORT` (resolving to `http://127.0.0.1:4470/...` on this Pi), and line `557` omits `?apikey=...` from the MQTT discovery camera `url_template`.
- **Value / Impact (Pi 3B Suitability):** Directly solves three reverse-proxy sharp edges on the Caddy + Tailscale Pi 3B deployment with zero performance cost.
- **Concrete Implementation Sketch:**
  1. Add opt-in `ANKERCTL_TRUST_PROXY_HOPS` (int, default `0`; set `1` behind Caddy) to wrap `app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops, x_port=hops)` in `web/__init__.py`.
  2. Support `FLASK_SESSION_COOKIE_SECURE` / `ANKERCTL_SESSION_COOKIE_SECURE` (`auto` | `true` | `false`, where `auto` sets `Secure` when `ProxyFix` reports `https` or `ANKERCTL_PUBLIC_URL` starts with `https://`).
  3. Add `ANKERCTL_PUBLIC_URL` (e.g., `https://<pi-host>.<tailnet>.ts.net`). Use it (or `request.url_root` after `ProxyFix`) in `app_root()` so `instructions.html` renders the exact copy-pasteable slicer URL without `:80`, and in `HomeAssistantService._publish_discovery()` / `_ha_web_urls()` (including `?apikey=` when configured).

---

### FEAT-04: Complete OctoPrint REST API Compatibility Layer
- **Priority:** High | **Effort:** M (6–10 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `web/__init__.py:3074-3082` (`GET /api/version`) and `3260-3308` (`POST /api/files/local`) are the only OctoPrint routes.
  - Missing `GET /api/server`, `GET /api/connection`, `GET /api/printer`, `GET /api/job`, `POST /api/job`, `GET /api/files`, `GET /api/files/local`, `POST /api/printer/command`, `POST /api/printer/tool`, `POST /api/printer/bed`, and `GET /api/settings`.
  - `POST /api/files/local` raises HTML 400 if `file` is missing (`web/__init__.py:3275`), returns HTTP `200` non-spec JSON (`3304-3308`), and does not locally stage `print=false` uploads (`web/service/filetransfer.py:100,148-160`).
- **Value / Impact (Pi 3B Suitability):** Unlocks UltiMaker Cura (OctoPrint Connection plugin), OctoApp (iOS/Android), the official Home Assistant OctoPrint integration, and full PrusaSlicer/OrcaSlicer/SuperSlicer upload semantics (including real upload-without-print staging). Very Pi-friendly: read endpoints serve cached in-memory telemetry from `MqttQueue.get_state()` (`web/service/mqtt.py:1709`) with no extra printer I/O.
- **Concrete Implementation Sketch:**
  1. Create a Flask Blueprint `web/api/octoprint.py` registered on `app`, cleanly separating OctoPrint translation from native routes (also reducing pressure on the 6,182-line `web/__init__.py`).
  2. Upgrade `POST /api/files/local`:
     - Validate `"file" in request.files` and return JSON `400` if absent.
     - Accept `select`, `print`, and `path`. When `print=false`, archive the file in a local staging folder (or `PrintHistory` archive) with `status="staged"` so it can be launched later from the UI or `POST /api/files/local/<name>` (`{"command": "select", "print": true}`).
     - Return HTTP `201` with OctoPrint-compliant `{"files": {"local": {"name": ..., "path": ..., "origin": "local", "size": ..., "refs": {"resource": ..., "download": ...}}}, "done": true, "status": "ok", "upload_rate_mbps": ..., "upload_rate_source": ...}` (preserves existing keys for backward compatibility).
  3. Implement read endpoints mapped from `MqttQueue.get_state()`:
     - `GET /api/server` -> `{"version": "1.9.0", "safemode": null}`
     - `GET /api/connection` -> `{"current": {"state": "Operational"|"Printing"|"Paused"|"Closed", "port": "mqtt", "printerProfile": "_default"}, "options": {...}}`
     - `GET /api/printer` -> `{"temperature": {"tool0": {"actual": ..., "target": ...}, "bed": {"actual": ..., "target": ...}}, "state": {"text": ..., "flags": {"operational": ..., "printing": ..., "paused": ..., "ready": ..., "error": False}}}`
     - `GET /api/job` -> `{"job": {"file": {"name": ...}, "estimatedPrintTime": ...}, "progress": {"completion": ..., "printTime": ..., "printTimeLeft": ...}, "state": ...}`
     - `GET /api/files` / `GET /api/files/local` -> list locally staged/archived GCode files with sizes, dates, and `refs`.
     - `GET /api/settings` -> minimal OctoPrint settings stub exposing `webcam.streamUrl` (`/api/camera/stream`) and `webcam.snapshotUrl` (`/api/camera/frame`).
  4. Implement write endpoints mapped to existing `MqttQueue` methods (preserving `_hotend_nozzle_max_c()` clamping and printing motion guards!):
     - `POST /api/job` (`cancel`->4, `pause/pause`->2, `pause/resume`->3, `restart`->0)
     - `POST /api/printer/command` (`{"commands": [...]}` -> `mqtt.send_gcode(...)` with existing `_gcode_unsafe_while_printing` guard)
     - `POST /api/printer/tool` (`target.tool0` clamped via `_hotend_nozzle_max_c()`) & `POST /api/printer/bed` (`target` clamped to `HOTEND_BED_MAX_C=100`).
  5. **Security gate:** Add `/api/server`, `/api/connection`, `/api/printer`, `/api/job`, `/api/files`, `/api/files/local`, and `/api/settings` to `_PROTECTED_GET_PATHS` in `web/__init__.py:6001-6037`, and document the matching Caddyfile exemption snippet in `docs/operations/caddy-and-slicer-access.md`.

---

### FEAT-05: Byte-Size Disk Quotas, Free-Space Guards & Pi-Friendly Timelapse Encoding
- **Priority:** High | **Effort:** M (6–8 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `web/service/history.py:18-19,232-249,262-284`: `archive_upload()` stores every full uploaded GCode file in `~/.config/ankerctl/gcode_archive/`. Pruning enforces only `PRINT_HISTORY_RETENTION_DAYS=90` and `PRINT_HISTORY_MAX_ENTRIES=500`—**zero byte quota**. 500 typical OrcaSlicer GCode files (20–80 MB each) consume **10–40 GB**, risking silent SD-card exhaustion on a Pi 3B.
  - `web/service/timelapse.py:1108-1133,1336-1363`: Prunes videos and snapshot collections only by `TIMELAPSE_MAX_VIDEOS` (default 10), keeping BOTH the assembled `.mp4` and every raw `.jpg` frame (`_archive_snapshot_frames`) with no byte quota and no `shutil.disk_usage()` check.
  - `web/service/timelapse.py:1289-1301`: Invokes `ffmpeg ... -c:v libx264 -pix_fmt yuv420p` with default `-preset medium` (slow on ARMv7 Cortex-A53) and hardcoded `timeout=120` with no `-threads` cap or `nice` priority—risking thermal throttling, web UI stalls, and 120 s assembly timeouts on long prints.
- **Value / Impact (Pi 3B Suitability):** Critical operational safety for Raspberry Pi 3B SD cards and 1 GB RAM / 4-core ARMv7 CPUs. Prevents out-of-space SQLite corruption and failed timelapses.
- **Concrete Implementation Sketch:**
  1. Add env/config knobs:
     - `PRINT_HISTORY_MAX_ARCHIVE_MB` (default e.g. `1024`, `0` = unlimited) and optional `PRINT_HISTORY_ARCHIVE_GZIP=true` (GCode compresses ~4–6× with gzip, cutting SD wear & space by ~80% with transparent decompression on reprint!).
     - `TIMELAPSE_MAX_STORAGE_MB` (default e.g. `2048`), `TIMELAPSE_KEEP_RAW_FRAMES` (`false` option to delete raw JPGs after successful MP4 assembly), `DISK_MIN_FREE_MB` (default `512`).
     - `TIMELAPSE_FFMPEG_PRESET` (default `veryfast`, Pi recommended `ultrafast`), `TIMELAPSE_FFMPEG_CRF` (default `24`), `TIMELAPSE_FFMPEG_THREADS` (default `2` on low-core hosts), `TIMELAPSE_ENCODE_TIMEOUT_SEC` (default `300`), plus `preexec_fn=lambda: os.nice(10)` on POSIX.
  2. Enforce byte quotas (oldest-first eviction, never touching active `status='started'` prints) inside `PrintHistory._prune()` and `TimelapseService._prune_old_videos()`/`_prune_old_snapshot_collections()`.
  3. Add a `shutil.disk_usage()` preflight guard before `archive_upload()` and `_take_snapshot()` that skips non-essential media writes (emitting a sticky alert via `_record_printer_alert`) rather than filling the root filesystem.

---

### FEAT-06: Shared MJPEG Broadcaster, Short-TTL Frame Cache & Pi-Friendly Stream Caps
- **Priority:** High | **Effort:** M (5–8 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `web/__init__.py:4626-4728` and `web/camera.py:341-367`: Every `GET /api/camera/stream` spawns its own dedicated `ffmpeg` subprocess transcoding H.264 -> 1280×720 MJPEG at 5 fps. Two concurrent viewers (e.g., Home Assistant + browser or mobile) spawn two full `ffmpeg` processes on Pi 3B.
  - `web/__init__.py:4565-4596`: Every `GET /api/camera/frame` spawns a fresh `ffmpeg` process to decode a single frame from `/video`, with no short-TTL cache or concurrency limiter.
- **Value / Impact (Pi 3B Suitability):** High CPU/RAM savings on Pi 3B. One shared `ffmpeg` transcoder serves N MJPEG clients AND instantaneously satisfies `/api/camera/frame` (zero extra `ffmpeg` forks while streaming!).
- **Concrete Implementation Sketch:**
  1. Introduce a per-printer `MjpegBroadcaster` (in `web/camera.py` or `web/service/mjpeg.py`) using a reference-counted single `ffmpeg` producer, a `threading.Condition`, and a `latest_jpeg` + `frame_seq` slot (no unbounded queues; slow clients naturally drop intermediate frames).
  2. Serve `/api/camera/frame` directly from `latest_jpeg` whenever a frame `< 2.0 s` old exists; fall back to single-shot `ffmpeg` only when idle, guarded by a per-printer `Semaphore(1)` (coalescing concurrent snapshot polls).
  3. Add configurable defaults: `CAMERA_STREAM_MAX_WIDTH` (e.g. `848` for Pi 3B SD mode vs `1280`), `CAMERA_STREAM_DEFAULT_FPS` (default `5`, Pi recommended `2–3`), `CAMERA_STREAM_QUALITY` (`5–10`), and `CAMERA_MAX_TRANSCODERS` (default `1` per printer).

---

### FEAT-07: Thin Moonraker HTTP + Optional JSON-RPC Shim
- **Priority:** Medium | **Effort:** L (16–24 h; Phase 1 HTTP-only: 8–10 h, Phase 2 WS JSON-RPC: 8–14 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `Ankermgmt` [PR #115](https://github.com/Ankermgmt/ankermake-m5-protocol/pull/115) (`chrivers/webserver-mainsail-rpc`) and [PR #124](https://github.com/Ankermgmt/ankermake-m5-protocol/pull/124) demonstrated feasibility of translating `ankerctl` MQTT/PPPP state to Moonraker RPC/REST for Mainsail & slicers, but were never merged.
  - Community demand tracked in `Ankermgmt` [Issue #87](https://github.com/Ankermgmt/ankermake-m5-protocol/issues/87) (Mainsail support).
  - Currently zero `/server/*` or `/printer/*` Moonraker routes exist in `web/__init__.py`.
- **Value / Impact (Pi 3B Suitability):** Unlocks OrcaSlicer's native `Octo/Klipper` Moonraker upload + integrated Device tab, Mobileraker mobile app (with native push/live activities), Fluidd/Mainsail dashboards, and the Home Assistant Moonraker integration. Phase 1 (HTTP REST only) has negligible Pi 3B memory/CPU footprint.
- **Concrete Implementation Sketch:**
  1. **Phase 1 — Thin HTTP REST Blueprint (`web/api/moonraker.py`, opt-in via `ANKERCTL_MOONRAKER_ENABLED=true`):**
     - `GET /server/info` (Klippy connected, `api_version`)
     - `GET /printer/info` (`state: "ready"`, hostname, firmware string)
     - `GET /printer/objects/list` & `GET /printer/objects/query` mapping `MqttQueue.get_state()` onto `extruder`, `heater_bed`, `fan`, `print_stats`, `display_status`, `virtual_sdcard`, `gcode_move` (Z-offset)
     - `POST /server/files/upload` (delegates to `FileTransferService.send_file()`, returning `{"item": {"path": ..., "root": "gcodes"}}`)
     - `GET /server/files/list` & `GET /server/files/metadata` (from archived/staged GCode + `cli/util.py` metadata)
     - `POST /printer/print/pause`, `/resume`, `/cancel`, `POST /printer/gcode/script`
     - `GET /server/webcams/list` (returning `/api/camera/stream` & `/api/camera/frame`)
  2. **Phase 2 — Optional `/websocket` JSON-RPC 2.0 handler** (via existing `flask-sock`) supporting `server.info`, `printer.objects.subscribe`, and pushing `notify_status_update` deltas from `MqttQueue` for Mainsail/Fluidd/Mobileraker.
  3. **Auth & Caddy:** Protect `/server/*`, `/printer/*`, `/machine/*`, and `/websocket` via `X-Api-Key` (Moonraker's native header!) in `_check_api_key()` and `_validate_ws_auth()` before exempting them from Caddy `basic_auth`.

---

### FEAT-08: Fix M5/M5C Hardware Capability Parity & Home-Tab Nozzle Temp Limit Bug
- **Priority:** Medium | **Effort:** S (3–4 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `static/tabs/home.html:323`: `max="{{ 300 if printer and 'M5C' in printer.model else 260 }}"` — `printer.model` stores Anker hardware codes (`"V8111"` for M5, `"V8110"` for M5C; confirmed via `web/camera.py:20` and `libflagship/httpapi.py:190`), so `'M5C' in printer.model` is **always false**! Furthermore, it ignores the per-printer All-Metal Hotend setting (`_hotend_nozzle_max_c()` at `web/__init__.py:1235`), and `static/ankersrv.js:3342` clamps manual nozzle input to that `max` attribute!
  - `web/service/homeassistant.py:381`: Hardcodes `"model": "M5"` in `_device_info()` regardless of whether the printer is an M5 (`V8111`) or M5C (`V8110`).
  - `web/service/mqtt.py:1267-1292` / `documentation/MQTT_COMMANDS.md:87-88` note M5C intermittent missing `targetTemp`; `documentation/offline-feasibility.md` omits M5C verification (covered by `Django1982` PR #114).
- **Value / Impact (Pi 3B Suitability):** Fixes a real functional bug preventing M5C (`V8110`) and All-Metal M5 owners from setting >260°C on the Home tab, and eliminates scattered hardcoded model checks. Zero Pi overhead.
- **Concrete Implementation Sketch:**
  1. Add a centralized `MODEL_CAPABILITIES` registry in `cli/model.py` (`"V8111": {"display_name": "M5", "has_camera": True, "default_all_metal_hotend": False, "bed_size_mm": (235, 235, 250)}`, `"V8110": {"display_name": "M5C", "has_camera": False, "default_all_metal_hotend": True, "bed_size_mm": (220, 220, 250)}`).
  2. Update `_hotend_nozzle_max_c()` (`web/__init__.py:1235`) to default to 300°C for `V8110` (M5C ships with an all-metal hotend) and pass `nozzle_max_temp` into `render_template("index.html", ...)` AND into `/api/printer/runtime-state` so `static/tabs/home.html:323` and `static/ankersrv.js` dynamically update `#set-nozzle-temp[max]` when switching printers or toggling All-Metal Hotend.
  3. Pass actual model display name (`M5` / `M5C`) into `HomeAssistantService._device_info()`.

---

### FEAT-09: Expose Unused MQTT Printer Controls (Fan Speed, Print Speed, File Delete) & HA Action Buttons
- **Priority:** Medium | **Effort:** S (4–6 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `specification/mqtt.stf:77,80,131` and `documentation/MQTT_COMMANDS.md:40,41,58` already define `ZZ_MQTT_CMD_FAN_SPEED` (`0x3ed`), `ZZ_MQTT_CMD_PRINT_SPEED` (`0x3ee`), and `ZZ_MQTT_CMD_DELETE_GCODE_FILE` (`0x408`).
  - `web/service/mqtt.py:1947-2108` implements only 4 `send_*` methods (`send_gcode`, `send_home`, `send_print_control`, `send_auto_leveling`); fan speed and print speed are display-only in `static/tabs/home.html:425-441`, and `static/tabs/gcode.html:59-99` can list/print onboard files but cannot delete them.
  - `web/service/homeassistant.py:257,535-550` only registers 1 controllable entity (`switch.light`); Home Assistant has no Pause, Resume, Stop/Cancel, Home, or Emergency Cooldown buttons.
- **Value / Impact (Pi 3B Suitability):** High operator utility (mid-print fan/speed tuning, freeing onboard flash without touching the printer screen, HA safety automations like smoke-detector -> Stop + Cooldown). Negligible Pi 3B cost (tiny MQTT JSON messages).
- **Concrete Implementation Sketch:**
  1. Add `send_fan_speed(percent)` (`M106 S<0..255>` or `ct=1005`), `send_print_speed(percent)` (`M220 S<50..250>` or `ct=1006`, bounded safely), and `delete_stored_file(path)` (`ct=1032` with `_validate_printer_storage_path()`) to `MqttQueue`, with corresponding `POST /api/printer/fan`, `POST /api/printer/speed`, and `DELETE /api/files/printer` routes.
  2. Add Home Assistant MQTT Discovery `button` entities (`pause_print`, `resume_print`, `stop_print`, `cooldown`) subscribed on `<prefix>/<sn>/command/<action>` in `HomeAssistantService._on_connect()` / `_on_message()`, gated behind an optional `ha_allow_control` toggle (default `false` for safety).
  3. Add inline Delete button (with confirm modal) on `static/tabs/gcode.html` and compact Fan/Speed controls on `static/tabs/home.html`.

---

### FEAT-10: GCode Filament Weight/Cost Analytics in History + Optional Spoolman Sync
- **Priority:** Medium | **Effort:** S (4–6 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `cli/util.py:347-371`: `extract_filament_info()` parses only `filament_type` and `filament_vendor`. It ignores standard OrcaSlicer/PrusaSlicer/SuperSlicer comments (`; filament used [g] = ...`, `; filament used [mm] = ...`, `; total filament cost = ...`, `; estimated printing time = ...`).
  - `web/service/history.py:28-44`: `print_history` table has no `filament_used_g`, `filament_used_mm`, `filament_cost`, `filament_type`, or `estimated_duration_sec` columns.
  - `web/service/filament.py`: Stores print-profile parameters (temps, retract, scarf) but no spool price/kg or Spoolman integration.
- **Value / Impact (Pi 3B Suitability):** Gives operators real filament usage, cost-per-print, and rolling totals in the History tab, plus optional automatic spool inventory deduction in self-hosted **Spoolman** (`PUT /api/v1/spool/{id}/use`). Pi 3B overhead is minimal (one-pass head/tail byte scan during upload, no full-file regex scan).
- **Concrete Implementation Sketch:**
  1. Extend `cli/util.py` with `extract_gcode_metadata(data: bytes)` scanning only the first 64 KB and last 64 KB (where OrcaSlicer/PrusaSlicer write summary comments—fast on Pi 3B even for 100 MB GCode files) for `filament_used_g`, `filament_used_mm`, `filament_cost`, `estimated_duration_sec`, `layer_count`, `filament_vendor`, and `filament_type`.
  2. Bump `PrintHistory` `_CURRENT_SCHEMA_VERSION` from `2` to `3` (`web/service/history.py:26`), adding nullable metadata columns via `ALTER TABLE`, and display them + aggregate totals (total print hours, grams, cost, success rate) in `static/tabs/history.html`.
  3. Add optional Spoolman integration (`SPOOLMAN_URL`, per-printer `active_spool_id` selector) that reports `use_weight` on print completion/failure (pro-rated by progress % on failure) via a background non-blocking `requests.put` (same pattern as `AppriseNotifier`).

---

### FEAT-11: Rich `/api/health/details` Readiness Endpoint & Prometheus `/metrics`
- **Priority:** Medium | **Effort:** S (3–4 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `web/__init__.py:2949-2952`: `GET /api/health` returns only `{"status": "ok"}`.
  - `web/__init__.py:5839,5909`: Service health inspection (`/api/debug/services`) is only registered when `ANKERCTL_DEV_MODE=true`—which is unsafe/undesirable to leave enabled in production because it also exposes event simulation and debug log downloads.
  - No Prometheus `/metrics` endpoint exists anywhere in the repository.
- **Value / Impact (Pi 3B Suitability):** Enables production monitoring (Uptime Kuma, Prometheus/Grafana, systemd watchdog checks) of MQTT link liveness, PPPP state, active print progress, nozzle/bed temps, uptime, and Pi SD-card free disk space without enabling `ANKERCTL_DEV_MODE`. Zero external dependencies needed (Prometheus text exposition format is ~40 lines of plain text).
- **Concrete Implementation Sketch:**
  1. Keep `GET /api/health` unauthenticated and minimal (`{"status": "ok"}`) for Docker/Caddy liveness checks.
  2. Add authenticated `GET /api/health/details` (in `_PROTECTED_GET_PATHS`) returning per-printer MQTT/PPPP/Video service states, `last_message_age_sec`, active print summary, `ffmpeg` availability, process RSS/uptime, and `disk_free_bytes` for config/archive/captures directories.
  3. Add authenticated `GET /metrics` (in `_PROTECTED_GET_PATHS`, `text/plain; version=0.0.4`) emitting `ankerctl_up`, `ankerctl_mqtt_connected{printer="..."}`, `ankerctl_printer_temp_celsius{printer="...",sensor="nozzle|bed"}`, `ankerctl_print_progress_ratio`, `ankerctl_disk_free_bytes{mount="config|captures"}`, and `ankerctl_service_restarts_total`.

---

### FEAT-12: Consistent Config & SQLite Backup / Export / Restore (API + CLI)
- **Priority:** Medium | **Effort:** S (3–5 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `docs/operations/authentication-and-sessions.md:16`: Persistent Pi state lives across `~/.config/ankerctl/default.json`, `flask_secret.key`, `history.db` (WAL mode), `filament.db`, and `gcode_archive/`.
  - `ankerctl.py:575-788` and `web/__init__.py`: No backup, export, or restore command/endpoint exists. Copying WAL-mode SQLite files naively while `ankerctl` runs risks corrupt snapshots.
- **Value / Impact (Pi 3B Suitability):** Essential for Raspberry Pi SD-card disaster recovery and painless migration to new hardware. Uses Python's stdlib `sqlite3.Connection.backup()` + `tarfile`/`zipfile` (no extra dependencies, minimal RAM).
- **Concrete Implementation Sketch:**
  1. Add CLI `ankerctl config backup <out.tar.gz> [--include-secrets] [--include-archives]` and `ankerctl config restore <in.tar.gz>`:
     - Uses `sqlite3` online `.backup()` into a temp dir for consistent `history.db` and `filament.db` copies.
     - Default `--exclude-secrets` (redacts `auth_token`, `user_id`, `mqtt_key`, `ha_mqtt_password`, `apprise.key`, omits `flask_secret.key`) for safe sharing; `--include-secrets` writes `0600` full DR archive.
  2. Add authenticated `GET /api/ankerctl/backup` (in `_PROTECTED_GET_PATHS`, excludes `flask_secret.key` and credentials unless explicitly confirmed, streams `.zip`) plus a "Download Backup" button in `Setup -> Account` / `System`.

---

### FEAT-13: Official Bare-Metal Linux Packaging (`systemd`, `logrotate`, `.env.example` Cleanup)
- **Priority:** Medium | **Effort:** S (3–4 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `packaging/` contains only `pyinstaller/`; repository has 0 `systemd` or `logrotate` templates despite bare-metal Raspberry Pi / Linux being a primary install mode (`docs/operations/authentication-and-sessions.md:13`).
  - `web/__init__.py:5836`: Runs Flask's built-in Werkzeug development server (`app.run(host=host, port=port)`), which logs development warnings and lacks configurable thread-pool bounds.
  - `.env.example` is written in German and documents `#ANKERCTL_PRINT_CONTROLS=1` (line `62`), which is **dead/unreferenced** everywhere in the codebase.
- **Value / Impact (Pi 3B Suitability):** Gives Pi 3B operators a hardened, reproducible service baseline (`MemoryMax=512M`, `CPUQuota=200%`, `Nice=5`, `ProtectSystem=strict`, `PrivateTmp=true`, `Restart=on-failure`) and prevents `ANKERCTL_LOG_DIR` logs from growing unbounded on SD cards.
- **Concrete Implementation Sketch:**
  1. Add `packaging/systemd/ankerctl.service`, `packaging/systemd/ankerctl.env.example`, `packaging/logrotate/ankerctl`, and `packaging/caddy/Caddyfile.example` (showing the Tailscale + `basic_auth` + slicer exemption + `X-Api-Key` log redaction pattern from `docs/operations/caddy-and-slicer-access.md`).
  2. Translate `.env.example` to English, remove the dead `ANKERCTL_PRINT_CONTROLS` entry, and document missing env vars (`FLASK_PERMANENT_SESSION_LIFETIME`, `PRINTER_INDEX`, `ANKERCTL_MQTT_CA_CERT`, `HA_BASE_URL`, `HA_TOKEN`).
  3. Add optional production WSGI flag (`ANKERCTL_WSGI=werkzeug|waitress` or `gunicorn --worker-class gthread --workers 1 --threads 8`, keeping single-process because `ServiceManager` is in-process!).

---

### FEAT-14: PWA Manifest, Mobile Touch Polish & Explicit Session-Expiry Re-Auth UX
- **Priority:** Low | **Effort:** S (3–4 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `static/base.html:5-14`: Contains `<meta name="viewport">`, but no `<link rel="manifest">`, no `<meta name="theme-color">`, and no `apple-touch-icon`.
  - `static/tabs/instructions.html:48-54`: Explicitly scopes support to desktop browsers.
  - When an API-key session cookie is missing/invalidated (e.g., after key rotation `2d176d6`), the read-only UI loads normally, then silently fails on the first POST with `401` (`docs/operations/authentication-and-sessions.md:32-33,59-60`).
- **Value / Impact (Pi 3B Suitability):** Lets operators add `https://<pi-host>.<tailnet>.ts.net` to phone home screens as a standalone dark-mode monitor and gives immediate visual feedback + an inline API-key unlock modal when a browser session is unauthenticated. Purely client-side (zero Pi 3B overhead).
- **Concrete Implementation Sketch:**
  1. Add `static/manifest.webmanifest` (dark theme `#212529`, standalone display, SVG/PNG icons) and link tags in `static/base.html`.
  2. Expose `authenticated: bool` and `auth_required: bool` in `app_root()` template context (`web/__init__.py:2917`) so the navbar shows a subtle lock/unlock badge when API-key auth is enabled and the browser has not yet authenticated—clicking it opens a simple modal that posts/redirects with the key (avoiding manual URL editing on mobile!).
  3. Add responsive touch-friendly sizing for temperature inputs and Pause/Resume/Stop buttons on narrow `<576px` screens in `static/ankersrv.css`.

---

### FEAT-15: Adopt Upstream AnkerMake PLA+ Filament Profiles (PR #115) & Selective PR #121 Badge/Discovery Polish
- **Priority:** Low | **Effort:** S (2–3 h) | **Status:** `CONFIRMED`
- **Evidence:**
  - `Django1982` [PR #115](https://github.com/Django1982/ankermake-m5-protocol/pull/115): Adds 5 tested AnkerMake PLA+ filament presets (Basic, Matte, Metallic, Silk, Glitter) from eufyMake Studio.
  - `Django1982` [PR #121](https://github.com/Django1982/ankermake-m5-protocol/pull/121): Separates MQTT/PPPP/VIDEO/CTRL status badge logic so each reflects true independent link state, adds LAN discovery fallback for uploads/camera, and adds a multi-camera popup grid (`cameras.html`).
- **Value / Impact (Pi 3B Suitability):** Useful out-of-the-box filament presets and clearer status diagnostics. For PR #121, cherry-pick the badge fixes and LAN-discovery fallback first; keep the multi-camera popup disabled or gated on single-printer / Pi 3B installs so it cannot trigger simultaneous multi-camera `ffmpeg` transcodes before `FEAT-06` lands.
- **Concrete Implementation Sketch:**
  1. Cherry-pick PR #115's 5 seed profiles into `web/service/filament.py` (with idempotent migration that adds missing built-ins without overwriting user-edited profiles).
  2. Cherry-pick PR #121's badge state fixes (`static/ankersrv.js`, `web/service/mqtt.py`, `web/service/pppp.py`) and LAN-discovery fallback cleanly as a separate commit (skipping `web/windows_firewall.py` unless Windows support is prioritized).

---

## 6. Limitations

1. **No live printer / network probing:** Per audit constraints, no AnkerMake M5/M5C hardware, AnkerMake/eufyMake cloud API, MQTT broker, or LAN/Tailscale hosts were contacted. Protocol proposals (`FEAT-09` fan/speed/delete MQTT payloads, `FEAT-04` upload-only printer behavior) rely on `specification/mqtt.stf`, `documentation/MQTT_COMMANDS.md`, and code analysis; exact firmware reply behavior for `ZZ_MQTT_CMD_DELETE_GCODE_FILE` (`0x408`) and `ZZ_MQTT_CMD_PRINT_SPEED` (`0x3ee`) should be verified against live M5/M5C firmware before enabling write controls by default.
2. **Untrusted upstream PR code:** GitHub PR diffs (`Django1982` #110, #114, #115, #121, #124, #126, #128; `Ankermgmt` #115) were inspected as untrusted external data via read-only metadata/file summaries; full line-by-line security review and `make check` test runs are required before cherry-picking any commit into `doublegate/ankermake-m5-protocol`.
3. **Slicer client internals:** OrcaSlicer, Cura, OctoApp, Mobileraker, and Moonraker API requirements were verified against public documentation and web search summaries rather than running live slicer clients against a test harness; exact field expectations (e.g., Cura's `enable_ufp` thumbnail negotiation or Mobileraker's minimum JSON-RPC subscriptions) should be validated with real slicer/app smoke tests during implementation.
4. **Pi 3B hardware benchmarks not measured directly:** Pi 3B CPU/SD-card estimates for `libx264` timelapse assembly (`FEAT-05`) and concurrent `ffmpeg` MJPEG transcoding (`FEAT-06`) are derived from `web/camera.py` and `web/service/timelapse.py` command arguments and ARMv7 Cortex-A53 characteristics rather than live profiling on the target Pi.
