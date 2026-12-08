# Viewpoint 1: Architecture and Completeness Audit (`ARCH-`)

**Target:** `doublegate/ankermake-m5-protocol` (`ankerctl`) @ commit `2d176d6f8fd99fe448cf745c53fee084c4bcfaf3`  
**Audit Date:** 2026-11-28  
**Scope:** Module inventory, dependency & layering integrity, dead code & stray artifacts, documentation vs implementation drift, `transwarp` specification/codegen drift, TODO inventory, and test coverage analysis.

---

## 1. Summary

`ankerctl` maintains a clean **one-way top-level package hierarchy** (`ankerctl.py` -> `cli/` & `web/` -> `libflagship/`) with **zero upward package imports** across all 42 production Python modules. However, rapid feature accretion on the inherited upstream baseline has produced concentrated structural debt in four areas:

1. **Broken and bypassed protocol code generation (`ARCH-01`, High):** `specification/pppp.stf:181-182` contains invalid inline `#` comments that crash `transwarp` (`ValueError`), `requirements-dev.txt` installs `transwarp 0.12.0` without its required `mako` and `lxml` dependencies, the `transwarp/` git submodule is uninitialized, CI never checks `make diff`, and commit `ca95fac` hand-edited `_Duid.from_string()` directly in the generated `libflagship/pppp.py` without updating `templates/python/pppp.py.tpl` — guaranteeing silent regression of that validation fix on the next `make update`.
2. **Service-layer bypass & socket leak in Flask handlers (`ARCH-02`, High):** Four synchronous helper paths invoked by Flask HTTP routes in `web/__init__.py` bypass `MqttQueue` and open fresh `cli.mqtt.mqtt_open()` connections directly in request threads; `_read_bed_leveling_grid()` (`web/__init__.py:4014`) never disconnects its MQTT client, leaking a TLS/TCP socket on every `GET /api/printer/bed-leveling` call.
3. **Monolith-driven circular imports (`ARCH-03`, High):** `web/__init__.py` (6,182 LOC, 92 routes) and `static/ankersrv.js` (7,226 LOC) hold nearly half of the application's production code. Every background worker service plus `web/notifications.py` forms a circular import cycle back into `web` (7 cycles total, papered over by 24 lazy inside-function imports).
4. **Release, deployment, doc, and test-coverage drift (`ARCH-04` through `ARCH-10`):**
   - Fork release/Docker/HA packaging still hardcodes `master` and `django1982` image names, breaking `docker compose up`, `docker-import.sh` (for eufyMake Studio `user_info`), and tag-driven HA add-on bumps (`ARCH-04`).
   - Overall Python line coverage is 74% (9,970/13,489 statements; 525 passed, 15 skipped), with severe gaps in core protocol/notification/video paths (`libflagship/mqttapi.py` 24%, `web/notifications.py` 47%, `apprise_client.py` 48%, `web/service/pppp.py` 57%, `web/service/video.py` 58%) and 15 permanently skipped placeholder tests in `tests/test_security_validation.py` (`ARCH-05`).
   - Three live MQTT `commandType` values (`1057`, `1085`, `1086`) are absent from `specification/mqtt.stf`, and generated `static/libflagship.js` is completely unused by the frontend (`ARCH-06`).
   - `.env.example` misses 23 implemented environment variables and documents 1 removed variable (`ANKERCTL_PRINT_CONTROLS`); `FLASK_PERMANENT_SESSION_LIFETIME` is missing from both `.env.example` and `docs/agents/configuration.md` (`ARCH-07`).
   - Tracked Windows COFF/PE build artifacts (`ankernet_probe.obj`, `examples/ankernet_probe.exe`, `.exp`, `.lib`), 8 scratch `.tmp/*.jpg` files, unused `static/i18n/en_EN.json`, and 9 stale/conflicting root & `documentation/` planning/review docs ship in source release archives (`ARCH-08`, `ARCH-09`).

### Finding Counts

| Severity | Count | Finding IDs |
|---|---:|---|
| Critical | 0 | — |
| High | 5 | `ARCH-01`, `ARCH-02`, `ARCH-03`, `ARCH-04`, `ARCH-05` |
| Medium | 4 | `ARCH-06`, `ARCH-07`, `ARCH-08`, `ARCH-09` |
| Low | 1 | `ARCH-10` |
| Info | 1 | `ARCH-11` |

---

## 2. Module Map & Architecture Inventory

Repository totals (tracked files via `git ls-files`): **230 files**, **66,154 text LOC** (excluding binary files; 93 Python files total, of which 42 are production modules).

### 2.1 Top-Level Directory Summary

| Directory / Group | Files | Text LOC | Bytes | Primary Responsibility |
|---|---:|---:|---:|---|
| `(root)` | 31 | 3,635 | 1,158,480 | CLI entry point (`ankerctl.py`), Docker/Compose, Makefile, manifests, docs, stray `ankernet_probe.obj` (988 KB) |
| `cli/` | 9 | 1,873 | 61,825 | CLI config persistence, data models, MQTT/PPPP CLI wrappers, logging setup, Click helpers |
| `libflagship/` | 13 | 3,496 | 105,744 | Binary protocol implementations (MQTT, PPPP, HTTP, crypto, login cache, cyclic counters) |
| `libflagship/notifications/` | 3 | 372 | 12,213 | Apprise HTTP client and notification event constants |
| `web/` | 7 | 7,474 | 275,112 | Flask app & 92 HTTP/WS routes (`web/__init__.py`), camera capture, web config, Apprise notifier, platform/timelapse helpers |
| `web/lib/` | 1 | 644 | 20,681 | Threaded `Service` base class and ref-counted `ServiceManager` |
| `web/service/` | 8 | 7,364 | 305,328 | Long-lived printer workers (`mqtt`, `pppp`, `video`, `filetransfer`, `timelapse`, `homeassistant`) + SQLite stores (`history`, `filament`) |
| `static/` (root + `i18n/`) | 8 | 7,976 | 330,801 | Frontend SPA (`ankersrv.js`, `ankersrv.css`), base Jinja layouts, unused `libflagship.js` & `i18n/en_EN.json` |
| `static/tabs/` | 9 | 2,923 | 198,023 | Jinja templates for 9 UI tabs (`home`, `gcode`, `history`, `filaments`, `timelapse`, `snapshots`, `setup`, `instructions`, `debug`) |
| `static/img/` | 10 | 272 | 227,597 | SVG icons and PrusaSlicer setup screenshots |
| `static/vendor/` | 10 | 43 | 1,860,207 | Vendored Bootstrap 5.3.0-alpha3, Bootstrap Icons 1.10.5, Cash.js, Chart.js v4, jMuxer |
| `specification/` | 2 | 778 | 21,746 | Transwarp `.stf` protocol specs (`mqtt.stf`, `pppp.stf`) |
| `templates/` | 6 | 520 | 13,612 | Transwarp Mako codegen templates for Python & JS |
| `tests/` | 31 | 14,489 | 521,499 | Pytest suite (`conftest.py` + 30 `test_*.py` modules, 540 collected tests) |
| `examples/` | 26 | 10,011 | 685,077 | Standalone protocol scripts, Frida hook, C++ probe + committed Windows `.exe`/`.exp`/`.lib` binaries |
| `documentation/` | 17 | 2,062 | 211,335 | Install guides, MQTT command reference, offline feasibility, plus historical Apprise/Security/Progress notes |
| `docs/` | 6 | 945 | 54,938 | Modular agent reference docs (`docs/agents/*.md`) and archived endpoint table (`docs/history/AGENTS-archive.md`) |
| `ankerctl-plugin/` | 8 | 424 | 10,490 | German Claude Code plugin duplicating/drifting from `AGENTS.md` |
| `.github/` | 6 | 466 | 13,419 | CI (`ci.yml`), multi-arch release (`build-and-publish.yml`), Dependabot, issue templates, funding |
| `hassio-addon/` | 4 | 246 | 9,341 | Home Assistant Supervisor add-on (`config.yaml`, `Dockerfile`, `run.sh`, `README.md`) |
| `offline/` | 5 | 54 | 1,800 | Local Mosquitto config & TLS cert generator (`setup-certs.sh`) for offline MQTT |
| `packaging/` | 1 | 60 | 1,153 | PyInstaller spec (`packaging/pyinstaller/ankerctl.spec`) |
| `ssl/` | 1 | 23 | 1,363 | Bundled AnkerMake MQTT server public cert (`ssl/ankermake-mqtt.crt`) |
| `.tmp/` | 8 | 4 | 16 | 8 committed scratch `.jpg` files (0–4 bytes each) |
| **Total** | **230** | **66,154** | **5,990,224** | |

### 2.2 Production Python & Frontend Module Inventory

| Module | LOC | Role / Responsibility |
|---|---:|---|
| `ankerctl.py` | 819 | Click CLI entry point: 5 command groups (`mqtt`, `pppp`, `http`, `config`, `webserver`), 18 subcommands, global `Environment` |
| `cli/checkver.py` | 6 | Startup Python >= 3.10 guard |
| `cli/config.py` | 323 | Atomic JSON config manager (`default.json`, `0o600` file / `0o700` dir), schema migration, `login.json` / Windows LevelDB slicer import |
| `cli/countrycodes.py` | 263 | ISO-3166 country code normalization and EU/US region mapping |
| `cli/logfmt.py` | 105 | Rich console + split component file logging (`mqtt`, `web`, `history`, `timelapse`, `homeassistant`) |
| `cli/model.py` | 276 | Dataclasses (`Account`, `Printer`, `Config`), hotend temperature bounds (`260`/`300`/`100` C), default dicts for Apprise/HA/Filament |
| `cli/mqtt.py` | 162 | CLI MQTT connection factory (`mqtt_open`), `mqtt_gcode_dump`, storage file-list probe/parser, unused `mqtt_query` |
| `cli/pppp.py` | 367 | CLI PPPP LAN/WAN open helpers, file upload loop with rate limiting, video capture |
| `cli/util.py` | 371 | Click custom types (`EnumType`, `FileSizeType`), JSON pretty-printing, GCode time patching & layer-count extraction |
| `libflagship/__init__.py` | 25 | Package root & `ROOT_DIR` resolution (normal + PyInstaller `_MEIPASS`) |
| `libflagship/amtypes.py` | 221 | **[GENERATED]** Binary wire primitive codecs (`u8`, `u16le`, `cstr`, `bytes`, etc.) |
| `libflagship/cyclic.py` | 134 | `CyclicU16` wraparound sequence comparator + embedded `TestCyclic` unittest (lines 86–134) |
| `libflagship/httpapi.py` | 248 | AnkerMake cloud REST clients (`AnkerHTTPPassportApiV1`, `AnkerHTTPAppApiV1`, `AnkerHTTPHubApiV1/V2`) |
| `libflagship/logincache.py` | 227 | AES-ECB decoder for `login.json` / `user_info` and eufyMake Studio Chromium LevelDB (`.ldb`) parser |
| `libflagship/megajank.py` | 294 | ECDH/AES-256-CBC crypto, MQTT payload encryption/checksum verification |
| `libflagship/mqtt.py` | 199 | **[GENERATED + drifted comment]** `MqttMsg` framing (M5 64B & M5C 24B headers) and `MqttMsgType` enum (43 entries) |
| `libflagship/mqttapi.py` | 223 | `AnkerMQTTBaseClient` over `paho.mqtt.client` (TLS, AES envelope encode/decode, request/response wait) |
| `libflagship/pktdump.py` | 27 | PPPP binary packet dump writer (`--pppp-dump`) |
| `libflagship/pppp.py` | 1,193 | **[GENERATED + hand-edited]** PPPP packet structs, `Type`, `P2PCmdType` (101 entries), `P2PSubCmdType` (7 entries), `Duid` |
| `libflagship/ppppapi.py` | 608 | UDP socket config (fixed local port 32108 for LAN), `Wire` (`multiprocessing.Pipe`), reliable `Channel`, `AnkerPPPPApi`/`AnkerPPPPAsyncApi`, `FileUploadInfo` |
| `libflagship/seccode.py` | 73 | API v1 check-code and API v2 security-code calculators (`secrets.randbelow`) |
| `libflagship/util.py` | 24 | Bit/hex helper utilities |
| `libflagship/notifications/apprise_client.py` | 335 | HTTP client for external Apprise API server with multipart image attachments |
| `libflagship/notifications/events.py` | 33 | Notification event names, titles, env override map, unused `is_known_event` |
| `web/__init__.py` | 6,182 | Flask monolith: app setup, auth/CSRF/session middleware, 87 HTTP + 5 WS routes, per-printer helpers, filament swap state machine, direct MQTT report/bed-level helpers |
| `web/camera.py` | 508 | Printer & external (RTSP/HTTP/MJPEG) camera settings resolution, SSRF URL scheme allowlist, ffmpeg snapshot & MJPEG stream helpers |
| `web/config.py` | 157 | Web UI login-file upload, cloud login, and slicer auto-import config mutation |
| `web/notifications.py` | 413 | `AppriseNotifier` orchestrator (event filtering, live camera snapshot + light toggle + GCode preview fallback) |
| `web/platform.py` | 72 | OS/Windows launcher detection and default-app helpers |
| `web/timelapse_settings.py` | 116 | Per-printer timelapse configuration resolution and defaults |
| `web/util.py` | 26 | Web-layer helpers (`flash_redirect`, etc.) |
| `web/lib/service.py` | 644 | `Service` (`threading.Thread` lifecycle, `RunState`, `ServiceRestartSignal`) and ref-counted `ServiceManager` with bounded stream queues |
| `web/service/mqtt.py` | 2,111 | Per-printer `MqttQueue`: print state machine, Z-offset, layer override, HA forwarding, Apprise dispatch, history/timelapse hooks, debug simulation |
| `web/service/timelapse.py` | 1,581 | `TimelapseService`: periodic frame capture, pause/resume/orphan recovery, ffmpeg MP4 assembly, snapshot gallery & pruning |
| `web/service/history.py` | 860 | `PrintHistory`: SQLite WAL print log, GCode archiving, thumbnail extraction, lock-protected `_connect()`, retention pruning |
| `web/service/video.py` | 812 | Per-printer `VideoQueue`: H.264 stream pump over PPPP ch 1, viewer ref-counting, stall detection & recovery, light control |
| `web/service/homeassistant.py` | 717 | `HomeAssistantService`: external MQTT Discovery publisher, LWT, bidirectional light switch, HA REST MJPEG camera registration |
| `web/service/pppp.py` | 548 | Per-printer `PPPPService`: LAN/WAN session lifecycle, XZYH/AABB draining, exclusive `reserve_session()` lock for file uploads |
| `web/service/filament.py` | 539 | `FilamentStore`: SQLite WAL filament profile CRUD, schema migration, default seeding (PLA/PETG/ABS/TPU) |
| `web/service/filetransfer.py` | 196 | Singleton `FileTransferService`: exclusive PPPP upload pipeline + `/ws/upload` progress stream |
| `static/ankersrv.js` | 7,226 | Monolithic frontend controller (AutoWebSocket, jMuxer H.264 player, Chart.js temps, tabs, filament swap wizard, debug tab) |
| `static/ankersrv.css` | 271 | Custom UI styles |
| `static/libflagship.js` | 52 | **[GENERATED, UNUSED]** JS `MqttMsgType` enum; never loaded by any template or JS module |
| `static/i18n/en_EN.json` | 184 | **[UNUSED]** English i18n string catalog; zero references in templates, JS, or Python |

---

## 3. Dependency Graph & Layering Findings

Programmatic AST analysis (`$SCRATCH/vp1/analyze_arch.py`) parsed all 42 production Python modules:

- **Top-level package layering: PASS (0 violations).**
  - `libflagship/*` imports **zero** modules from `cli`, `web`, or `ankerctl`.
  - `cli/*` imports **zero** modules from `web` or `ankerctl`.
  - `web/*` imports **zero** modules from `ankerctl`.
- **Intra-`web` circular imports: FAIL (7 cycles, 24 lazy imports).**
  - `web` imports `web.service.*` and `web.notifications`, while 6 worker/helper modules import `web` (`from .. import app` or lazy `import web`) to access the global Flask `app` singleton, `app.svc`, `app.config`, and helper functions (`_ffmpeg_path`, `_pppp_service_name`, `_ha_web_urls`, etc.):
    1. `web -> web.notifications -> web`
    2. `web -> web.service.filetransfer -> web`
    3. `web -> web.service.filetransfer -> web.service.pppp -> web`
    4. `web -> web.service.mqtt -> web`
    5. `web -> web.service.mqtt -> web.service.homeassistant -> web`
    6. `web -> web.service.mqtt -> web.service.timelapse -> web`
    7. `web -> web.service.video -> web`
  - Lazy inside-function internal imports (24 total): `web/service/timelapse.py` (10), `web/__init__.py` (6 — including 4 `import cli.mqtt` inside request helpers despite top-level `import cli.mqtt` at line 278!), `web/service/homeassistant.py` (2), `web/service/pppp.py` (2), `web/service/video.py` (1), `ankerctl.py` (1 — intentional CLI startup speedup).
- **Service-boundary I/O rule ("Printer I/O belongs in a service, never in a request handler"): FAIL.**
  - Four request-handler helpers in `web/__init__.py` (`_read_bed_leveling_grid`, `_probe_printer_storage_files`, `_read_printer_report`, `_read_printer_settings_summary`) directly open synchronous `cli.mqtt.mqtt_open()` connections in Flask request threads (see `ARCH-02`).

---

## 4. Test Coverage & Gaps

Executed in read-only mode against `$WT`:
```sh
cd "$WT" && PYTHONDONTWRITEBYTECODE=1 COVERAGE_FILE="$SCRATCH/vp1/.coverage" \
  PYTHONPATH="$SCRATCH/pytools" "$PY" -m pytest -q \
  -o cache_dir="$SCRATCH/vp1/pytest_cache" \
  --cov=ankerctl --cov=cli --cov=libflagship --cov=web --cov-report=term-missing
```
**Result:** `525 passed, 15 skipped, 9 warnings in 26.27s` — **74% total statement coverage** (13,489 statements, 3,519 missed). Full raw output saved to `$SCRATCH/vp1/coverage.txt`.

### 4.1 Per-Module Coverage Table (sorted lowest to highest)

| Module | Stmts | Miss | Cover | Highest-Risk Uncovered Paths |
|---|---:|---:|---:|---|
| `libflagship/mqttapi.py` | 147 | 112 | **24%** | Entire `AnkerMQTTBaseClient` lifecycle: `login()` TLS setup (L76–91), `connect()` loop/timeout (L94–105), `_on_message()` decryption/JSON/tail handling (L52–68), `send_raw`/`command`/`query`/`await_response(s)` (L112–223) |
| `libflagship/cyclic.py` | 75 | 41 | **45%** | Lines 89–134 are an embedded `unittest.TestCase` (`TestCyclic`) never run by pytest; `wrap`, `__ne__`, `__gt__`, `__le__` uncovered |
| `web/notifications.py` | 329 | 174 | **47%** | `_capture_live_snapshot()` light toggle/wait/ffmpeg path (L106–204), progress/event dispatch & GCode preview fallback (L213–324), config resolution edge cases (L387–405) |
| `libflagship/notifications/apprise_client.py` | 262 | 135 | **48%** | Multipart attachment upload & HTTP retry/error handling (`_post_with_attachments`, `_parse_response`, L216–335) |
| `web/service/pppp.py` | 313 | 136 | **57%** | `worker_start()` LAN/WAN fallback & stale IP handling (L268–377), `_resync_xzyh` / `_recv_aabb` / `worker_run()` DRW & error loops (L419–540) |
| `libflagship/pktdump.py` | 19 | 8 | **58%** | PacketWriter binary dump serialization (`--pppp-dump`) |
| `web/service/video.py` | 541 | 226 | **58%** | `_live_auth_data` (L184–203), `_ensure_pppp_ready` (L316–360), `_recycle_pppp_in_place` (L475–525), `worker_run` frame pump & disconnect paths (L559–630, L738–771) |
| `cli/pppp.py` | 240 | 97 | **60%** | `pppp_send_file()` transfer/rate-limit/error paths (L185–235), `pppp_capture_video` & WAN/LAN connect error handling (L297–367) |
| `cli/config.py` | 199 | 72 | **64%** | `login.json` / Windows LevelDB slicer auto-detection & token prefix recovery (L158–217), config upgrade/migration error paths (L241–277, L310–323) |
| `libflagship/ppppapi.py` | 392 | 141 | **64%** | `AnkerPPPPBaseApi.run()` / `process()` state machine (L395–509), `AnkerPPPPApi` sync `recv_xzyh`/`recv_aabb`/`aabb_request` (L547–608), socket config error branches (L36–67) |
| `cli/mqtt.py` | 87 | 30 | **66%** | `mqtt_open` (L32–45), `mqtt_gcode_dump` (L55–62), `mqtt_command` (L66–72), unused `mqtt_query` (L156–162) |
| `ankerctl.py` | 467 | 147 | **69%** | `mqtt gcode-dump` / `mqtt gcode` / `pppp print-file` / `config show` / `config login` interactive branches (L324–450, L719–752) |
| `web/__init__.py` | 3,740 | 978 | **74%** | Nearly 1,000 uncovered statements across filament swap error paths, bed-level/report MQTT helpers, upload edge cases, camera stream fallback, debug endpoints, redirect handling |
| `web/platform.py` | 46 | 12 | **74%** | Windows/macOS platform-specific launcher paths |
| `web/service/timelapse.py` | 1,043 | 264 | **75%** | Video/light orchestration helpers (`_enable_video_for_timelapse`, `_await_video_frame`, L290–472), ffmpeg assembly error/partial-save cleanup (L492–555), orphan recovery & pruning edge cases |
| `cli/countrycodes.py` | 9 | 2 | **78%** | Invalid country fallback (L261–262) |
| `web/camera.py` | 305 | 66 | **78%** | External MJPEG/RTSP error recovery and ffmpeg timeout/stderr redaction edge cases (L337–447, L503–508) |
| `web/service/homeassistant.py` | 327 | 71 | **78%** | HA REST MJPEG camera registration error paths & MQTT reconnect edge cases (L615–717); triggers 9 paho v1 `DeprecationWarning`s (L183) |
| `web/timelapse_settings.py` | 78 | 17 | **78%** | Invalid env/config fallback coercions |
| `web/service/mqtt.py` | 1,384 | 293 | **79%** | `worker_start()` MQTT connect/backoff (L223–244), Z-offset refresh/wait timeouts (L775–896), debug `simulate_event` branches (L1808–1945) |
| `web/lib/service.py` | 476 | 94 | **80%** | Service crash/restart/timeout edge cases & shutdown races (L314–379, L453–521) |
| `libflagship/megajank.py` | 124 | 24 | **81%** | ECDH key-exchange & legacy crypto helper branches (L70–118) |
| `web/service/filetransfer.py` | 120 | 23 | **81%** | Transfer abort/EOF error handling & PPPP session release failures (L82–107, L157–177) |
| `web/service/filament.py` | 198 | 36 | **82%** | DB corruption recreation & migration error handlers (L322–354, L482–518) |
| `libflagship/pppp.py` | 879 | 146 | **83%** | Rarely used PPPP packet `pack()`/`parse()` subclasses |
| `web/service/history.py` | 483 | 71 | **85%** | DB corruption recreation (L87–98), schema migration steps (L176–189), thumbnail/archive error paths |
| `libflagship/httpapi.py` | 139 | 20 | **86%** | `AnkerHTTPAppApiV1` secondary endpoints & HTTP error branches (L157–177) |
| `cli/util.py` | 254 | 30 | **88%** | GCode parsing edge cases & interactive prompts |
| `libflagship/logincache.py` | 163 | 16 | **90%** | Malformed LevelDB/AES error paths |
| `libflagship/notifications/events.py` | 10 | 1 | **90%** | Unused `is_known_event()` (L33) |
| `cli/model.py` | 143 | 12 | **92%** | Config serialization edge cases |
| `libflagship/amtypes.py` | 154 | 12 | **92%** | Rarely used wire type helpers |
| `web/config.py` | 59 | 4 | **93%** | Slicer import failure fallback (L153–155) |
| `libflagship/util.py` | 14 | 1 | **93%** | L15 |
| `libflagship/mqtt.py` | 161 | 7 | **96%** | Rare malformed packet branches |
| `cli/__init__.py`, `cli/checkver.py`, `cli/logfmt.py`, `libflagship/__init__.py`, `libflagship/notifications/__init__.py`, `libflagship/seccode.py`, `web/util.py` | 79 | 0 | **100%** | — |
| **TOTAL** | **13,489** | **3,519** | **74%** | **525 passed, 15 skipped, 9 warnings** |

---

## 5. Specification vs Generated Code (`transwarp`) Drift

### 5.1 Submodule & Tooling State

- `git submodule status` in `$WT`:
  ```text
  -2393480cd91e4c324c924267bb86fe95b4686beb transwarp
  ```
  The `transwarp/` submodule is uninitialized.
- Running the installed `transwarp` CLI (`transwarp 0.12.0` from `requirements-dev.txt`) fails immediately before parsing any spec:
  - First failure: `ModuleNotFoundError: No module named 'mako'` (`transwarp/template/__init__.py:5`).
  - Second failure (after supplying `mako` in `$SCRATCH/vp1/mako_pkg`): `ModuleNotFoundError: No module named 'lxml'` (`transwarp/export/xml.py:3`, imported unconditionally by `transwarp/cmdline/__init__.py:13` even when `--export xml` is not requested).
- Note on `-d` safety: inspection of `transwarp/cmdline/differ.py:21` confirmed `Differ.diff(..., touch_if_identical=True)` calls `path_touch(file_a)` on unchanged outputs — `-d` is **not** strictly read-only on file mtimes! All diff runs were therefore executed on an isolated copy in `$SCRATCH/vp1/tw_check/`.

### 5.2 Verbatim Spec Compilation Failure

Running `transwarp -D specification -I templates/python/ -L templates/lib -O libflagship -f -d` (with `mako` and stubbed `lxml` in scratch) crashes with exit code 1:

```text
  File ".../transwarp/parser/__init__.py", line 68, in parse_block
    consts.append(Const(const.group(2), Const.parse(const.group(3)), comment=comment))
  File ".../transwarp/parser/const.py", line 8, in parse
    return int(text, 0)
ValueError: invalid literal for int() with base 0: '0x6a4  # alias for APP_CMD_MAKER_SET_PAYLOAD — used for JSON command payloads'
```

**Cause:** Commit `ca95fac` added inline `#` comments to `specification/pppp.stf:181-182`:
```text
    P2P_JSON_CMD              = 0x6a4  # alias for APP_CMD_MAKER_SET_PAYLOAD — used for JSON command payloads
    P2P_SEND_FILE             = 0x3a98 # alias for PC_CMD_FILE_RECV — used for file transfer initiation
```
Transwarp `.stf` syntax only allows comments on separate lines above declarations; inline comments are parsed as part of the integer literal.

### 5.3 Full Diff After Removing Invalid Inline Comments (Scratch Copy)

After stripping ONLY the two invalid inline comments in a scratch copy (`$SCRATCH/vp1/tw_check_fixed/`), `transwarp -f -d` produced the following exact diffs across all 4 generated files:

- `libflagship/amtypes.py`: **unchanged**
- `static/libflagship.js`: **unchanged** (but completely unused by the frontend; see `ARCH-06`)
- `libflagship/mqtt.py`: **modified** (comment drift from commit `a1ddde0`):
  ```diff
  --- libflagship/mqtt.py (existing)
  +++ libflagship/mqtt.py (compiled)
  @@ -82,7 +82,7 @@
       size       : u16le # length of packet, including header and checksum (minimum 65).
       m3         : u8 # Magic constant: 5
       m4         : u8 # Magic constant: 1
  -    m5         : u8 # Magic constant: 2
  +    m5         : u8 # Magic constant: 2 (AnkerMake M5) or 1 (AnkerMake M5C)
       m6         : u8 # Magic constant: 5
       m7         : u8 # Magic constant: 'F'
       packet_type: MqttPktType # Packet type
  ```
- `libflagship/pppp.py`: **modified** (functional validation logic hand-edited in `ca95fac`, missing from `templates/python/pppp.py.tpl`):
  ```diff
  --- libflagship/pppp.py (existing)
  +++ libflagship/pppp.py (compiled)
  @@ -330,13 +330,9 @@
   class _Duid:

       @classmethod
  -    def from_string(cls, duid_str):
  -        try:
  -            prefix, serial, check = duid_str.split("-")
  -            serial = int(serial)
  -        except ValueError as exc:
  -            raise ValueError("Invalid DUID format, expected PREFIX-SERIAL-CHECK") from exc
  -        return cls(prefix, serial, check)
  +    def from_string(cls, str):
  +        prefix, serial, check = str.split("-")
  +        return cls(prefix, int(serial), check)

       def __str__(self):
           return f"{self.prefix}-{self.serial:06}-{self.check}"
  @@ -1191,3 +1187,4 @@
       Type.CLOSE                : PktClose,
       Type.REPORT_SESSION_READY : PktSessionReady,
   }
  +
  ```

### 5.4 Spec Constants vs Production Code Usage

| Enum (`.stf`) | Defined | Used in Prod | Unused | Notes |
|---|---:|---:|---:|---|
| `MqttMsgType` (`mqtt.stf`) | 43 | 18 | 25 | 3 active firmware `commandType` values (`1057`, `1085`, `1086`) are **not** defined in `mqtt.stf` |
| `P2PCmdType` (`pppp.stf`) | 101 | 3 | 98 | Only `P2P_JSON_CMD`, `P2P_SEND_FILE`, `APP_CMD_MAKER_NOTIFY_PAYLOAD` referenced in prod |
| `P2PSubCmdType` (`pppp.stf`) | 7 | 4 | 3 | `LIGHT_STATE_GET`, `LIVE_MODE_GET`, `VIDEO_RECORD_SWITCH` unused in prod |

Unspecified magic `commandType` literals in production code (missing from `specification/mqtt.stf`):
- `1057` (`0x0421`): `web/service/mqtt.py:78` — `"Observed firmware stop-complete reply on stored-file jobs"`
- `1085` (`0x043d`): `web/service/mqtt.py:1239`, `static/ankersrv.js:529`, `static/ankersrv.js:1678` — filament runout notification (`errorCode == "0xFF01030001"`)
- `1086` (`0x043e`): `web/service/mqtt.py:1243`, `static/ankersrv.js:1680` — filament runout cleared notification

---

## 6. TODO / FIXME / HACK / XXX Inventory

Command:
```sh
git -C "$WT" grep -ni -I -E '(TODO|FIXME|HACK|XXX)' -- \
  ':!static/vendor/*' ':!LICENSE' ':!*.obj' ':!*.exe' ':!*.lib' ':!*.exp' ':!*.gcode'
```
- **0 matches** for `TODO`, `FIXME`, or `HACK` across all tracked source and documentation files.
- **2 matches** for `XXX` (both placeholder enum names in documentation, not actionable debt):
  - `ankerctl-plugin/skills/protocol-dev/SKILL.md:48`: `"commandType": MqttMsgType.ZZ_MQTT_CMD_XXX.value,`
  - `ankerctl-plugin/skills/protocol-dev/SKILL.md:53`: `response = client.await_response(MqttMsgType.ZZ_MQTT_CMD_XXX)`
  *(15 other case-insensitive matches were false positives on `pycryptodomex` / `Cryptodome`.)*
- **Note:** Deferred work is instead tracked via 15 `_pending_security_coverage(...)` calls in `tests/test_security_validation.py` (see `ARCH-05`) and stale markdown checklists (`PROGRESS.md`, `CODE_REVIEW_REPORT.md`, `documentation/APPRISE_*.md`, see `ARCH-09`).

---

## 7. Detailed Findings

### ARCH-01: Broken `transwarp` Codegen Pipeline and Hand-Edited Generated Code Drift

- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Locations:**
  - `specification/pppp.stf:181-182`
  - `libflagship/pppp.py:333-339` vs `templates/python/pppp.py.tpl`
  - `libflagship/mqtt.py:85` vs `specification/mqtt.stf:31`
  - `requirements-dev.txt:4`
  - `.github/workflows/ci.yml:51-58`
- **Evidence:**
  - `git submodule status` reports `-2393480cd91e4c324c924267bb86fe95b4686beb transwarp` (uninitialized).
  - Running `transwarp` from the dev virtualenv immediately raises `ModuleNotFoundError: No module named 'mako'`, and after supplying `mako` raises `ModuleNotFoundError: No module named 'lxml'` (neither is listed in `requirements-dev.txt` or `transwarp 0.12.0` dist-info `METADATA`).
  - With dependencies supplied, `transwarp -D specification -I templates/python/ -L templates/lib -O libflagship -f -d` aborts with `ValueError: invalid literal for int() with base 0: '0x6a4  # alias for APP_CMD_MAKER_SET_PAYLOAD — used for JSON command payloads'`.
  - Commit `ca95fac` modified `_Duid.from_string()` directly inside `libflagship/pppp.py:333-339` to validate `duid_str` and raise a descriptive `ValueError`, without making the matching edit to `templates/python/pppp.py.tpl`. Regenerating after fixing `pppp.stf` silently reverts `_Duid.from_string()` to the unvalidated template version (Section 5.3 diff).
  - CI (`.github/workflows/ci.yml:54-57`) installs only `requirements.txt` + `pytest==8.4.2` and never runs `make diff`.
- **Impact:** Protocol changes cannot be regenerated via `make update` without manual debugging. Once `pppp.stf` is fixed, running `make update` will silently erase the `_Duid.from_string()` input-validation hardening introduced in `ca95fac`.
- **Recommendation:**
  1. Move the two inline comments in `specification/pppp.stf:181-182` onto `#` comment lines above `P2P_JSON_CMD` and `P2P_SEND_FILE`.
  2. Port the `_Duid.from_string()` validation from `libflagship/pppp.py:333-339` into `templates/python/pppp.py.tpl`, then run `make update` so all four generated files match their specs and templates byte-for-byte.
  3. Add explicit `mako` and `lxml` pins to `requirements-dev.txt` and add a CI drift check step that runs `transwarp ... -f -d` (or renders into a temp directory and `diff -u`s against committed files so mtimes are untouched) and fails on non-empty diff.

---

### ARCH-02: Flask Request Handlers Bypass Services for Direct Synchronous MQTT I/O (with Socket Leak)

- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Locations:**
  - `web/__init__.py:3988-4073` (`_read_bed_leveling_grid`, MQTT open at L4014, **no disconnect**)
  - `web/__init__.py:4129-4166` (`_probe_printer_storage_files`, MQTT open at L4148)
  - `web/__init__.py:4267-4301` (`_read_printer_report`, MQTT open at L4285)
  - `web/__init__.py:4330-4367` (`_read_printer_settings_summary`, MQTT open at L4349)
- **Evidence:**
  - `AGENTS.md` states: *"Printer I/O belongs in a service, never in a request handler."*
  - Despite `MqttQueue` maintaining a persistent per-printer MQTT session, all four functions open brand-new synchronous `cli.mqtt.mqtt_open(config, printer_index, insecure)` connections directly inside Flask request threads and block on multi-second GCode/storage drain loops (`collect_window=4.0`, up to 8x `M114` drain probes with `time.sleep(0.3)` per probe = ~10–15 s per HTTP request).
  - Unlike lines 4161, 4294, and 4366, `_read_bed_leveling_grid()` (`web/__init__.py:4013-4073`) has **no `finally` block and never calls `_disconnect_mqtt_client(client)`** — leaving the `paho.mqtt.client` TLS socket open until garbage collection or broker timeout on every `GET /api/printer/bed-leveling` request.
  - None of the four calls pass `app.config.get("mqtt_ca_cert")` (unlike `web/service/mqtt.py:227`), relying implicitly on `ANKERCTL_MQTT_CA_CERT` in `os.environ`; programmatic callers of `web.webserver(..., mqtt_ca_cert=...)` will fail TLS verification on these four endpoints.
- **Impact:** Opening parallel MQTT connections with the same Anker account credentials inside Flask threads ties up WSGI worker threads for 5–15+ seconds, risks broker session contention with `MqttQueue`, and leaks an open MQTT TLS socket on every bed-leveling read.
- **Recommendation:**
  1. Immediately add `try ... finally: _disconnect_mqtt_client(client)` in `_read_bed_leveling_grid()` and pass `app.config.get("mqtt_ca_cert")` to all four `cli.mqtt.mqtt_open()` calls.
  2. Longer term, route GCode dump / storage file-list / report queries through `MqttQueue` (e.g., serialized request/response helper on `MqttQueue` using its existing connection and command-reply queue) so all printer MQTT I/O stays inside the service layer.

---

### ARCH-03: Monolithic `web/__init__.py` & `static/ankersrv.js` Drive 7 Circular Import Cycles and 24 Lazy Imports

- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Locations:**
  - `web/__init__.py` (6,182 LOC; 87 HTTP routes, 5 WS routes)
  - `static/ankersrv.js` (7,226 LOC)
  - Cyclic imports in `web/notifications.py`, `web/service/filetransfer.py`, `web/service/pppp.py`, `web/service/mqtt.py`, `web/service/homeassistant.py`, `web/service/timelapse.py`, `web/service/video.py`
- **Evidence:**
  - AST dependency analysis (`$SCRATCH/vp1/analyze_arch.py`) detected **7 distinct circular dependency cycles**, all passing through `web` (`web/__init__.py`):
    - `web -> web.notifications -> web`
    - `web -> web.service.filetransfer -> web`
    - `web -> web.service.filetransfer -> web.service.pppp -> web`
    - `web -> web.service.mqtt -> web`
    - `web -> web.service.mqtt -> web.service.homeassistant -> web`
    - `web -> web.service.mqtt -> web.service.timelapse -> web`
    - `web -> web.service.video -> web`
  - To avoid `ImportError` at startup, services use 24 inside-function lazy imports (10 in `web/service/timelapse.py` alone, e.g. L34, 290–292, 329, 338, 356, 376, 416, 807–808).
  - `web/__init__.py` itself has 4 redundant lazy `import cli.mqtt as cli_mqtt` statements (L4000, L4236, L4268, L4340) even though `import cli.mqtt` is already at top level (L278).
  - `tests/test_security_validation.py:162-165` explicitly warns that `importlib.reload(web)` replaces the module-global `app` singleton and breaks route bindings in other tests unless manually saved/restored.
- **Impact:** Tight coupling to the `web.app` global singleton makes services difficult to test in isolation, forces brittle module-global monkeypatching across 30 test files, and raises change risk in the 6,182-LOC Flask file and 7,226-LOC JS file.
- **Recommendation:**
  1. Extract shared app state and helpers (`app`, `ServiceManager` registry, service-name resolvers, `_ffmpeg_path`) into a leaf module (e.g., `web/runtime.py`) that `web/service/*` and `web/notifications.py` import without touching `web/__init__.py`, immediately breaking all 7 import cycles.
  2. Split `web/__init__.py` routes into Flask Blueprints by domain (`auth/config`, `printer/control`, `files/upload`, `camera/timelapse`, `history`, `filaments`, `settings/ha/apprise`, `debug`).
  3. Remove the 4 redundant lazy `import cli.mqtt` statements inside `web/__init__.py`.

---

### ARCH-04: Broken Fork Release Automation, Docker Compose Tag Mismatch, and `docker-import.sh` Bug

- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Locations:**
  - `.github/workflows/build-and-publish.yml:127-145`
  - `hassio-addon/config.yaml:18`, `hassio-addon/Dockerfile:1`
  - `docker-compose.yaml:3`, `docker-compose_offline.yaml:42` vs `README.md:91-94`, `documentation/install-from-docker.md:40-41`
  - `docker-import.sh:31-35`
- **Evidence:**
  1. **Release workflow targets wrong branch:** `.github/workflows/build-and-publish.yml:130` runs `actions/checkout@v7` with `ref: master` to bump and push `hassio-addon/config.yaml`. This fork's default branch is `main` (`AGENTS.md:190`), so tagging a release `vX.Y.Z` will fail `update-ha-config` or commit to a nonexistent/stale `master` branch.
  2. **HA add-on pulls upstream image instead of fork image:** `hassio-addon/config.yaml:5` points to `url: https://github.com/doublegate/ankermake-m5-protocol` and `build-and-publish.yml:97` pushes `ghcr.io/${{ github.repository }}-ha` (`doublegate`), yet `hassio-addon/config.yaml:18` still specifies `image: ghcr.io/django1982/ankermake-m5-protocol-ha` and `hassio-addon/Dockerfile:1` defaults `BUILD_FROM=ghcr.io/django1982/ankermake-m5-protocol:latest`.
  3. **Docker Compose image mismatch:** `README.md:91-94` instructs:
     ```sh
     docker build -t ankerctl:local --build-arg UID=$(id -u) --build-arg GID=$(id -g) .
     cp .env.example .env
     docker compose up
     ```
     Both `docker-compose.yaml:3` and `docker-compose_offline.yaml:42` specify `image: django01982/ankerctl:local` with **no `build:` section**. Following `README.md` or `documentation/install-from-docker.md` (`docker compose pull && docker compose up`) fails with an image pull error (`django01982/ankerctl:local` does not exist locally or on Docker Hub), and `documentation/install-from-docker.md:57` (`docker compose build ...`) fails because no `build:` key is defined.
  4. **`docker-import.sh` fails on eufyMake Studio `user_info`:** Lines 30–34 loop over `suffix="eufyMake Studio Profile/cache/offline/user_info"`, run `docker cp -L "${name}" ${CONTAINER}:/tmp` (creating `/tmp/user_info`), then hardcode `docker exec -it ${CONTAINER} /app/ankerctl.py -k config import /tmp/login.json` — failing with file-not-found for `user_info`, disabling TLS verification (`-k`), and leaving the credential file in `/tmp` inside the container.
- **Impact:** Cutting a tagged release on this fork will fail in GitHub Actions; HA add-on users installing from `doublegate` silently run upstream's image instead of this fork's fixes (such as session-key binding and SQLite lock fix); fresh Docker Compose installs fail out of the box.
- **Recommendation:**
  1. Change `ref: master` to `ref: main` (or `${{ github.event.repository.default_branch }}`) in `.github/workflows/build-and-publish.yml:130`.
  2. Update `hassio-addon/config.yaml:18` and `hassio-addon/Dockerfile:1` to `ghcr.io/doublegate/ankermake-m5-protocol-ha` / `ghcr.io/doublegate/ankermake-m5-protocol:latest` (consistent with `repository.yaml`).
  3. Update `docker-compose.yaml` and `docker-compose_offline.yaml` to use `image: ankerctl:local` plus a `build: .` block (matching `README.md` and `install-from-docker.md`).
  4. Fix `docker-import.sh` to copy directly to `/tmp/ankerctl-import-login`, pass that exact path without `-k`, and `rm -f` the temp file inside the container afterward.

---

### ARCH-05: Severe Coverage Gaps in Core Protocol/Notification Paths and 15 Permanently Skipped Security Stubs

- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Locations:**
  - `libflagship/mqttapi.py` (24% coverage; L76 uses deprecated paho-mqtt v1 `mqtt.Client()`)
  - `web/notifications.py` (47% coverage), `libflagship/notifications/apprise_client.py` (48% coverage)
  - `web/service/pppp.py` (57%), `web/service/video.py` (58%), `cli/pppp.py` (60%), `cli/config.py` (64%), `libflagship/ppppapi.py` (64%), `web/__init__.py` (74%, 978 missed stmts)
  - `tests/test_security_validation.py:22-23,199-459` (all 15 skipped tests)
  - `tests/test_camera_helpers.py:23` (writes to tracked `.tmp/` instead of `tmp_path`)
  - `.github/workflows/ci.yml:54` (`pytest==8.4.2`) vs `requirements-dev.txt:2` (`pytest==9.1.1`)
- **Evidence:**
  - Full `pytest --cov` run (`$SCRATCH/vp1/coverage.txt`): 525 passed, 15 skipped, 9 warnings (`paho_mqtt.CallbackAPIVersion.VERSION1` deprecation in `web/service/homeassistant.py:183`); local check confirms `libflagship/mqttapi.py:76` (`mqtt.Client()`) triggers the same deprecation warning when executed, which is hidden only because `AnkerMQTTBaseClient.login()` has 0% test coverage.
  - Every single one of the 15 skipped tests comes from `_pending_security_coverage()` in `tests/test_security_validation.py`:
    - `test_timelapse_filename_path_traversal` (L199)
    - `test_gcode_filename_xss_escaped_in_response` (L219), `test_printer_name_xss_escaped` (L223)
    - `test_oversized_file_upload_rejected` (L231), `test_invalid_upload_rate_rejected` (L246), `test_excessively_long_filament_name` (L296), `test_invalid_temperature_values` (L300)
    - `test_gcode_command_newline_injection` (L308), `test_printer_name_mqtt_injection` (L312)
    - `test_post_without_csrf_token` (L424), `test_excessive_api_requests_rate_limited` (L432), `test_env_var_with_shell_metacharacters` (L440)
    - `test_log_directory_creation_safe_permissions` (L448), `test_config_file_permissions` (L452), `test_timelapse_temp_files_cleaned_up` (L456)
  - `docs/agents/development.md:146` inaccurately claims *"Skips are environment-gated (e.g. platform-specific paths)"*.
  - `tests/test_camera_helpers.py:23` writes `output_dir = Path(".tmp")` directly into the working tree instead of accepting pytest's `tmp_path`.
- **Impact:** Regressions in MQTT TLS/encryption/decoding (`mqttapi.py`), PPPP reconnect/transfer (`ppppapi.py`, `web/service/pppp.py`), Apprise image notifications, and several security controls (timelapse traversal, upload limits, temperature bounds, config permissions) will pass CI undetected.
- **Recommendation:**
  1. Add unit tests with mocked `paho.mqtt.client` sockets for `libflagship/mqttapi.py` (target >= 80%), `web/notifications.py`, `apprise_client.py`, and `libflagship/ppppapi.py` transfer/reconnect error branches; migrate both `libflagship/mqttapi.py:76` and `web/service/homeassistant.py:183` to `paho_mqtt.CallbackAPIVersion.VERSION2`.
  2. Implement the already-enforceable skipped tests in `tests/test_security_validation.py` (timelapse traversal, oversized uploads, upload rate bounds, temperature bounds, config `0o600` permissions, timelapse temp cleanup) and move unimplemented feature ideas (rate limiting, CSRF tokens) out of the test suite into tracked issues.
  3. Switch `tests/test_camera_helpers.py:23` to pytest's `tmp_path` fixture, align `pytest` version between `.github/workflows/ci.yml` and `requirements-dev.txt`, and correct `docs/agents/development.md:146`.

---

### ARCH-06: Undocumented Magic `commandType` Literals vs `.stf` Spec and Dead Generated `static/libflagship.js`

- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Locations:**
  - `specification/mqtt.stf`
  - `web/service/mqtt.py:78,1239,1243`
  - `static/ankersrv.js:529,1547-1719`
  - `static/libflagship.js` (52 LOC), `Makefile:7,11`, `templates/js/libflagship.js.tpl`
- **Evidence:**
  - Three firmware MQTT `commandType` values actively handled in production code are missing from `specification/mqtt.stf` and `libflagship/mqtt.py`:
    - `1057` (`0x0421`, stop-complete reply on stored-file jobs, `web/service/mqtt.py:78`)
    - `1085` (`0x043d`, filament runout, `web/service/mqtt.py:1239`, `static/ankersrv.js:529,1678`)
    - `1086` (`0x043e`, filament runout cleared, `web/service/mqtt.py:1243`, `static/ankersrv.js:1680`)
  - `git grep "libflagship\.js"` confirms **zero** HTML templates (`static/*.html`, `static/tabs/*.html`) or JS files load `static/libflagship.js`; it is only mentioned in documentation (`AGENTS.md`, `docs/agents/development.md`, `ankerctl-plugin/`). Meanwhile `static/ankersrv.js:1547-1719` hardcodes 14 raw numeric `commandType` constants (`1000`, `1001`, `1003`, `1004`, `1005`, `1006`, `1007`, `1021`, `1023`, `1044`, `1052`, `1085`, `1086`).
  - Conversely, 25 of 43 `MqttMsgType` entries, 98 of 101 `P2PCmdType` entries, and 3 of 7 `P2PSubCmdType` entries (`LIGHT_STATE_GET`, `LIVE_MODE_GET`, `VIDEO_RECORD_SWITCH`) in `.stf` are unused in production code (acceptable for reverse-engineered protocol catalogs, but highlights how active extensions stopped updating `.stf`).
- **Impact:** Protocol knowledge is split between `.stf` specs and scattered numeric literals in Python and JS; `static/libflagship.js` adds codegen maintenance overhead while providing zero runtime value.
- **Recommendation:**
  1. Add `1057` (`0x0421`), `1085` (`0x043d`), and `1086` (`0x043e`) to `specification/mqtt.stf` and regenerate `libflagship/mqtt.py` so `web/service/mqtt.py` can use `MqttMsgType` enum members consistently.
  2. Either load `static/libflagship.js` in `static/base.html` and replace raw `commandType` numbers in `static/ankersrv.js`, or remove the dead JS codegen target (`templates/js/`, `templates/lib/js.py`, `static/libflagship.js`, `Makefile:7,11`) and update docs accordingly.

---

### ARCH-07: Two-Way Environment Variable Documentation Drift (`.env.example` & `docs/agents/configuration.md`)

- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Locations:**
  - `.env.example` (40 vars documented, mostly in German)
  - `README.md:186-209`
  - `docs/agents/configuration.md:17-117` (61 vars documented)
  - `web/__init__.py:556-594,626,1135-1148,5791`, `cli/model.py:11,76-91`, `web/service/homeassistant.py:141-142`
- **Evidence:**
  - `README.md:186` states: **`[.env.example](.env.example) is the authoritative list — it documents every variable with its default.`**
  - AST + literal audit (`$SCRATCH/vp1/audit_details.py`) found **62** application environment variables read in production code:
    - **23 implemented env vars are MISSING from `.env.example`:**
      - Server/session/printer: `PRINTER_INDEX` (`web/__init__.py:5791`, `ankerctl.py:100`), `FLASK_PERMANENT_SESSION_LIFETIME` (`web/__init__.py:626`), `UPLOAD_MAX_FORM_MEMORY_KB` (`web/__init__.py:556`), `UPLOAD_MAX_FORM_PARTS` (`web/__init__.py:557`)
      - Security/logging/buffers: `ANKERCTL_MQTT_CA_CERT` (`cli/model.py:11`), `ANKERCTL_CONSOLE_BUFFER_LINES` (`web/__init__.py:570`), `ANKERCTL_PRINTER_ALERT_BUFFER_SIZE` (`web/__init__.py:594`)
      - Home Assistant camera auto-registration: `HA_BASE_URL` (`cli/model.py:76`, `homeassistant.py:141`), `HA_TOKEN` (`cli/model.py:77`, `homeassistant.py:142`)
      - Filament service (14 vars): `FILAMENT_ALLOW_LEGACY_SWAP`, `FILAMENT_MANUAL_SWAP_PREHEAT_TEMP_C`, `FILAMENT_QUICK_MOVE_LENGTH_MM`, `FILAMENT_SWAP_PRIME_LENGTH_MM`, `FILAMENT_SWAP_UNLOAD_LENGTH_MM`, `FILAMENT_SWAP_LOAD_LENGTH_MM`, `FILAMENT_SWAP_HOME_PAUSE_S`, `FILAMENT_SWAP_HOME_SETTLE_S`, `FILAMENT_SWAP_HOME_READY_TEMP_C`, `FILAMENT_SWAP_COOLDOWN_DELAY_S`, `FILAMENT_SWAP_MOTION_SETTLE_S`, `FILAMENT_SWAP_PARK_MIN_TRAVEL_MM`, `FILAMENT_SERVICE_TARGET_ACK_TIMEOUT_S`, `FILAMENT_SERVICE_TEMP_MAX_AGE_S`
    - **1 env var in `.env.example` does NOT exist in code:** `ANKERCTL_PRINT_CONTROLS` (`.env.example:62` — `git grep ANKERCTL_PRINT_CONTROLS` returns only `.env.example:62`).
    - **1 env var in code is MISSING from `docs/agents/configuration.md`:** `FLASK_PERMANENT_SESSION_LIFETIME` (`web/__init__.py:626`, introduced in fork commit `a8910f2`).
- **Impact:** Operators relying on `.env.example` as the "authoritative list" miss critical knobs (`PRINTER_INDEX`, `FLASK_PERMANENT_SESSION_LIFETIME`, `ANKERCTL_MQTT_CA_CERT`, `HA_BASE_URL`/`HA_TOKEN`) and may configure the no-op `ANKERCTL_PRINT_CONTROLS`.
- **Recommendation:** Sync `.env.example` (in English to match `README.md`) with all 62 active variables, remove dead `ANKERCTL_PRINT_CONTROLS`, and add `FLASK_PERMANENT_SESSION_LIFETIME` to `docs/agents/configuration.md`.

---

### ARCH-08: Committed Binary Build Artifacts, Scratch Test Files, and Unreferenced Assets Ship in Releases

- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Locations:**
  - `ankernet_probe.obj` (988,163 bytes — unstripped x86-64 Windows COFF object file at repo root, committed in `b856182`)
  - `examples/ankernet_probe.exe` (399,360 bytes PE32+ executable), `examples/ankernet_probe.exp` (1,823 bytes), `examples/ankernet_probe.lib` (3,646 bytes)
  - `.tmp/tmp*.jpg` (8 committed 0–4 byte files from `ac58fb1`, already ignored for future additions by `.gitignore:48`)
  - `static/i18n/en_EN.json` (184 LOC, 9,501 bytes — 0 references in codebase)
  - `.github/workflows/build-and-publish.yml:162-167`
- **Evidence:**
  - `file ankernet_probe.obj examples/ankernet_probe.* .tmp/*`:
    - `ankernet_probe.obj`: `x86-64 COFF object file, not stripped, 3627 sections, 12202 symbols`
    - `examples/ankernet_probe.exe`: `PE32+ executable for MS Windows 6.00 (console), x86-64`
    - `.tmp/tmp*.jpg`: 4 empty files + 4 four-byte ASCII files (`jpeg`) left over from test runs.
  - `git grep -n "i18n\|en_EN"` returns only `static/i18n/en_EN.json:4`.
  - `.github/workflows/build-and-publish.yml:162-167` builds release `.zip` and `.tar.gz` from `.` excluding only `.git`, `release/`, and `dist/`, shipping compiled Windows binaries (`.obj`, `.exe`, `.lib`, `.exp`) and `.tmp/*.jpg` inside every release source archive.
- **Impact:** Adds ~1.4 MB of opaque Windows compiler outputs to every git clone and source release archive (triggering antivirus false positives and supply-chain hygiene concerns) and clutters the root directory.
- **Recommendation:** `git rm` `ankernet_probe.obj`, `examples/ankernet_probe.{exe,exp,lib}`, and `.tmp/tmp*.jpg` (retaining `examples/ankernet_probe.cpp` source if needed); add `*.obj`, `*.exe`, `*.exp`, `*.lib` to `.gitignore`; either wire up or delete orphan `static/i18n/en_EN.json`.

---

### ARCH-09: Stale, Conflicting, and Bilingual Working Docs + Cross-Manifest Version Drift

- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Locations:**
  - `pyproject.toml:3` (`1.11.0`), `hassio-addon/config.yaml:2` (`1.11.1`), `CHANGELOG.md:66-136` (non-monotonic: `[1.0.0]` -> `[1.0.1]` -> `[1.11.1]` -> `[1.11.0]`)
  - `CODE_REVIEW_REPORT.md` (root, 176 LOC, German, 2026-06-11)
  - `PROGRESS.md` (root, 64 LOC, 2026-02-18) vs `documentation/PROGRESS.md` (110 LOC, German personal host notes)
  - `IMPLEMENTATION_PLAN.md` (root, 86 LOC)
  - `documentation/APPRISE_INTEGRATION_PLAN.md`, `APPRISE_PROGRESS.md`, `APPRISE_TASKS.md`
  - `documentation/SECURITY_AUDIT.md`, `SECURITY_IMPLEMENTATION_PLAN.md`
  - `documentation/MQTT_COMMANDS.md`
  - `ankerctl-plugin/` (8 files, German)
  - `docs/agents/features.md:70`, `docs/agents/development.md:146`, `README.md:300`, `documentation/install-from-git.md:4`
- **Evidence:**
  - **Version drift:** `pyproject.toml` declares `1.11.0`, `hassio-addon/config.yaml` declares `1.11.1`, and `CHANGELOG.md` puts `[1.0.0]`/`[1.0.1]` above `[1.11.1]`/`[1.11.0]`.
  - **Obsolete bug report at root (`CODE_REVIEW_REPORT.md`):** Claims `H1` (timelapse join deadlock under lock), `H3` (`_timelapse.start_capture` missing None-guard), `M1` (unbounded `/ws/upload` queue), and `L5` (`web/service/pppp.py` root logger) are "still open", when all are already fixed in HEAD (`web/service/timelapse.py:799-803`, `web/service/mqtt.py:395,423`, `web/__init__.py:2737`, `web/service/pppp.py:3`).
  - **Conflicting progress docs:** Two `PROGRESS.md` files exist; `documentation/PROGRESS.md` is an upstream maintainer's personal German host runbook referencing private LAN IP `<lan-ip>`, `/data_hdd/ankermake-m5-protocol-django1982`, and `django01982/ankerctl:local`.
  - **Contradictory security & protocol docs:**
    - `documentation/SECURITY_AUDIT.md:49` states *"Key gesetzt -> Lesen (GET) bleibt offen, nur Schreibzugriffe (POST) geschützt"*, contradicting `_PROTECTED_GET_PATHS` (26 protected GET endpoints + `/api/debug/*`, `/api/timelapse/*`, `/api/timelapse-snapshot/*`, `/api/history/<id>/thumbnail`, and all 5 `/ws/*` endpoints in `web/__init__.py:6001-6175`).
    - `documentation/MQTT_COMMANDS.md:107` advises deriving print progress from `ct=1052` layer counts (contradicting `docs/agents/patterns-and-tasks.md:117` which explicitly warns to use `ct=1001`, not `ct=1052`) and omits `ct=1005` (fan speed), `ct=1021` (Z-offset), `ct=1057`, `ct=1085`, `ct=1086`.
    - `IMPLEMENTATION_PLAN.md:35` claims the timelapse gallery is in `static/tabs/history.html` (actually `static/tabs/timelapse.html`).
  - **Drifting plugin (`ankerctl-plugin/`):** 8 German Claude Code files duplicate `AGENTS.md` while omitting `/ws/upload`, listing only 4 of 8 services, and telling users to run `docker compose up --build` (broken without `build:` in `docker-compose.yaml`).
  - **Minor factual drift:** `docs/agents/features.md:70` states saved bed-level files use `YYYYMMDD_HHMMSS.bed` (actual: `web/__init__.py:4066` uses `YYYYMMDD_HHMMSS_p{printer_index}.bed`); `README.md:300` mentions only 3 generated files (omits `static/libflagship.js`); `documentation/install-from-git.md:4` has typo `ankerctly.py`.
- **Impact:** Human contributors and coding agents encounter contradictory facts about auth policy, open bugs, version numbers, and Docker commands depending on which markdown file they read first.
- **Recommendation:** Archive or remove historical scratch docs (`CODE_REVIEW_REPORT.md`, `PROGRESS.md`, `IMPLEMENTATION_PLAN.md`, `documentation/PROGRESS.md`, `documentation/APPRISE_*.md`, `documentation/SECURITY_*.md`, `ankerctl-plugin/`), reconcile `pyproject.toml` and `hassio-addon/config.yaml` before the next release, and fix the 4 minor factual errors in `MQTT_COMMANDS.md`, `docs/agents/features.md`, `docs/agents/development.md`, and `install-from-git.md`.

---

### ARCH-10: Dead Production Functions/Helpers and Embedded `unittest.TestCase` in `libflagship/cyclic.py`

- **Status:** `CONFIRMED`
- **Severity:** `Low`
- **Locations:**
  - `libflagship/cyclic.py:86-134` (`class TestCyclic(unittest.TestCase)`)
  - `cli/mqtt.py:155-162` (`mqtt_query`)
  - `libflagship/notifications/events.py:32-33` (`is_known_event`)
  - `web/__init__.py:421-423` (`_camera_feature_available`)
  - `web/__init__.py:1055-1079` (`_stop_switchable_services`)
  - `web/__init__.py:1729-1735` (`_send_filament_service_gcode`)
  - `libflagship/httpapi.py:180-221` (`AnkerHTTPHubApiV1`, `AnkerHTTPHubApiV2` — test-only, unused in prod)
  - `static/ankersrv.js:91-93` (`getPercentage`), `static/ankersrv.js:6146-6200+` (`dbgRefreshBedLevel`)
- **Evidence:**
  - Full-repo AST + `git grep` verification (`$SCRATCH/vp1/deep_check.py`, `$SCRATCH/vp1/audit_details.py`) confirmed zero callers anywhere in production code or tests for the 5 Python functions (`mqtt_query`, `is_known_event`, `_camera_feature_available`, `_stop_switchable_services`, `_send_filament_service_gcode`) and 2 JS functions (`getPercentage`, `dbgRefreshBedLevel`).
  - `dbgRefreshBedLevel` queries DOM elements `#dbg-bedlevel-status`, `#dbg-bedlevel-grid`, `#dbg-bedlevel-stats`, `#dbg-bedlevel-refresh` which no longer exist in `static/tabs/debug.html` (bed-leveling moved to Setup).
  - `getPercentage(progress)` has a stale 2-parameter JSDoc (`@param {number} layer`, `@param {number} total`) and zero callers.
  - `libflagship/cyclic.py:86-134` embeds `class TestCyclic(unittest.TestCase)` inside the production library; `pyproject.toml:10` sets `testpaths = ["tests"]`, so these 41 lines never run during `pytest` and import `unittest` in production.
  - All 92 Flask/WS routes (`87 HTTP`, `5 WS`) were cross-checked against `static/`, Jinja `url_for()`, `Dockerfile`, and OctoPrint slicer API: **0 dead routes** and **0 duplicate routes** were found; **0 unmatched JS `/api/` or `/ws/` URLs** were found.
- **Impact:** Dead helpers obscure active code paths (especially inside the 6,182-LOC `web/__init__.py` and 7,226-LOC `static/ankersrv.js`) and distort coverage metrics (`libflagship/cyclic.py` reports 45% solely due to embedded unexecuted tests).
- **Recommendation:** Move `TestCyclic` from `libflagship/cyclic.py` into `tests/test_cyclic.py` (removing `import unittest` from `libflagship/cyclic.py`), remove the 5 unused Python helpers and 2 dead JS functions, and decide whether `AnkerHTTPHubApiV1`/`V2` are retained as public `libflagship` library surface (document if yes).

---

### ARCH-11: Frontend HTTP Error Formatting Loses Reason Text Over HTTP/2 Reverse Proxies

- **Status:** `CONFIRMED`
- **Severity:** `Info`
- **Locations:**
  - `static/ankersrv.js:2342`
  - Deployment context: `<workstation>/Code/Local_Only-Projects/OctoPrint-RPi_3B/docs/operations/authentication-and-sessions.md:97-98`
- **Evidence:**
  - `static/ankersrv.js:2342` renders `flash_message(\`HTTP Error ${resp.status}: ${resp.statusText}\`, "danger");` without parsing the JSON `error` field from the response body (unlike `static/ankersrv.js:5433,5509,5916`, which use `data.error || resp.statusText`).
  - Under HTTP/2 (as served by Caddy + Tailscale in the RPi 3B deployment), `resp.statusText` is always empty, producing truncated banners like `HTTP Error 401: `.
- **Impact:** Degrades operator diagnostics when served behind HTTP/2 reverse proxies.
- **Recommendation:** Parse JSON `error` (with fallback to `resp.statusText` or response text) at `static/ankersrv.js:2342` to match the pattern already used at lines 5433, 5509, and 5916.

---

## 8. Limitations

- **Static & local-test scope only:** Per audit constraints, no real printer, AnkerMake cloud endpoint, MQTT broker, or LAN/Tailscale host was contacted. Runtime behavior under live PPPP packet loss, cloud auth/CAPTCHA, and real M5/M5C firmware replies was not exercised.
- **Transwarp runtime dependency workaround:** Because `requirements-dev.txt` omits `mako` and `lxml`, `transwarp` diff inspection was executed on an isolated scratch copy (`$SCRATCH/vp1/tw_check/`) using host pure-Python `mako` and a stubbed `lxml.etree` module (which is only imported for `--export xml`, not `-d`).
- **JavaScript static analysis:** Dead JS detection checked top-level `function` declarations and string-literal `/api/` & `/ws/` references via regex rather than a full JS AST/bundling graph; nested callbacks or dynamically constructed object methods were not exhaustively analyzed for deadness.
- **Non-overlap with other viewpoints:** Security vulnerabilities (e.g., auth bypasses, SSRF, CSP/XSS), concurrency races, and performance bottlenecks were noted only where they intersect architectural boundaries, coverage, or documentation accuracy; deeper analysis belongs to dedicated viewpoints.
