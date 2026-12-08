# Viewpoint 5: Code Quality and Maintainability Audit (`QUAL-`)

- **Target:** `doublegate/ankermake-m5-protocol` (`ankerctl`) at commit `2d176d6`
- **Scope:** Hand-written runtime core (`ankerctl.py`, `cli/`, `libflagship/`, `web/`), generated protocol files (`libflagship/{pppp,mqtt,amtypes}.py`), frontend (`static/ankersrv.js`), test suite (`tests/`), and repository tooling/configuration.
- **Tools Executed (read-only against worktree):** `ruff 0.17.6` (`--isolated`), `radon 6.0.1` (`cc`, `mi`, `raw`), Python 3.11.15 `ast` analysis scripts, `pytest` (`--durations=20`, `-p no:cacheprovider`).

---

## 1. Executive Summary

`ankerctl` has grown organically across multiple upstream forks and rapid feature phases (print history, timelapse, external cameras, Home Assistant discovery, filament profiles + swap wizard, multi-printer routing, debug console) without structural refactoring or automated lint/type gates. While the test suite is substantial (**525 passed, 15 skipped in 23.24s**) and protocol separation (`libflagship/` -> `cli/` & `web/`) is preserved, maintainability has degraded severely in the web and UI layers:

| Metric | Value | Assessment |
|---|---|---|
| Total Python runtime core (incl. generated) | 22,042 LOC / 17,483 SLOC / 14,597 LLOC | 5% comment ratio (`C/L`) |
| Largest Python file | `web/__init__.py` — **6,182 LOC** (92 routes, 218 top-level funcs) | Critical monolith (`MI = 0.00`, Grade C) |
| Largest JS file | `static/ankersrv.js` — **7,226 LOC** (single `$(function(){})` closure) | Critical monolith (194 funcs, 58 `fetch()`) |
| Radon Maintainability Index `= 0.00 (C)` | **4 modules** (`web/__init__.py`, `mqtt.py`, `timelapse.py`, `video.py`) | Severe technical debt cluster |
| Highest Cyclomatic Complexity | `MqttQueue._handle_notification` — **CC = 104 (Grade F)**, 277 LOC | Unmaintainable state-machine hotspot |
| Ruff 0.17.6 default (`--isolated`) | **567** repo / **375** hand-written runtime core / **23** generated | Includes **1 confirmed runtime bug (`F821`)** |
| Ruff classic (`--select E4,E7,E9,F`) | **350** repo / **93** hand-written runtime core / **229** generated | `224 F405` in generated code masks core hits |
| Ruff extended (`B,C90,SIM,PIE,PERF`) | **143** hand-written runtime core / **2** generated | 39 `C901`, 38 `SIM105`, 12 `B904`, 6 `SIM115` |
| Type annotation coverage (runtime core) | **0.9% fully annotated** (9/971 funcs), **1.1% returns**, **3.4% params** | Effectively untyped codebase |
| CI static quality gates | `compileall` + `pytest` only (`Makefile:17-19`, `.github/workflows/ci.yml:57`) | Zero Python/JS lint, format, or type checks |
| Test suite health | 525 passed, **15 skipped** (all in `test_security_validation.py`), 9 warnings | 2 slow tests = **54.3%** of total runtime |

**Highest-priority findings:**
1. **`QUAL-01` (High):** Confirmed `UnboundLocalError` bug at `ankerctl.py:705` (`F821`: references `E` outside its `except` block on non-CAPTCHA login failure).
2. **`QUAL-02` & `QUAL-03` (High):** Four `MI = 0.00` Python monoliths + `static/ankersrv.js` (7,226 LOC) + `MqttQueue._handle_notification` (`CC=104`, Grade F) with 3x copy-pasted print-completion logic.
3. **`QUAL-04` & `QUAL-05` (High/Medium):** Copy-paste duplication has already caused real **bug-fix divergence**: `FilamentStore._connect()` (`web/service/filament.py:317-328`) missed the commit `1856632` `self._lock` concurrency fix applied to `PrintHistory._connect()`; `web/notifications.py:375-384` missed `extra_headers` and leaks `?apikey=` into `ffmpeg` URL argv; `web/service/timelapse.py:820-823` ignores `app.config["port"]`.
4. **`QUAL-10` & `QUAL-11` (Medium):** Obsolete/unenforced linter configs (`.pep8`, `.prettierrc`, `.hintrc`), zero CI lint gate, 15 permanently skipped security stubs + 1 tautological mocked SQLi test, and 12 `importlib.reload(web)` cycles caused by import-time Flask app creation and dev-mode branching.

---

## 2. Ruff Static Lint Audit

### Methodology & Scope Split

`ruff 0.17.6` was executed with `--isolated` and `RUFF_CACHE_DIR` in scratch so no host user configuration influenced results. Because `ruff 0.17.6` ships an expanded default rule set (including `BLE`, `LOG`, `I`, `S110`/`S112`, `PLW`, `PLR`, `SIM`, `PIE`, `UP`, `RUF`), we report three distinct passes:
1. **Ruff 0.17.6 default (`ruff check --isolated --statistics`)** across full repo vs hand-written runtime core vs generated files.
2. **Classic Pyflakes/Pycodestyle (`ruff check --isolated --select E4,E7,E9,F --statistics`)** to isolate `import *`, unused symbols, and syntax/name errors.
3. **Extended quality rules (`ruff check --isolated --select B,C90,SIM,PIE,PERF --statistics`)** on runtime core (`ankerctl.py`, `cli/`, `web/`, `libflagship/`).

### 2.1 Rule Breakdown — Ruff 0.17.6 Default (`--isolated`)

| Code | Rule | Full Repo | Hand-Written Repo (excl. gen/examples) | Hand-Written Runtime Core | Generated (`pppp`/`mqtt`/`amtypes`) | Fixable |
|---|---|---:|---:|---:|---:|---|
| `BLE001` | `blind-except` | 130 | 102 | 101 | 0 | No |
| `I001` | `unsorted-imports` | 97 | 67 | 37 | 3 | Safe |
| `LOG015` | `root-logger-call` | 93 | 93 | 93 | 0 | No |
| `F401` | `unused-import` | 34 | 22 | 13 | 3 | Safe/Unsafe |
| `S110` | `try-except-pass` | 33 | 27 | 26 | 0 | No |
| `SIM117` | `multiple-with-statements` | 18 | 18 | 16 | 0 | Unsafe |
| `PLW1508` | `invalid-envvar-default` | 17 | 17 | 17 | 0 | No |
| `PLR2044` | `empty-comment` | 16 | 0 | 0 | 16 | Safe |
| `PIE790` | `unnecessary-placeholder` | 13 | 13 | 0 | 0 | Safe |
| `UP017` | `datetime-timezone-utc` | 11 | 11 | 7 | 0 | Safe |
| `EXE001` | `shebang-not-executable` | 11 | 1 | 1 | 0 | No |
| `TRY401` | `verbose-log-message` | 9 | 7 | 7 | 0 | No |
| `SIM102` | `collapsible-if` | 8 | 8 | 8 | 0 | No |
| `PLR1730` | `if-stmt-min-max` | 8 | 8 | 8 | 0 | Safe |
| `SIM115` | `open-file-with-context-handler` | 8 | 6 | 6 | 0 | No |
| `PLR1722` | `sys-exit-alias` | 7 | 1 | 1 | 0 | No |
| `F841` | `unused-variable` | 6 | 5 | 2 | 0 | No |
| `SIM114` | `if-with-same-arms` | 4 | 4 | 4 | 0 | Safe |
| `S112` | `try-except-continue` | 4 | 1 | 1 | 0 | No |
| `F541` | `f-string-missing-placeholders` | 3 | 0 | 0 | 0 | Safe |
| `RUF012` | `mutable-class-default` | 3 | 2 | 2 | 1 | No |
| `RUF046` | `unnecessary-cast-to-int` | 3 | 3 | 3 | 0 | No |
| `PLW1510` | `subprocess-run-without-check` | 2 | 2 | 2 | 0 | No |
| `RUF059` | `unused-unpacked-variable` | 2 | 2 | 1 | 0 | No |
| `F821` | **`undefined-name`** | **1** | **1** | **1** | 0 | No |
| `E722` | `bare-except` | 1 | 0 | 0 | 0 | No |
| `W605` | `invalid-escape-sequence` | 1 | 0 | 0 | 0 | Safe |
| `G010` | `logging-warn` | 1 | 1 | 1 | 0 | Safe |
| Other (`UP*`, `G201`, `PIE*`, `B009`, `SIM103`, `C408`, `RET501`, `RUF022`, `PLR*`, `TRY201`) | Misc hygiene (1–2 each) | 23 | 21 | 18 | 0 | Mixed |
| **Total** | | **567** | **443** | **375** | **23** | 207 safe / 25 unsafe |

### 2.2 Classic Pyflakes/Pycodestyle (`--select E4,E7,E9,F`)

| Code | Rule | Full Repo | Hand-Written Runtime Core | Generated (3 files) | Tests | Examples |
|---|---|---:|---:|---:|---:|---:|
| `F405` | `undefined-local-with-import-star-usage` | 224 | 0 | **224** | 0 | 0 |
| `E402` | `module-import-not-at-top-of-file` | 75 | **73** | 0 | 2 | 0 |
| `F401` | `unused-import` | 34 | 13 | 3 | 9 | 9 |
| `F841` | `unused-variable` | 6 | 2 | 0 | 3 | 1 |
| `F541` | `f-string-missing-placeholders` | 3 | 0 | 0 | 0 | 3 |
| `E741` | `ambiguous-variable-name` | 2 | 2 | 0 | 0 | 0 |
| `E721` | `type-comparison` | 2 | 2 | 0 | 0 | 0 |
| `F403` | `undefined-local-with-import-star` | 2 | 0 | **2** | 0 | 0 |
| `E722` | `bare-except` | 1 | 0 | 0 | 0 | 1 |
| `F821` | `undefined-name` | 1 | **1** | 0 | 0 | 0 |
| **Total** | | **350** | **93** | **229** | **14** | **14** |

### 2.3 Extended Bugbear/Complexity/Simplification/Perf (`--select B,C90,SIM,PIE,PERF`)

| Code | Rule | Hand-Written Runtime Core | Generated | Top Offenders |
|---|---|---:|---:|---|
| `C901` | `complex-structure` (McCabe > 10) | **39** | 0 | `web/__init__.py` (16), `web/service/mqtt.py` (4), `ankerctl.py` (2), `timelapse.py` (2), `service.py` (2), `apprise_client.py` (2) |
| `SIM105` | `suppressible-exception` | 38 | 0 | `web/lib/service.py` (6), `web/__init__.py` (5), `timelapse.py` (5) |
| `SIM117` | `multiple-with-statements` | 16 | 0 | Nested `with` blocks across `web/` |
| `B904` | `raise-without-from-inside-except` | **12** | 2 | `web/config.py` (5), `web/__init__.py` (4), `web/service/pppp.py` (2), `web/service/filament.py` (1) |
| `SIM102` | `collapsible-if` | 8 | 0 | `web/` |
| `PERF401` | `manual-list-comprehension` | 6 | 0 | Loop-based `.append()` |
| `SIM115` | `open-file-with-context-handler` | **6** | 0 | `apprise_client.py` (3), `pktdump.py` (1), `camera.py` (1), `notifications.py` (1) |
| `SIM108` | `if-else-block-instead-of-if-exp` | 5 | 0 | Minor readability |
| `B007` | `unused-loop-control-variable` | 5 | 0 | Loop index unused |
| `SIM114` | `if-with-same-arms` | 4 | 0 | Redundant branches |
| `PIE808`/`PIE810`/`SIM103` | Minor simplifications | 4 | 0 | `range(0, ...)`, `startswith`, bool return |
| **Total** | | **143** | **2** | 13 safe / 46 unsafe fixes |

*(Notably zero hits for `F811` redefined-name, `B006` mutable-argument-default, and `B023` function-uses-loop-variable.)*

---

## 3. Complexity & Maintainability Hotspots (`radon` + JS Analysis)

### 3.1 Python Cyclomatic Complexity & Raw Summary

Command: `radon cc -s -a ankerctl.py cli libflagship web` and `radon raw -s ...`
- **Analyzed blocks:** 1,219 total (1,009 hand-written + 210 generated); average complexity **4.15 (Grade A)**.
- **Hand-written grade distribution:** `A: 725 (71.9%)`, `B: 192 (19.0%)`, `C: 78 (7.7%)`, `D: 10 (1.0%)`, `E: 3 (0.3%)`, `F: 1 (0.1%)`.
- **Raw metrics (all runtime Python):** `22,042 LOC`, `17,483 SLOC`, `14,597 LLOC`, `1,030 comments` (5% `C/L`, 7% `(C+M)/L`), `3,279 blank`.

### 3.2 Top 20 Highest Cyclomatic Complexity Functions

| Rank | Location | Function / Method | CC (Grade) | LOC |
|---:|---|---|---:|---:|
| 1 | `web/service/mqtt.py:1350-1626` | `MqttQueue._handle_notification` | **104 (F)** | 277 |
| 2 | `web/__init__.py:2568-2723` | `pppp_state` | **39 (E)** | 156 |
| 3 | `web/service/mqtt.py:1258-1348` | `MqttQueue._forward_to_ha` | **36 (E)** | 91 |
| 4 | `web/service/video.py:563-663` | `VideoQueue.worker_run` | **31 (E)** | 101 |
| 5 | `web/service/filetransfer.py:58-187` | `FileTransferService.send_bytes` | **28 (D)** | 130 |
| 6 | `web/service/pppp.py:439-536` | `PPPPService.worker_run` | **28 (D)** | 98 |
| 7 | `web/__init__.py:5662-5741` | `register_services` | **27 (D)** | 80 |
| 8 | `web/service/homeassistant.py:86-156` | `HomeAssistantService.reload_config` | **26 (D)** | 71 |
| 9 | `web/service/timelapse.py:535-661` | `TimelapseService.start_capture` | **25 (D)** | 127 |
| 10 | `web/service/timelapse.py:805-893` | `TimelapseService._take_snapshot` | **24 (D)** | 89 |
| 11 | `web/notifications.py:326-413` | `AppriseNotifier._capture_live_snapshot` | **23 (D)** | 88 |
| 12 | `web/service/mqtt.py:1203-1256` | `MqttQueue._update_filament_state` | **22 (D)** | 54 |
| 13 | `web/__init__.py:5176-5339` | `app_api_filament_service_swap_start` | **21 (D)** | 164 |
| 14 | `web/lib/service.py:462-525` | `ServiceManager.replace_service` | **21 (D)** | 64 |
| 15 | `web/__init__.py:5752-5836` | `webserver` | **20 (C)** | 85 |
| 16 | `web/__init__.py:6112-6182` | `_check_api_key` | **20 (C)** | 71 |
| 17 | `web/__init__.py:2749-2810` | `ctrl` | **20 (C)** | 62 |
| 18 | `web/camera.py:105-159` | `resolve_camera_settings` | **20 (C)** | 55 |
| 19 | `web/__init__.py:3988-4073` | `_read_bed_leveling_grid` | **19 (C)** | 86 |
| 20 | `ankerctl.py:639-711` | `config_login` | **19 (C)** | 73 |

*(Notable long-but-linear functions outside top 20 CC: `_run_legacy_swap_unload` at `web/__init__.py:1948-2158` is 211 LOC, `CC=9`; `HomeAssistantService._publish_discovery` at `web/service/homeassistant.py:393-575` is 183 LOC, `CC=9`.)*

### 3.3 Lowest Maintainability Index (`radon mi -s`) Files

| File | MI Score (Grade) | LOC | SLOC | LLOC | Comments |
|---|---:|---:|---:|---:|---:|
| `web/__init__.py` | **0.00 (C)** | 6,182 | 4,952 | 4,188 | 150 |
| `web/service/mqtt.py` | **0.00 (C)** | 2,111 | 1,784 | 1,453 | 54 |
| `web/service/timelapse.py` | **0.00 (C)** | 1,581 | 1,321 | 1,113 | 40 |
| `web/service/video.py` | **0.00 (C)** | 812 | 685 | 561 | 15 |
| `web/camera.py` | **9.08 (B)** | 508 | 430 | 319 | 0 |
| `web/service/history.py` | **9.19 (B)** | 860 | 693 | 511 | 38 |
| `web/lib/service.py` | **10.38 (B)** | 644 | 511 | 489 | 23 |
| `libflagship/notifications/apprise_client.py` | **11.88 (B)** | 335 | 268 | 270 | 0 |
| `web/notifications.py` | **12.89 (B)** | 413 | 361 | 331 | 2 |
| `libflagship/ppppapi.py` | **17.99 (B)** | 608 | 465 | 411 | 18 |

### 3.4 Frontend Structural Profile (`static/ankersrv.js`)

- **Size & scoping:** **7,226 LOC** in a single file with **zero top-level exports or module boundaries** — line 1 opens `$(function () {` and holds **all 194 named functions/arrow-consts, 1 class (`AutoWebSocket`), and 58 `fetch()` calls** in a single shared mutable closure.
- **Nesting depth:** Maximum indentation is **44 spaces** (11 nesting levels at 4 spaces); **118 lines** sit at `>= 28` spaces indentation.
- **Largest functions (by brace span):** `_renderFilaments` (L6730–6833, 104 LOC), `timelapseSelectSnapshot` (L4764–4856, 93 LOC), `bedLevelCompare` (L3083–3174, 92 LOC), `dbgRefreshServices` (L5807–5895, 89 LOC), `loadTimelapses` (L5030–5108, 79 LOC), `bedLevelRenderGrid` (L2809–2885, 77 LOC), `scheduleExternalCameraPreview` (L894–969, 76 LOC), `loadHistory` (L4437–4498, 62 LOC), `renderPrinterSettingsSummary` (L2435–2495, 61 LOC), `filamentUpdateSwapState` (L6638–6698, 61 LOC).

---

## 4. Concrete Decomposition Proposals

### 4.1 `web/__init__.py` (6,182 LOC) — Flask Blueprint & Service-Helper Plan

AST analysis of `web/__init__.py` catalogs **218 top-level functions**, **10 nested dev-mode route functions** (`L5839-5978`), **6 classes**, **73 module-level assignments/constants**, **87 HTTP routes**, **5 WebSocket routes**, and **5 Flask request/response/template hooks**.

#### Proposed Module Layout

| Target Module | Moved AST LOC* | Funcs | Routes | Classes / Primary Responsibility |
|---|---:|---:|---:|---|
| `web/filament_swap.py` (or `web/filament_swap/` pkg) | ~1,041 | 50 | 0 | `_FilamentSwapCancelled`, `FILAMENT_SERVICE_*` constants (L1119–1203), advanced command config loader, swap state lock/registry, thermal/motion wait loops, `_run_legacy_swap_unload` (211 LOC) & `_run_legacy_swap_load` (104 LOC) |
| `web/services_registry.py` | ~639 | 37 | 0 | Per-printer service naming (`mqttqueue:N`, `videoqueue:N`, `pppp:N`), `borrow_*`/`stream_*`/`get_*_service`, `set_printer_light_state`, `_requested_printer_index`, `_active_printer`, `_printer_is_unsupported`, PPPP probe scheduling, `register_services` |
| `web/printer_ops.py` | ~427 | 14 | 0 | Z-offset math/state/confirm (`L1204-1211`, `L2267-2361`), `_UNSAFE_GCODE_PREFIXES`, `_read_bed_leveling_grid`, `_PRINTER_REPORT_COMMANDS`, `_read_printer_report`, `_read_printer_settings_summary` |
| `web/routes/filaments.py` (`filaments_bp`) | ~422 | 12 | 12 | `/api/filaments*` CRUD + apply/duplicate, `/api/filaments/service/{preheat,move,swap,swap/start,swap/confirm,swap/cancel}` |
| `web/routes/config.py` (`config_bp`) | ~390 | 13 | 11 | `/`, `/api/health`, `/api/version`, `/api/printers`, `/api/printers/lan-search`, `/api/printers/active`, `/api/ankerctl/config/{upload,import-slicer,login,upload-rate}`, `/api/ankerctl/server/reload` |
| `web/routes/settings.py` (`settings_bp`) | ~343 | 18 | 14 | `/api/notifications/{settings,test}`, `/api/settings/{camera,launcher-bat,timelapse,mqtt,filament-service,filament-service/advanced,filament-service/advanced/open}`, `_deep_update`, `_build_windows_launcher_bat` |
| `web/routes/ws.py` | ~311 | 5 | 5 | `@sock.route` handlers: `/ws/mqtt`, `/ws/video`, `/ws/pppp-state` (also split probe evaluator out of `pppp_state`), `/ws/upload`, `/ws/ctrl` |
| `web/auth.py` | ~246 | 9 | 0 | `_PROTECTED_GET_PATHS`, `_PRINTER_CONTROL_PREFIXES`, `_api_key_fingerprint`, `_mark_session_authenticated`, `_session_is_authenticated`, `_validate_ws_auth`, `_safe_same_site_redirect_target`, `add_security_headers`, `_require_printer_for_control`, `_block_unsupported_device`, `_check_api_key` |
| `web/logging_buffers.py` | ~243 | 4 | 0 | `_AccessLogNoiseFilter`, `_ConsoleLogBuffer`, `_ConsoleLogFormatter`, `_ConsoleLogBufferHandler`, `_PrinterAlertBuffer`, `_record_printer_alert` |
| `web/routes/camera.py` (`camera_bp`) | ~236 | 4 | 4 | `/video`, `/api/camera/frame`, `/api/camera/stream`, `/api/snapshot` |
| `web/routes/files.py` (`files_bp`) | ~216 | 8 | 4 | `/api/files/{local,printer,printer/thumbnail,printer/print}` + storage probe & preview image proxy helpers |
| `web/routes/printer.py` (`printer_bp`) | ~209 | 14 | 14 | `/api/printer/{gcode,home,control,autolevel,z-offset*,bed-leveling*,settings-summary,runtime-state,alerts}`, `/api/mqtt/reconnect` |
| `web/routes/history.py` (`history_bp`) | ~196 | 5 | 5 | `/api/history`, `/api/history/delete`, `/api/history/<id>/thumbnail`, `/api/history/<id>/reprint` |
| `web/routes/timelapse.py` (`timelapse_bp`) | ~168 | 12 | 12 | `/api/timelapses`, `/api/timelapse-snapshots`, `/api/timelapse/current/{start,dismiss,pause,resume,stop}`, `/api/timelapse/<filename>`, `/api/timelapse-snapshot/<collection_id>[/<filename>]` |
| `web/camera.py` *(merge into existing)* | ~163 | 10 | 0 | Move `_ffmpeg_path`, `_ffmpeg_available`, `_local_web_host_port`, `_video_has_recent_frame`, `_validate_selected_printer_camera`, `_capture_selected_camera_snapshot_temp`, `_prewarm_video_service`, `_enrich_camera_integration`, `SNAPSHOT_*` constants |
| `web/routes/debug.py` (`debug_bp`) | ~145 | 11 | 11 | `/api/console/logs` + 10 `/api/debug/*` routes gated dynamically by `app.config["DEV_MODE"]` (eliminating import-time `if ANKERCTL_DEV_MODE:` branching) |
| `web/__init__.py` *(remaining core)* | ~189 | 2 | 0 | `create_app()` factory + default module-level `app = create_app()`, `webserver()`, request limits, compatibility re-exports |

*\*AST node LOC totals 5,584 across the 17 modules; the remaining 598 lines in `web/__init__.py` are blank lines, section comments, and the module docstring (= 6,182 LOC total). Every one of the 92 routes is accounted for.*

#### Shared State & App-Extension Boundary

Currently `web/__init__.py:287-314,667,5769` mutates ad-hoc attributes onto the module-global `app` (`app.svc`, `app.filaments`, `app.filament_swap_lock`, `app.filament_swap_state`, `app.filament_swap_threads`, `app.pppp_probe_lock`, `app.pppp_probe`, `app.printer_switch_lock`, `app.record_printer_alert`). Replace these with a single typed `AppState` dataclass stored at `app.extensions["ankerctl"]` inside `create_app()`, while exposing thin property/attribute aliases on `app` during migration so existing services (`from web import app; app.svc`) and tests keep working seamlessly.

#### Safe Incremental Refactoring Sequence (Preserving All 195 `monkeypatch` Targets)

Our AST scan of `tests/` found **195 `monkeypatch`/`mock.patch` calls** touching `web`/`app` (**47 calls across 22 unique private `_` symbols**; **148 across 70 public symbols**) plus **36 direct imports/attribute accesses** to 31 private `web._*` symbols (heaviest in `test_web_helpers_and_api.py` [25 private], `test_filament_api.py` [10 private], `test_websockets_and_debug.py` [6 private], `test_reports_video_and_webserver.py` [6 private]).

**Critical Python rebinding trap:** If a route in `web/routes/camera.py` calls `_ffmpeg_path()` imported via `from web.camera import _ffmpeg_path`, then an existing test executing `monkeypatch.setattr("web._ffmpeg_path", ...)` (8 sites!) will **not intercept** the call unless the route looks up through a facade or the test target is updated in lockstep.

Safe 7-step extraction order (green `make check` at every commit):
1. **Step 1 — Leaf pure helpers & buffers:** Extract `web/logging_buffers.py` and pure functions (`_deep_update`, `_z_offset_*`, `_clean_printer_report_output`, `_build_windows_launcher_bat`). Re-export all moved names in `web/__init__.py`.
2. **Step 2 — Auth & request guards (`web/auth.py`):** Extract `_PROTECTED_GET_PATHS`, `_PRINTER_CONTROL_PREFIXES`, `_api_key_fingerprint`, `_session_is_authenticated`, `_check_api_key`, `_block_unsupported_device`, `_require_printer_for_control`, `add_security_headers`, `_validate_ws_auth`. Register via `init_auth(app)` and re-export `_PROTECTED_GET_PATHS`, `_api_key_fingerprint`, `_safe_same_site_redirect_target`, `_validate_ws_auth` on `web`.
3. **Step 3 — Dynamic Debug Blueprint (`web/routes/debug.py`):** Move all 10 `/api/debug/*` routes into `debug_bp` with a `before_request` check on `app.config.get("dev_mode")` (or explicit `register_debug_routes(app)`). Immediately replaces all **12 `importlib.reload(web_module)`** gymnastics in `test_websockets_and_debug.py` and `test_security_validation.py`.
4. **Step 4 — Camera/ffmpeg unification (`web/camera.py` + `web/routes/camera.py`):** Consolidate `_ffmpeg_path`, `_local_web_host_port`, `_capture_selected_camera_snapshot_temp`, and camera/snapshot routes. Update the 8 `web._ffmpeg_path` and 10 `timelapse._resolve_ffmpeg_path` test patches to target `web.camera.ffmpeg_path` in the same commit (or resolve via `web.camera`).
5. **Step 5 — Filament swap state machine (`web/filament_swap.py` + `web/routes/filaments.py`):** Move the 1,041 LOC swap engine + 12 filament routes; update `tests/test_filament_api.py`'s 10 private `_wait_for_filament_*` / `_filament_swap_start_background` patches to target `web.filament_swap`.
6. **Step 6 — Remaining domain Blueprints (`history`, `timelapse`, `files`, `printer`, `settings`, `config`, `ws`):** Extract one blueprint per PR using a shared route helper (`with_mqtt_service(printer_index)` decorator or helper returning 503 consistently). Notice Flask's `url_for("app_root")` at `web/__init__.py:6104` and templates must either preserve endpoint names (`app.add_url_rule` / `endpoint="app_root"`) or update `url_for` calls to `"config.app_root"`.
7. **Step 7 — `create_app()` factory & shared `tests/conftest.py` fixtures:** Convert `web/__init__.py` to expose `create_app(config=None, ...)` with module-level `app = create_app()` retained only for backwards compatibility, and replace the 6 duplicated `_install_app_state` / 14 `FakeConfigManager` copies with pytest fixtures.

### 4.2 Lighter Decomposition Plans for Secondary Monoliths

- **`static/ankersrv.js` (7,226 LOC) — Zero-Build Native ES Modules (`static/js/`):**
  `static/base.html:107-111` loads vendor scripts directly with no bundler, and CSP (`script-src 'self'`) already allows same-origin ES modules (`<script type="module" src="/static/js/main.js">`). Split the single `$(function(){})` closure into 13 focused modules:
  - `js/api.js` (central `apiFetch(url, opts)` solving the HTTP/2 empty `statusText` bug once for all 58 call sites + `withActivePrinterQuery`)
  - `js/ui.js` (L1–607: formatting, `flash_message`, `escapeHtml`, alerts, console log viewer)
  - `js/camera.js` (L829–1048, L3364–3584: camera UI, external preview, snapshot & camera settings)
  - `js/ws.js` (L1244–2130: `AutoWebSocket`, MQTT/CTRL/PPPP/Upload sockets, JMuxer video pump)
  - `js/printer.js` (L1387–1492, L2427–2766, L3336–3363: Z-offset, motion/homing, temps, print controls, settings summary)
  - `js/bed-level.js` (L2767–3335: shared grid renderer, localStorage snapshots, 3-panel diff, auto-level polling)
  - `js/gcode.js` (L3696–4182: GCode console, storage browser, file upload)
  - `js/temp-chart.js` (L4183–4321: Chart.js ring buffer & time window)
  - `js/history.js` (L4322–4657: print history table, filter, bulk delete, reprint)
  - `js/timelapse.js` (L4658–5445: timelapse player, snapshot collections, timelapse settings)
  - `js/settings.js` (L2131–2426, L3585–3695, L5446–5520: Apprise, config login, upload rate, hotend, HA MQTT)
  - `js/debug.js` (L5521–6302: dynamically imported via `if (document.getElementById("debug")) import("./debug.js")` so production pages never parse 780 LOC of debug UI!)
  - `js/filaments.js` (L6303–7190: filament profiles CRUD + swap wizard) + `js/main.js` (L7191–7226: printer switcher & tab bootstrap).

- **`web/service/mqtt.py` (2,111 LOC, 105 methods on `MqttQueue`, `MI = 0.00`):**
  1. `web/service/mqtt_decoders.py` (~220 LOC): pure stateless extractors (`_safe_int`, `_normalize_temp`, `_normalize_progress`, `_extract_*`, `_normalize_filament_state`, `_extract_z_offset_steps`, `_derive_control_display_name`). Independently unit-testable without threads/mocks.
  2. `web/service/mqtt_print_lifecycle.py` (~450 LOC): encapsulate `PrintState` transitions, `_handle_ct_1044`, `_handle_ct_1000`, `_handle_print_schedule`, and a single `_finalize_completed_print()` helper replacing the 3x duplicated completion blocks in `_handle_notification` (dropping CC from **104** to ~12–15 per handler).
  3. `web/service/mqtt_stored_files.py` (~200 LOC): stored-file selection confirmation, preview caching, and start-print payload builders (`L593-805`).
  4. `web/service/mqtt.py` (~800 LOC): `MqttQueue` service lifecycle (`worker_init/start/run/stop`), connection/backoff, GCode/control commands, HA & notification dispatching.

- **`web/service/timelapse.py` (1,581 LOC, 67 methods on `TimelapseService`, `MI = 0.00`):**
  1. `web/service/timelapse_store.py` (~550 LOC): `in_progress`/snapshot archive filesystem layout, `meta.json` read/write, printer-scope filtering, listing, pruning, and deletion (`L895-1170`, `L1321-1581`).
  2. `web/service/timelapse_encoder.py` (~180 LOC): ffmpeg MP4 assembly (`_assemble_video_from`) and orphan recovery assembly (`_scan_in_progress_captures`, `_finalize_capture_dir`).
  3. `web/service/timelapse.py` (~750 LOC): capture session state machine, pause/resume, video/light coordination, and snapshot loop.

---

## 5. Code Duplication & Typing Coverage

### 5.1 Major Duplication Inventory

| Area | Locations | Exact Duplication / Divergence |
|---|---|---|
| **SQLite store lifecycle** | `web/service/history.py:84-162` vs `web/service/filament.py:304-380` | Identical `_open_connection` (WAL, `synchronous=NORMAL`, `foreign_keys=ON`, `timeout=10`, `check_same_thread=False`), `close()`, `_recreate_db_after_corruption()`, `_init_db()` retry. **Diverged:** `PrintHistory._connect()` takes `self._lock` (commit `1856632`); `FilamentStore._connect()` does **not**. `FilamentStore._init_db()` holds `self._lock`; `PrintHistory._init_db()` does **not**. |
| **Camera / ffmpeg snapshot plumbing** | `web/__init__.py:336-359,4501-4562`, `web/camera.py:221-284,450-508`, `web/notifications.py:326-413`, `web/service/timelapse.py:31-41,805-893,1283-1319` | `_ffmpeg_path()` vs `_resolve_ffmpeg_path()`; `_local_web_host_port()` vs inline host/port in `timelapse.py:820-823` (**ignores `app.config["port"]`**); `create_temp_snapshot_file()` re-implemented in `notifications.py:370-372`; `extra_headers` built in `web/__init__.py:4549` and `timelapse.py:826` but **omitted in `notifications.py:375-384`** (falls back to `?apikey=` in URL argv); identical MJPEG multipart frame formatting duplicated twice inside `app_api_camera_stream` (`web/__init__.py:4679-4685` & `4713-4719`). |
| **Flask route & env boilerplate** | `web/__init__.py`, `cli/model.py` | `_requested_printer_index()` called **62×**; `with borrow_mqtt(...)` **46×**; `return {"error": "Service unavailable"}, 503` **20×**; `request.get_json(silent=True)` **24×**; mixed `jsonify({"error": ...})` (20×) vs raw `{"error": ...}` dict returns (190×). Boolean env-var parsing uses `== "true"` at `web/__init__.py:5833,5839` vs `in ("true", "1", "yes")` at `cli/model.py:54,57,69,83`. |
| **Print completion sequence** | `web/service/mqtt.py:1455-1465`, `1595-1607`, `1610-1622` | Same 7-step completion sequence copy-pasted **3 times** inside `_handle_notification` with inconsistent call ordering (`_remember_recent_completion` before vs after `_send_event`). |
| **Frontend `fetch()` error handling** | `static/ankersrv.js` (58 `fetch()` sites) | 4 incompatible error-handling idioms: 32 parse JSON `error` with string fallback, 13 have no `resp.ok` check or silent catch, 10 check `resp.ok` with ad-hoc messages, 3 use `data.error \|\| resp.statusText` (`L5433`, `L5509`, `L5916`), and 1 uses `HTTP Error ${resp.status}: ${resp.statusText}` (`L2342`, fails blank over HTTP/2). |
| **Test harness fixtures** | `tests/*.py` (31 files; `conftest.py` is 10 LOC) | `FakeConfigManager` copy-pasted across **14 test files**; `_install_*_state`/`_restore_*_state` across **6 test files**; `_printer()` factory across 4+ files. |

### 5.2 Type Annotation Coverage (`ast` Scan)

| Scope | Functions / Methods | Fully Annotated (params + return) | Return Annotated | Parameters Annotated | Any Annotation |
|---|---:|---:|---:|---:|---:|
| `ankerctl.py` | 29 | 0 (0.0%) | 0 (0.0%) | 0 / 59 (0.0%) | 0.0% |
| `cli/` | 91 | 5 (5.5%) | 5 (5.5%) | 6 / 155 (3.9%) | 6.6% |
| `libflagship/` (hand-written) | 181 | 0 (0.0%) | 0 (0.0%) | 0 / 314 (0.0%) | 0.0% |
| `web/__init__.py` | 252 | 1 (0.4%) | 1 (0.4%) | 5 / 276 (1.8%) | 1.2% |
| `web/*.py` + `web/lib/` | 105 | 1 (1.0%) | 2 (1.9%) | 29 / 138 (21.0%) | 18.1% |
| `web/service/` | 313 | 2 (0.6%) | 3 (1.0%) | 3 / 325 (0.9%) | 1.3% |
| **Total Hand-Written Core** | **971** | **9 (0.9%)** | **11 (1.1%)** | **43 / 1,267 (3.4%)** | **3.3%** |
| `libflagship/` (generated) | 138 | 0 (0.0%) | 0 (0.0%) | 0 / 101 (0.0%) | 0.0% |

---

## 6. Detailed Findings

### `QUAL-01`: Unbound exception variable `E` in `ankerctl.py` login error handler (`F821`)
- **Severity:** High | **Status:** `CONFIRMED`
- **Evidence:** `ankerctl.py:688-706`, flagged by `ruff check --isolated --select E4,E7,E9,F`:
  ```text
  ankerctl.py:705:50: F821 Undefined name `E`
  ```
  Lines 688–706:
  ```python
  except libflagship.httpapi.APIError as E:
      if E.json and "data" in E.json: ...
  if captcha["id"]:
      ...
  else:
      log.critical(f"Unknown login error: {E}")
  ```
- **Impact:** In Python 3 (PEP 3110), `E` is unconditionally unbound when the `except` suite exits. Any non-CAPTCHA `APIError` during `ankerctl config login` crashes with `UnboundLocalError` instead of logging the server error cleanly.
- **Recommendation:** Save `last_error = None` before the `try` block, assign `last_error = E` inside `except`, and log `last_error` on line 705. Add a CLI regression test in `tests/test_ankerctl_cli.py` covering non-CAPTCHA `APIError`.

### `QUAL-02`: Severe monolithic god-modules across backend and frontend (`MI = 0.00`)
- **Severity:** High | **Status:** `CONFIRMED`
- **Evidence:**
  - `web/__init__.py`: **6,182 LOC**, 87 HTTP routes, 5 WS routes, 218 top-level functions, 6 classes, 73 globals, Radon `MI = 0.00 (C)`.
  - `static/ankersrv.js`: **7,226 LOC** inside a single `$(function () { ... })` closure (`L1–L7226`), 194 functions, 58 `fetch()` calls, max indentation 44 spaces.
  - `web/service/mqtt.py`: **2,111 LOC**, 105 methods on `MqttQueue`, Radon `MI = 0.00 (C)`.
  - `web/service/timelapse.py`: **1,581 LOC**, 67 methods on `TimelapseService`, Radon `MI = 0.00 (C)`.
  - `web/service/video.py`: **812 LOC**, 33 methods on `VideoQueue`, Radon `MI = 0.00 (C)`.
- **Impact:** High cognitive load, hidden cross-feature coupling via shared module/closure state, merge conflicts on unrelated features, and inability to test or load subsystems in isolation (including forcing production browsers to download and parse ~780 LOC of dev-only Debug Tab code on every page load).
- **Recommendation:** Execute the incremental 7-step Blueprint/helper decomposition for `web/__init__.py`, ES module split for `static/ankersrv.js`, and service extractions for `mqtt.py` and `timelapse.py` detailed in Section 4.

### `QUAL-03`: Extreme cyclomatic complexity hotspots (`CC = 104` Grade F, three Grade E)
- **Severity:** High | **Status:** `CONFIRMED`
- **Evidence:** `radon cc -s -a` and `ruff --select C901` (39 functions > CC 10):
  - `web/service/mqtt.py:1350-1626` `MqttQueue._handle_notification`: **CC = 104 (F)**, 277 LOC; handles `ct=1044`, stop confirmations, `ct=1000` (all values 0/1/2/3/8), `PRINT_SCHEDULE`, `EVENT_NOTIFY`, progress normalization, failure recording, and duplicates the 7-step print-completion routine **3 times** (`L1455-1465`, `L1595-1607`, `L1610-1622`) with mismatched ordering of `_remember_recent_completion()` vs `_send_event()`.
  - `web/__init__.py:2568-2723` `pppp_state`: **CC = 39 (E)**, 156 LOC (interleaves WS I/O, MQTT staleness tracking, probe backoff scheduling, and state transitions).
  - `web/service/mqtt.py:1258-1348` `MqttQueue._forward_to_ha`: **CC = 36 (E)**, 91 LOC.
  - `web/service/video.py:563-663` `VideoQueue.worker_run`: **CC = 31 (E)**, 101 LOC.
  - Ten additional Grade D (`CC 21–28`) functions across `filetransfer.py`, `pppp.py`, `web/__init__.py`, `homeassistant.py`, `timelapse.py`, `notifications.py`, `mqtt.py`, and `web/lib/service.py`.
- **Impact:** Branch explosion makes state-machine edge cases (such as premature completion, pause/resume transitions, and stale-probe loops) error-prone and expensive to reason about.
- **Recommendation:** Dispatch `MqttQueue._handle_notification` by `commandType` to dedicated methods (`_handle_ct_1044`, `_handle_ct_1000`, `_handle_print_progress`) and extract a single `_finalize_completed_print()` method; extract a pure state-evaluator helper from `pppp_state`; adopt a Ruff `C901` ceiling (`max-complexity = 15` initially) in CI for new/modified functions.

### `QUAL-04`: Copy-pasted SQLite boilerplate caused concurrency fix divergence in `FilamentStore`
- **Severity:** High | **Status:** `CONFIRMED`
- **Evidence:**
  - `web/service/history.py:84-152` vs `web/service/filament.py:304-380`: near-identical `_open_connection`, `_connect`, `close`, `_recreate_db_after_corruption`, and `_init_db`.
  - Commit `1856632` fixed the `check_same_thread=False` transaction corruption race by acquiring `with self._lock:` inside `PrintHistory._connect()` (`web/service/history.py:143`).
  - `FilamentStore._connect()` (`web/service/filament.py:317-328`) **does not acquire `self._lock`**:
    ```python
    @contextlib.contextmanager
    def _connect(self):
        conn = self._conn
        if conn is None:
            raise RuntimeError("Filament store: database connection is closed")
        try:
            yield conn
            conn.commit()
    ```
  - Conversely, `FilamentStore._init_db()` (`filament.py:362`) holds `self._lock`, while `PrintHistory._init_db()` (`history.py:120`) does not. Both classes also retry `_open_connection()` + `executescript()` without a guard on second failure (`history.py:127-129`, `filament.py:373-379`).
- **Impact:** Any direct or future concurrent caller of `FilamentStore._connect()` without outer locking will hit the exact SQLite transaction corruption bug (`cannot start a transaction within a transaction`) that plagued `PrintHistory`. Maintaining two parallel copies guarantees future SQLite fixes drift again.
- **Recommendation:** Extract a shared `web/lib/sqlite_store.py` (`SQLiteStore` base class/mixin) owning WAL configuration, locked `_connect()`, safe `close()`, WAL/SHM corruption cleanup, and guarded recovery, and inherit from it in both `PrintHistory` and `FilamentStore`.

### `QUAL-05`: Duplicated camera/ffmpeg snapshot plumbing caused `api_key` URL exposure and port divergence
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:**
  - `web/camera.py:465-478` omits `api_key` from the `ffmpeg` URL only when the caller passes `extra_headers`.
  - `web/__init__.py:4549` and `web/service/timelapse.py:826` build `extra_headers = f"X-Api-Key: {api_key}\r\n"`, **but `web/notifications.py:375-384` calls `capture_camera_snapshot_to_file(..., api_key=app.config.get("api_key"))` without `extra_headers`**, falling back to `?apikey=<key>` in `ffmpeg`'s URL argument.
  - `web/service/timelapse.py:820-823` duplicates `web/__init__.py:4501-4506` (`_local_web_host_port`) inline, omitting `app.config.get("port")` — breaking timelapse snapshots when `--port` is passed via CLI instead of `FLASK_PORT`.
  - `web/service/timelapse.py:31-40` defines `_resolve_ffmpeg_path()` as a lazy-import wrapper around `web._ffmpeg_path()` (`web/__init__.py:336-355`), forcing 18 separate monkeypatches across tests (`10×` on `timelapse._resolve_ffmpeg_path`, `8×` on `web._ffmpeg_path`).
  - `web/notifications.py:370-372` duplicates `web/camera.py:221-225` (`create_temp_snapshot_file()`), and `web/__init__.py:4679-4685` / `4713-4719` duplicate identical MJPEG multipart framing.
- **Impact:** API key leaks into `ffmpeg` URL argv during Apprise snapshots; non-default CLI `--port` breaks timelapse snapshots; duplicate helpers create silent drift and double test patching overhead.
- **Recommendation:** Make `web/camera.py` the single owner of `ffmpeg_path()`, `local_web_host_port()`, and header construction (derive `extra_headers` automatically from `api_key` inside `capture_camera_snapshot_to_file` instead of expecting callers to do it), and use `create_temp_snapshot_file()` in `web/notifications.py`.

### `QUAL-06`: Broad exception swallowing (`BLE001`/`S110`/`S112`) and lost exception chains (`B904`)
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** Ruff `--isolated` in hand-written runtime core reports:
  - **101 `BLE001`** (`except Exception:`): concentrated in `web/__init__.py` (33), `web/lib/service.py` (9), `web/service/pppp.py` (8), `web/service/video.py` (6), `cli/pppp.py` (5), `web/service/filament.py` (5), `web/service/filetransfer.py` (5), `web/service/history.py` (5).
  - **26 `S110`** (`try-except-pass`): `web/__init__.py` (7), `web/lib/service.py` (6), `web/service/pppp.py` (5), `filament.py` (2), `history.py` (2), `video.py` (2), `apprise_client.py` (1).
  - **1 `S112`** (`try-except-continue`): `libflagship/logincache.py:101`.
  - **12 `B904`** (`raise ...` inside `except` without `from err`/`from None`): `web/config.py:117,126,149,153,155`, `web/__init__.py:1289,1309,1360,2299`, `web/service/pppp.py:364,464`, `web/service/filament.py:60`.
  - **1 `E722`** (bare `except:`): `examples/test_print_control.py:30`.
- **Impact:** Silent `except Exception: pass` hides programming errors (`TypeError`, `AttributeError`, `KeyError`) alongside expected I/O errors during service loops and cleanup; missing `from err` strips root causes in stack traces.
- **Recommendation:** Narrow expected cleanup handlers to `(OSError, ValueError, RuntimeError)` or `contextlib.suppress(...)` (fixing 38 `SIM105` hits too), log unexpected exceptions at `DEBUG`/`WARNING` in background loops, and add `from err` / `from None` to all 12 `B904` sites.

### `QUAL-07`: Invalid `os.getenv` non-string defaults (`PLW1508`), crash-prone env parsing, and inconsistent boolean env flags
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:**
  - **17 `PLW1508`** hits passing `int`/`float`/conditional `None` defaults to `os.getenv`:
    - `cli/model.py:55,56,71,84,85,86,87,88,91` (e.g. `int(os.getenv("TIMELAPSE_INTERVAL_SEC", 30))`, `float(os.getenv("FILAMENT_QUICK_MOVE_LENGTH_MM", 40))`)
    - `web/__init__.py:1135,1138,1140,1141,1142,1144,1148` (module-import-time `int(os.getenv(...))` and `float(os.getenv(...))` with numeric defaults!)
    - `ankerctl.py:111` (`environ.get("ANKERCTL_LOG_DIR", "/logs" if os.path.isdir("/logs") else None)`)
  - **Inconsistent boolean parsing:** `web/__init__.py:5833,5839` checks `os.getenv("ANKERCTL_DEV_MODE", "false").lower() == "true"` (rejecting `1` and `yes`), whereas `cli/model.py:54,57,69,83` checks `.lower() in ("true", "1", "yes")` and `.env.example:62` accepts any truthy value for `ANKERCTL_PRINT_CONTROLS`.
- **Impact:** Setting an empty or malformed numeric env var (e.g., `FILAMENT_SWAP_HOME_READY_TEMP_C=""` from a `.env` template) raises an unhandled `ValueError` at **import time** of `web`, crashing the entire app instead of logging a warning and using the default (unlike `_env_int` at `web/__init__.py:317-333`, which handles invalid values safely). Setting `ANKERCTL_DEV_MODE=1` silently fails to enable dev mode.
- **Recommendation:** Centralize `env_bool(name, default)`, `env_int(name, default, min_val=None)`, and `env_float(name, default, min_val=None)` in `cli/util.py` (using string defaults or `None`), and adopt them uniformly across `cli/model.py`, `web/__init__.py`, and `ankerctl.py`.

### `QUAL-08`: Frontend `fetch()` duplication and HTTP/2 blank `statusText` error bug in `static/ankersrv.js`
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:**
  - `static/ankersrv.js:2342` (config login form submit):
    ```js
    flash_message(`HTTP Error ${resp.status}: ${resp.statusText}`, "danger");
    ```
    Never reads the JSON `error` field from the response body; over HTTP/2 (e.g. Caddy reverse proxy, as documented in `docs/operations/authentication-and-sessions.md:97-98`), `resp.statusText` is always `""`, displaying `"HTTP Error 401: "` with no explanation.
  - `static/ankersrv.js:5433` (`/api/settings/timelapse`), `L5509` (`/api/settings/mqtt`), `L5916` (`/api/debug/services/<name>/restart`): use `${data.error || resp.statusText}` — still renders a blank message after the colon over HTTP/2 whenever the response body is non-JSON (e.g., proxy 502/504 or Werkzeug HTML error).
  - Across all **58 `fetch()` sites**, 13 omit `resp.ok` checks or silently swallow errors, 32 hand-roll `resp.json().catch(() => ({}))`, and 10 emit ad-hoc strings.
- **Impact:** Confusing blank error banners behind HTTP/2 reverse proxies (already observed in production on the Pi) and inconsistent user feedback across tabs.
- **Recommendation:** Introduce a single `apiFetch(url, options)` helper that parses JSON safely, extracts `data.error || data.message || resp.statusText || \`HTTP ${resp.status}\``, and surfaces actionable messages (e.g., 401 session-expired guidance) across all 58 call sites.

### `QUAL-09`: Root-logger overuse (`LOG015`) breaks component logging; deprecated `log.warn` & Paho v1 callback warnings
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:**
  - **93 `LOG015`** hits across 8 runtime modules using `import logging as log` instead of `logging.getLogger(...)`: `web/lib/service.py` (35), `cli/pppp.py` (20), `cli/config.py` (18), `libflagship/ppppapi.py` (7), `libflagship/notifications/apprise_client.py` (6), `libflagship/mqttapi.py` (4), `cli/util.py` (2), `libflagship/httpapi.py` (1).
  - `cli/logfmt.py:58-64` creates dedicated component log files (`mqtt.log`, `web.log`, `history.log`, `timelapse.log`, `homeassistant.log`), but logs from `web/lib/service.py`, `cli/pppp.py`, and `libflagship/*` emit under `root` without component names, and `"pppp"` (already using `logging.getLogger("pppp")` at `web/service/pppp.py:19`) is omitted from `cli/logfmt.py:58-64`.
  - `libflagship/ppppapi.py:185` calls deprecated `log.warn(...)` (`G010`).
  - `web/service/homeassistant.py:183` uses `paho_mqtt.CallbackAPIVersion.VERSION1`, emitting **9 `DeprecationWarning`s** on every `pytest` run (`paho_mqtt==2.1.0` in `requirements.txt:1`).
- **Impact:** Harder production triage in `ANKERCTL_LOG_DIR` and the Debug Log Viewer; Paho v3 will break `CallbackAPIVersion.VERSION1`.
- **Recommendation:** Replace `import logging as log` with named `log = logging.getLogger(__name__)` (or component names `"pppp"`, `"service"`, `"apprise"`) in all 8 files, register `"pppp": "pppp.log"` in `cli/logfmt.py`, replace `log.warn` with `log.warning`, and migrate `HomeAssistantService` callbacks to `CallbackAPIVersion.VERSION2`.

### `QUAL-10`: Obsolete, conflicting, and completely unenforced linter/formatter configurations
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:**
  - Five config files exist in repo root, **none of which are invoked by `Makefile` (`L17-19`) or `.github/workflows/ci.yml` (`L56-57`)**:
    - `.pep8` (`L1-5`): configures legacy `pycodestyle` (`max_line_length = 120`, ignores `E221,E226,E231,E241,E261,E203,E741`), yet `pycodestyle` is not in `requirements-dev.txt`, and `ruff --select E501` reports 1,361 lines > 88 chars (even at 120 chars it is unchecked).
    - `.prettierrc` (`L1-8`): configures Prettier (`tabWidth: 4`, `printWidth: 120`, `jsxSingleQuote: true` — no JSX exists in repo), yet no `package.json` or Prettier workflow exists.
    - `.hintrc` (`L1-11`): configures Microsoft Webhint (`axe/aria`), never installed or run in CI.
    - `.editorconfig` (`L1-2`): only sets `insert_final_newline = true` (omits `indent_style`, `indent_size`, `end_of_line`).
    - `pyproject.toml` (`L1-10`): has `[project]` and `[tool.pytest.ini_options]` only; zero `[tool.ruff]` configuration. Note also `requirements-dev.txt:2` pins `pytest==9.1.1` while `.github/workflows/ci.yml:54` hardcodes `pytest==8.4.2` (version drift between dev and CI!).
- **Impact:** Bugs caught trivially by static analysis (like `QUAL-01` `F821`, `QUAL-07` `PLW1508`, unused imports/variables, and JS syntax errors) slip into `main` unnoticed, and stale config files mislead contributors about active standards.
- **Recommendation:** Add a `[tool.ruff]` section to `pyproject.toml` (excluding generated `libflagship/{pppp,mqtt,amtypes}.py` and `transwarp/`), add a fast `ruff check` + `node --check static/ankersrv.js` step to `Makefile` (`check`) and `.github/workflows/ci.yml`, remove obsolete `.pep8`/`.hintrc` (or document/enforce them), and align `pytest` versions between `requirements-dev.txt` and `ci.yml`.

### `QUAL-11`: Test suite maintainability hazards (15 skipped security stubs, tautological SQLi mock, 12× module reloads, slow sleeps, `.tmp/` pollution)
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:**
  1. **15 skipped security placeholders + 1 tautological mock test:** `tests/test_security_validation.py:22-23` defines `_pending_security_coverage(reason)` calling `pytest.skip(...)`, accounting for **all 15 skipped tests** in pytest output (`timelapse_filename_path_traversal`, XSS escaping, oversized upload, upload rate, filament name/temp bounds, MQTT/GCode injection, CSRF, rate limiting, env metacharacters, file permissions, timelapse cleanup). Worse, `TestSQLInjectionProtection.test_filament_profile_name_sql_injection` (`tests/test_security_validation.py:109-131`) mocks `FilamentStore` with `Mock()`, sets `return_value`, calls the mock, and asserts the mock returned its own `return_value` — **it never touches `FilamentStore` or SQLite**, giving false confidence.
  2. **12 `importlib.reload(web_module)` cycles:** `tests/test_websockets_and_debug.py` (10×: `L560,620,638,656,664,690,699,732,742,768`) and `tests/test_security_validation.py` (2×: `L167,188`) reload the entire 6,182-line `web` module and manually restore `web_module.app = original_app` because debug routes are bound at import time.
  3. **Heavy private-internal coupling:** 195 `monkeypatch`/`mock.patch` calls on `web`/`app` (47 targeting 22 unique `web._*` privates) + 36 direct `web._*` references across 31 private symbols.
  4. **Duplicated test scaffolding:** `tests/conftest.py` is only 10 LOC; `FakeConfigManager` is duplicated in **14 test files** and `_install_*_state`/`_restore_*_state` in **6 test files**.
  5. **Wall-clock sleeps dominate runtime:** `pytest --durations=20` runs 525 tests in **23.24s**, of which just **2 tests take 12.62s (54.3%)**:
     - `tests/test_printer_media_history_api.py:1238` `test_snapshot_route_reports_expected_error_paths` — **8.46s** (36.4% of suite!) because `monkeypatch.setattr("web._video_has_recent_frame", lambda vq: False)` causes `_prewarm_video_service(timeout=8.0)` (`web/__init__.py:4599-4623`) to sleep a real 8.0s.
     - `tests/test_timelapse_service.py` `test_await_video_frame_requests_recovery_when_frames_go_stale` — **4.16s** (17.9% of suite).
  6. **Repo-local `.tmp/` mutation:** `tests/test_camera_helpers.py:23-25` writes `Path(".tmp") / "camera_helper_rtsp_fallback.jpg"` inside the repo checkout instead of using pytest's `tmp_path` fixture.
- **Impact:** Fragile refactors, false security-coverage signal, slow TDD feedback loop, and potential dirty working trees if a test aborts mid-run.
- **Recommendation:** Replace `test_filament_profile_name_sql_injection`'s mock with a real `FilamentStore(tmp_path / "f.db")`; convert the 15 skipped tests either into real tests for implemented controls (timelapse traversal, upload limit, temp bounds, upload rate) or tracked issues for unimplemented features (CSRF/rate-limiting); move `FakeConfigManager` and app-state fixtures into `tests/conftest.py`; switch `test_camera_helpers.py` to `tmp_path`; patch `_prewarm_video_service` / `time.sleep` in the 2 slow tests to cut suite runtime below ~10s.

### `QUAL-12`: Near-zero type annotation coverage and fragile `v.type == ...` dataclass introspection (`E721`)
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:**
  - AST measurement (Section 5.2): across 971 hand-written runtime functions/methods, only **9 (0.9%)** are fully annotated, **11 (1.1%)** have return annotations, and **43/1,267 (3.4%)** parameters are annotated. `ankerctl.py` and `libflagship/` (hand-written) are at **0.0%**.
  - `cli/model.py:141,153` (`E721` ×2): `if v.type == bytes` / `elif v.type == datetime` compares `Field.type` directly with `==`. Because `from __future__ import annotations` is absent, `v.type` is currently a class object; adding future annotations (or PEP 649 stringification) would silently convert `v.type` to `"bytes"` / `"datetime"` and break `Config` JSON serialization.
- **Impact:** Static type checkers (`mypy`/`pyright`) cannot catch interface drift across the protocol -> service -> web boundaries, and `Serialize` in `cli/model.py` is brittle against standard modern typing imports.
- **Recommendation:** Replace `v.type == bytes` in `cli/model.py:141-156` with `typing.get_type_hints(cls)` + `is` checks; adopt incremental type annotations starting on `libflagship/` public APIs, `cli/model.py`, and newly extracted `web/` modules during Blueprint decomposition.

### `QUAL-13`: File-descriptor hygiene (`SIM115`), mutable class defaults (`RUF012`), and dead code (`F841`/`F401`)
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:**
  - **`SIM115` (6 runtime core hits):**
    - `libflagship/pktdump.py:16`: `PacketWriter.open()` opens a file handle and provides **no `close()` or `__enter__`/`__exit__` method** — handles remain open until GC.
    - `libflagship/notifications/apprise_client.py:266,277,286`: manually tracks `file_handles` list instead of `contextlib.ExitStack()`.
    - `web/camera.py:222` & `web/notifications.py:370`: `NamedTemporaryFile(delete=False)` without `with` block (minor, closed 2 lines later, though `with tempfile.NamedTemporaryFile(...) as f:` is safer if an exception occurs).
  - **`RUF012` (2 runtime core hits):** mutable dict class attributes `AnkerHTTPApi.hosts` (`libflagship/httpapi.py:77`) and `_ConsoleLogFormatter._MARKS` (`web/__init__.py:128`); should be `MappingProxyType` or annotated `ClassVar`.
  - **Dead variables (`F841`) & unused imports (`F401`):**
    - `web/__init__.py:2663`: `stale_probe_success = probe_result is True and not probe_success_fresh` is computed every loop iteration in `pppp_state` and never read.
    - `libflagship/ppppapi.py:440`: `pkt = PktSessionReady(...)` constructs a full packet object on `REPORT_SESSION_READY` right above a commented-out `# self.send(pkt)` (`L452`).
    - `libflagship/ppppapi.py:579`: unpacked `aabb` unused (`RUF059`).
    - 13 unused imports (`F401`) in hand-written runtime core (`ankerctl.py` 4, `web/__init__.py` 2, `web/service/video.py` 2, plus 5 across `cli/` & `web/`).
- **Impact:** Minor FD leaks on PPPP packet dumps, wasted allocations in hot loops, and dead code clutter.
- **Recommendation:** Add context-manager/`close()` support to `PacketWriter`, use `contextlib.ExitStack` in `AppriseClient._post_with_attachments`, remove `stale_probe_success` and dead `PktSessionReady` construction, and run `ruff check --fix` for safe `F401`/`I001` cleanups.

### `QUAL-14`: Mixed German/English documentation, config comments, and duplicated roadmap files
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:**
  - `.env.example` (`L7-160`): **31 lines in German** (`PFLICHT`, `EMPFOHLEN`, `Maximale Upload-Größe`, `Ereignis-Schalter`, `rotes Käfer-Icon`) mixed with English at `L4-5` and `L163-167`.
  - `CODE_REVIEW_REPORT.md` (176 lines, root): written entirely in German (dated 2026-06-11, references pre-fix commit `64b8b2b` where several items like H1/H3/M1/M3/L5 have already been fixed, making it stale as a live status doc).
  - `documentation/SECURITY_AUDIT.md`, `documentation/SECURITY_IMPLEMENTATION_PLAN.md`, `documentation/PROGRESS.md`: written in German.
  - `IMPLEMENTATION_PLAN.md:26`: German heading `## Phase 4 — Temperatur-Grafik` inside an otherwise English file.
  - Duplicate progress docs: `PROGRESS.md` (root, English, 2026-02-18) vs `documentation/PROGRESS.md` (German Docker notes).
- **Impact:** Confuses international contributors and operators configuring `.env`; stale root `CODE_REVIEW_REPORT.md` lists already-fixed bugs as open.
- **Recommendation:** Translate `.env.example` comments to English (the repository's primary language), archive or delete superseded review/roadmap artifacts (`CODE_REVIEW_REPORT.md`, `IMPLEMENTATION_PLAN.md`, `PROGRESS.md`) under `docs/history/` with clear historical headers.

### `QUAL-15`: Tracked binary/temp artifacts in git and pervasive `E402` out-of-order imports
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:**
  - `ankernet_probe.obj` (repo root): **988,163-byte (966 KB) unstripped x86-64 Windows COFF object file** (`3627 sections, 12202 symbols`, built 2026-04-08) tracked in git.
  - `.tmp/tmp*.jpg`: **8 temporary JPEG artifacts** tracked in git from upstream commit `ac58fb15` (`.gitignore:47-48` acknowledges them).
  - **73 `E402`** (`module-import-not-at-top-of-file`) violations in hand-written runtime core: `web/__init__.py` (26 — imports split around `L255-284` after 250 lines of logging classes), `ankerctl.py` (19), `web/notifications.py` (6), `web/service/mqtt.py` (6), `web/service/timelapse.py` (5), `cli/mqtt.py` (4), `web/service/video.py` (4), `web/service/filetransfer.py` (2).
- **Impact:** Repository bloat from a stray Windows build `.obj`; split imports obscure module dependencies and circular-import boundaries.
- **Recommendation:** `git rm` `ankernet_probe.obj` and the 8 tracked `.tmp/tmp*.jpg` files (add `*.obj` to `.gitignore`), and move top-level imports to module headers (which resolves naturally during `web/__init__.py` decomposition).

### `QUAL-16`: Generated `libflagship/` protocol modules emit 229 classic Ruff diagnostics via `import *`
- **Severity:** Info | **Status:** `CONFIRMED`
- **Evidence:** `ruff check --isolated --select E4,E7,E9,F libflagship/pppp.py libflagship/mqtt.py libflagship/amtypes.py` reports **229 errors**: `224 F405` (`undefined-local-with-import-star-usage`), `2 F403` (`from ... import *`), `3 F401` (`unused-import`), plus `16 PLR2044` (empty `#` comments) and `2 B904` in extended checks.
- **Impact:** Running any unconfigured linter over the repo produces 65% noise from transwarp-generated code, discouraging developers from running lint checks locally.
- **Recommendation:** Explicitly exclude `libflagship/pppp.py`, `libflagship/mqtt.py`, `libflagship/amtypes.py`, and `transwarp/` in `[tool.ruff]` (`pyproject.toml`), and optionally update `templates/python/` so generated files use explicit imports and omit empty `#` comment lines on the next `make update`.

---

## 7. Limitations

1. **JavaScript static analysis:** No JS AST linter (`eslint`, `biome`, `oxlint`) was installed in the audit toolchain; `static/ankersrv.js` metrics (function spans, nesting depth, `fetch()` error-handling classification) were measured via Python regex/brace scanning rather than a full JS parser, so complex multiline object literals or strings containing braces could slightly shift individual function span estimates by a few lines.
2. **Type checking:** Neither `mypy` nor `pyright` was executed because runtime type-annotation coverage is 0.9% and no type-checker config exists; AST inspection was used instead to measure exact annotation coverage.
3. **Submodule & examples:** `transwarp/` is an external git submodule and was excluded from hand-written runtime core counts; `examples/` scripts were audited in full-repo Ruff runs (`E722`, `W605`, `F401`) but excluded from Radon/typing core metrics.
4. **No runtime profiling:** Performance/concurrency behavior under live printer traffic was not benchmarked in this viewpoint (covered by runtime/concurrency viewpoints); `pytest --durations=20` reflects unit-test execution time only.
