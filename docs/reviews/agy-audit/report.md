# Multi-Viewpoint Technical Audit: `doublegate/ankermake-m5-protocol` (`ankerctl`)

- **Audit Date:** 2026-11-28
- **Repository:** `doublegate/ankermake-m5-protocol` (fork of `Django1982/ankermake-m5-protocol`, descended from `Ankermgmt/ankermake-m5-protocol`)
- **Commit Audited:** `2d176d6f8fd99fe448cf745c53fee084c4bcfaf3` (`2d176d6` — `fix(web): bind browser sessions to the API key in force`)
- **Scope:** Read-only code audit, local offline reproductions, static/dependency/secret analysis, empirical performance profiling, operational review, ecosystem comparison, and independent adversarial refutation pass. Zero repository files were modified; zero live printers, cloud services, MQTT brokers, or LAN/Tailscale hosts were contacted.
- **Target Production Deployment Profile:** Raspberry Pi 3B (Broadcom BCM2837, quad-core ARM Cortex-A53 @ 1.2 GHz, `armv7l` 32-bit, **1 GB RAM**, microSD storage, Raspbian 12 Bookworm, Python 3.11.2, `systemd` unit `ankerctl.service`), bound to `127.0.0.1:4470`, behind Caddy HTTPS on Tailscale (`https://<pi-host>.<tailnet>.ts.net`) with HTTP `basic_auth` exempting `/api/version` and `/api/files/local` for OrcaSlicer `X-Api-Key` access, and `ANKERCTL_API_KEY` configured in `/etc/ankerctl.env` (per `docs/operations/authentication-and-sessions.md` and `docs/operations/caddy-and-slicer-access.md`).

---

## Audit Environment & Methodology

### Host & Tool Versions

| Component | Version / Specification |
|---|---|
| Audit Host OS / Kernel | Linux `7.3.6-3-cachyos` (`x86_64`) |
| Audit Host Hardware | Intel Core i9-10850K @ 3.60 GHz (10C/20T), 62 GiB DDR4 RAM |
| Python Runtime (Isolated Venv) | CPython `3.11.15` (`Flask 3.1.3`, `Werkzeug 3.1.9`, `flask-sock 0.7.0`, `paho-mqtt 2.1.0`, `pycryptodomex 3.23.0`, `requests 2.34.2`, `transwarp 0.12.0`) |
| Test & Coverage | `pytest 9.1.1`, `pytest-cov 7.1.0`, `coverage 7.17.5` |
| Static Analysis & Complexity | `ruff 0.17.6`, `radon 6.0.1`, `shellcheck 0.11.0`, `semgrep 1.187.0`, `bandit 1.9.4` |
| Dependency & Secret Scanners | `osv-scanner 2.7.1`, `pip-audit 2.10.1`, `gitleaks 8.30.1` |
| Benchmarking & Profiling | `hyperfine 2.0.0`, `pyinstrument 5.1.4`, stdlib `tracemalloc`, `/proc/self/status` |
| Supporting Utilities | `git 2.56.1`, `gh 2.106.0`, `ffmpeg n9.1`, `sqlite3 3.50.4`, `openssl`, `uv 0.13.10` |

### Multi-Agent Audit Method

Work was partitioned across **7 parallel specialist subagents** (one per viewpoint, each writing isolated scratch caches and reports under `$SCRATCH` while keeping the worktree strictly read-only via `PYTHONDONTWRITEBYTECODE=1` and redirected cache paths), followed by cross-viewpoint synthesis and an **8th independent Adversarial Refutation subagent** tasked with attempting to disprove, downgrade, or narrow every Critical and High finding:

| Agent Role | Viewpoint | Prefix | Primary Commands / Techniques Executed |
|---|---|---|---|
| Architecture & Completeness Auditor | Viewpoint 1 | `ARCH-` | AST import-graph scan, `pytest --cov=ankerctl --cov=cli --cov=libflagship --cov=web`, isolated scratch `transwarp -f -d`, `git grep` TODO/dead-code/env audit |
| Correctness & Concurrency Auditor | Viewpoint 2 | `BUG-` | 5 consecutive `pytest -rs` runs, line-by-line `CODE_REVIEW_REPORT.md` delta check, 15+ local offline repro scripts (UDP socket stealing, SQLite races, thread deadlocks, protocol fuzzing) |
| Adversarial Security Auditor | Viewpoint 3 | `SEC-` | Programmatic 93-route `app.url_map` enumeration + unauthenticated `test_client()` probes, `osv-scanner`, `pip-audit`, `bandit`, `semgrep`, `gitleaks --no-git`, `shellcheck`, manual JS/SSRF/XSS/Caddy/PSL review |
| Performance & Profiling Engineer | Viewpoint 4 | `PERF-` | `python -X importtime`, `hyperfine`, zero-`tracemalloc` & `tracemalloc` RSS/upload benchmarks, `pyinstrument` CPU profiles, PPPP/MQTT/GCode/SQLite `EXPLAIN QUERY PLAN` & loopback 1,500 pkt/s benchmarks |
| Code Quality & Maintainability Auditor | Viewpoint 5 | `QUAL-` | `ruff check --isolated --statistics` (default, classic `E4,E7,E9,F`, extended `B,C90,SIM,PIE,PERF`), `radon cc/mi/raw`, AST Blueprint/monkeypatch/typing scanners, `pytest --durations=20` |
| Operations & Deployment Auditor | Viewpoint 6 | `OPS-` | Packaging/Docker/HA/CI/PyInstaller inspection, 62-env-var AST reconciliation, `openssl x509` cert audit, sandbox repros for SQLite `OperationalError` deletion, log redaction, config wipes, env crashes |
| Feature & Ecosystem Researcher | Viewpoint 7 | `FEAT-` | Read-only `git log` vs local remotes (`django/*`, `upstream/*`), read-only `gh api` queries on `Django1982`/`Ankermgmt`/`anselor`/`doublegate`, OctoPrint & Moonraker slicer API gap analysis |
| Independent Adversarial Reviewer | Refutation Pass | — | Independent code/source checks (`werkzeug/serving.py:343-368`, `/usr/share/publicsuffix/public_suffix_list.dat:15936-15937`, modern `ffmpeg` protocol tests, loopback slowloris test, repo-wide caller audits) on all 42 Critical/High findings |

---

## Executive Summary: Top 10 Findings (Ranked by Severity x Likelihood)

1. **[Critical] GCode upload `O(N^2)` `split_chunks()` + 6.89x RAM blowup causes multi-minute stalls and Pi 3B OOM-kills** — A 50 MiB upload copies ~40 GiB of RAM (`14.33 s` on i9 -> ~40–80+ s on Pi 3B) and spikes RSS to `400.80 MiB`, OOM-killing a 1 GB Pi 3B far below `UPLOAD_MAX_MB=512` ([Viewpoint 2 — `BUG-02`](#viewpoint-2-correctness-and-bugs), [Viewpoint 4 — `PERF-01`/`PERF-02`](#viewpoint-4-performance-and-profiling), [Viewpoint 6 — `OPS-02`](#viewpoint-6-operations-and-deployment)).
2. **[Critical] Silent SQLite database deletion on non-corruption `OperationalError` without backup** — `PrintHistory._init_db()` and `FilamentStore._init_db()` catch `sqlite3.DatabaseError` (parent of `OperationalError`) and call `os.unlink()` on valid `history.db`/`filament.db` on transient lock, read-only, or disk-full faults ([Viewpoint 6 — `OPS-01`](#viewpoint-6-operations-and-deployment)).
3. **[Critical] Fixed UDP `:32108` (`SO_REUSEADDR=1`) silently steals 100% of PPPP packets across sockets** — Linux permits duplicate binds on `0.0.0.0:32108` without `EADDRINUSE` and delivers 10/10 unicast packets to the newer socket while `recv()` overwrites `self.addr`, breaking multi-printer PPPP and LAN Search/debug tests during streaming ([Viewpoint 2 — `BUG-01`](#viewpoint-2-correctness-and-bugs)).
4. **[High] Stored & reflected DOM XSS with plaintext API-key escalation** — Unvalidated `filament_diameter` in `tr.innerHTML`, quote-unsafe `escapeHtml()`, arbitrary proxied thumbnail `Content-Type`, `'unsafe-inline'` CSP, and plaintext `ANKERCTL_API_KEY` echo on `GET /api/settings/camera` ([Viewpoint 3 — `SEC-01`](#viewpoint-3-security-adversarial)).
5. **[High] Same-site CSRF & CSWSH across Tailscale siblings (`*.<tailnet>.ts.net`)** — Public Suffix List contains `ts.net` (not `*.ts.net`), so sibling tailnet hosts attach the 365-day `SameSite=Strict` cookie to Caddy-exempt `POST /api/files/local` (physical print start) and all 5 `Origin`-unchecked `/ws/*` sockets ([Viewpoint 3 — `SEC-02`](#viewpoint-3-security-adversarial)).
6. **[High] Plaintext `ANKERCTL_API_KEY`, `APPRISE_KEY`, and `user_id` leaked into logs, `/api/console/logs`, and `ffmpeg` argv** — Werkzeug writes `?apikey=` verbatim into `journalctl`, `ankerctl.log`, and browser `/api/console/logs` (defeating Caddy redaction), while `AppriseNotifier` puts `?apikey=` on `ffmpeg` argv ([Viewpoint 6 — `OPS-04`](#viewpoint-6-operations-and-deployment), [Viewpoint 3 — `SEC-08`](#viewpoint-3-security-adversarial)).
7. **[High] Unbounded SD-card growth and `GET /api/snapshot` evicting archived timelapses on HA polls** — Six unrotated double-written logs, uncapped `gcode_archive/` (10–25 GB), retained raw timelapse JPGs, and `GET /api/snapshot` wiping all 10 archived timelapse collections in ~100 s of Home Assistant polling ([Viewpoint 6 — `OPS-06`/`OPS-07`](#viewpoint-6-operations-and-deployment)).
8. **[High] PPPP `send()`/`recv()` unconditional debug re-parsing saturates ~85–100% of one Pi 3B core at 720p video** — Every outgoing UDP packet is re-parsed via `Message.parse()` and formatted via `str(msg)` even at `WARNING` level (`10.3x` slower `send()`, `2.6x` slower `recv()`, 8-channel poll per packet) ([Viewpoint 4 — `PERF-03`](#viewpoint-4-performance-and-profiling)).
9. **[High] Config re-login wipes user settings (`all_metal_hotend`, HA, timelapse, camera), `Config > Env` shadows `.env`/HA edits, and `ExitOnExceptionHandler` breaks corrupt-config recovery** — Re-authenticating resets 5/7 preference groups, `default.json` silently ignores `.env`/HA changes, and `log.critical()` raises `SystemExit(127)` before corrupt-config rename or inside Flask threads ([Viewpoint 2 — `BUG-09`/`BUG-10`](#viewpoint-2-correctness-and-bugs), [Viewpoint 6 — `OPS-08`/`OPS-09`/`OPS-10`](#viewpoint-6-operations-and-deployment)).
10. **[High] Service deadlocks, MQTT 90 s disconnect blindness, missing `SIGTERM`, and filament-swap missing cooldown** — Residual 12 s timelapse `H1` deadlock, 120 s sync `ffmpeg` under `_state_lock`, permanent PPPP `api.stop()` and HA `stop()` AB/BA deadlocks, missing `M104 S0` cooldown on swap timeout, and ungraceful systemd `SIGTERM` teardown ([Viewpoint 2 — `BUG-03`/`BUG-04`/`BUG-07`/`BUG-08`/`BUG-12`/`BUG-14`](#viewpoint-2-correctness-and-bugs), [Viewpoint 6 — `OPS-03`](#viewpoint-6-operations-and-deployment)).

---

## Severity Summary Table (Post-Adversarial Review Calibration)

All counts below reflect **calibrated severities after the Adversarial Refutation Pass** (Appendix C records all 17 severity downgrades, 1 severity upgrade for cross-viewpoint parity, and 3 refuted factual sub-claims).

| Viewpoint | Critical | High | Medium | Low | Info | Total | Cross-Viewpoint Overlap Notes |
|---|---:|---:|---:|---:|---:|---:|---|
| **1. Architecture & Completeness (`ARCH-`)** | 0 | 1 | 8 | 1 | 1 | **11** | `ARCH-04` overlaps `OPS-12`/`OPS-13`; `ARCH-03` aligns with `QUAL-02` |
| **2. Correctness & Bugs (`BUG-`)** | 2 | 11 | 10 | 1 | 0 | **24** | `BUG-02` overlaps `PERF-01`/`PERF-02`/`OPS-02`; `BUG-09`/`10` overlap `OPS-08`/`09` |
| **3. Security — Adversarial (`SEC-`)** | 0 | 7 | 8 | 2 | 1 | **18** | `SEC-01` Crit->High; `SEC-08` unified to High with `OPS-04`; `SEC-07` High->Med |
| **4. Performance & Profiling (`PERF-`)** | 2 | 1 | 8 | 3 | 0 | **14** | `PERF-01`/`PERF-02` overlap `BUG-02`/`OPS-02`; `PERF-04`/`06`/`07` High->Med; `PERF-05` High->Low |
| **5. Code Quality & Maintainability (`QUAL-`)** | 0 | 0 | 10 | 5 | 1 | **16** | `QUAL-01` High->Low (`BUG-24`); `QUAL-02`/`03`/`04` High->Med |
| **6. Operations & Deployment (`OPS-`)** | 2 | 8 | 10 | 3 | 1 | **24** | `OPS-02` overlaps `BUG-02`/`PERF-01`/`02`; `OPS-03` Crit->High; `OPS-05`/`11` High->Med |
| **7. Feature Enhancements (`FEAT-`)** | 0 | 0 | 0 | 0 | 15* | **15** | *Prioritized feature proposals (6 High, 7 Medium, 2 Low priority; not defect counts) |
| **Total (Per-Viewpoint Entries)** | **6** | **28** | **54** | **15** | **19** | **122** | **Unique Critical root causes: 3** (`BUG-02`/`PERF-01`/`02`/`OPS-02`, `OPS-01`, `BUG-01`); **Unique High root causes: 23** |

---

## Viewpoint 1: Architecture and Completeness

`ankerctl` maintains a clean **one-way top-level package hierarchy** (`ankerctl.py` -> `cli/` & `web/` -> `libflagship/`) with **zero upward package imports** across all 42 production Python modules. However, rapid feature accretion has created broken protocol codegen (`transwarp`), intra-`web` circular imports driven by two large monoliths (`web/__init__.py` 6,182 LOC and `static/ankersrv.js` 7,226 LOC), four Flask handlers that bypass the service layer for direct MQTT I/O, broken fork release/Docker/HA packaging, and 74% overall statement coverage with deep gaps in core protocol and notification modules.

### 1.1 Module Map & Repository Inventory

Tracked repository totals (`git ls-files`): **230 files**, **66,154 text LOC** (93 Python files total; 42 production Python modules totaling 22,042 LOC).

| Directory / Group | Files | Text LOC | Primary Responsibility |
|---|---:|---:|---|
| `(root)` | 31 | 3,635 | CLI entry point (`ankerctl.py`, 819 LOC), Docker/Compose, `Makefile`, manifests, docs, stray `ankernet_probe.obj` (988 KB) |
| `cli/` | 9 | 1,873 | Config persistence (`config.py`), dataclasses & hotend bounds (`model.py`), MQTT/PPPP CLI wrappers, Rich/file logging (`logfmt.py`), Click/GCode helpers (`util.py`) |
| `libflagship/` | 13 | 3,496 | Binary protocol layer: generated wire codecs (`amtypes.py`, `mqtt.py`, `pppp.py`), `ppppapi.py` (`Wire` via `bytearray`+`Condition`, `Channel`, `AnkerPPPPApi`/`AsyncApi`), `mqttapi.py`, `httpapi.py`, `megajank.py`, `logincache.py`, `seccode.py`, `cyclic.py`, `pktdump.py` |
| `libflagship/notifications/` | 3 | 372 | External Apprise API HTTP client (`apprise_client.py`) and event constants (`events.py`) |
| `web/` | 7 | 7,474 | Flask app & 92 routes (`web/__init__.py`, 6,182 LOC), camera/ffmpeg helpers (`camera.py`, 508 LOC), config import (`config.py`), Apprise notifier (`notifications.py`, 413 LOC), platform/timelapse helpers |
| `web/lib/` | 1 | 644 | Threaded `Service` lifecycle base class (`RunState`, `Holdoff`, `ServiceRestartSignal`) and ref-counted `ServiceManager` |
| `web/service/` | 8 | 7,364 | Workers (`mqtt.py` 2,111 LOC, `timelapse.py` 1,581 LOC, `video.py` 812 LOC, `homeassistant.py` 717 LOC, `pppp.py` 548 LOC, `filetransfer.py` 196 LOC) + SQLite stores (`history.py` 860 LOC, `filament.py` 539 LOC) |
| `static/` + `static/tabs/` | 17 | 10,899 | Frontend SPA (`ankersrv.js` 7,226 LOC, `ankersrv.css` 271 LOC), Jinja layouts & 9 tab templates (`setup.html` 1,025 LOC, `home.html` 514 LOC, etc.), unused `libflagship.js` & `i18n/en_EN.json` |
| `static/vendor/` + `static/img/` | 20 | 315 | Vendored Bootstrap 5.3.0-alpha3, Bootstrap Icons 1.10.5, Cash.js, Chart.js 4.4.4, jMuxer, SVG/PNG assets (~2.09 MB) |
| `specification/` + `templates/` | 8 | 1,298 | Transwarp `.stf` specs (`mqtt.stf`, `pppp.stf`) and Mako Python/JS codegen templates |
| `tests/` | 31 | 14,489 | Pytest suite (`conftest.py` + 30 `test_*.py` modules; 540 collected tests) |
| `examples/`, `documentation/`, `docs/`, `ankerctl-plugin/`, `.github/`, `hassio-addon/`, `offline/`, `packaging/`, `ssl/`, `.tmp/` | 82 | 14,195 | Protocol examples + stray Windows `.exe`/`.exp`/`.lib`, guides, modular agent docs, CI/release workflows, HA add-on, offline Mosquitto, PyInstaller spec, bundled MQTT cert, 8 scratch `.tmp/*.jpg` files |

### 1.2 Dependency Direction & Layering Verification

AST import analysis across all 42 production Python modules confirmed:
- **Top-level layering (`ankerctl` -> `cli` & `web` -> `libflagship`): PASS (0 violations).** `libflagship/*` never imports `cli`, `web`, or `ankerctl`; `cli/*` never imports `web` or `ankerctl`.
- **Intra-`web` dependency graph: FAIL (7 circular import cycles, 24 lazy inside-function imports).** `web` imports `web.notifications` and `web.service.*`, while `web.notifications`, `filetransfer`, `pppp`, `mqtt`, `homeassistant`, `timelapse`, and `video` import back into `web` for the global `app` singleton, `app.svc`, `app.config`, and helpers (`_ffmpeg_path`, `_pppp_service_name`, `_ha_web_urls`).
- **Service-layer I/O invariant: FAIL.** Four helpers in `web/__init__.py` open direct synchronous `cli.mqtt.mqtt_open()` connections in Flask request threads (`ARCH-02`).

### 1.3 Specification vs Generated Code (`transwarp`) Drift

- `git submodule status` shows `-2393480cd91e4c324c924267bb86fe95b4686beb transwarp` (uninitialized).
- Running the installed `transwarp 0.12.0` fails immediately with `ModuleNotFoundError: No module named 'mako'`, and after providing `mako` fails with `ModuleNotFoundError: No module named 'lxml'` (imported unconditionally by `transwarp/cmdline/__init__.py:13`). Neither package is in `requirements-dev.txt`.
- Because `transwarp/cmdline/differ.py:21` passes `touch_if_identical=True` (modifying file mtimes even on `-d`), all diff tests were run in an isolated scratch copy (`$SCRATCH/vp1/tw_check/`).
- Verbatim `transwarp -f -d` **crashes** on `specification/pppp.stf:181-182` with `ValueError: invalid literal for int() with base 0: '0x6a4  # alias for ...'` (inline `#` comments added in `ca95fac` are illegal in `.stf`).
- After stripping only those two inline comments in scratch, `transwarp -f -d` confirms:
  - `libflagship/amtypes.py` and `static/libflagship.js`: unchanged.
  - `libflagship/mqtt.py:85`: comment drift (`m5` M5/M5C note from `a1ddde0`).
  - `libflagship/pppp.py:333-339`: **functional drift** — commit `ca95fac` hand-edited `_Duid.from_string()` validation directly in generated `libflagship/pppp.py` without updating `templates/python/pppp.py.tpl`, so the next `make update` silently erases that input validation.

### 1.4 TODO / FIXME / HACK / XXX Inventory

`git grep -ni -I -E '(TODO|FIXME|HACK|XXX)'` (excluding `static/vendor/`, `LICENSE`, and binaries) found **0** `TODO`/`FIXME`/`HACK` comments across all source files and **2** non-actionable `XXX` placeholder enum examples in `ankerctl-plugin/skills/protocol-dev/SKILL.md:48,53`. Deferred work is instead tracked via 15 unconditional `_pending_security_coverage(...)` skip calls in `tests/test_security_validation.py`.

### 1.5 Per-Module Test Coverage Summary

Executed read-only: `PYTHONDONTWRITEBYTECODE=1 COVERAGE_FILE="$SCRATCH/vp1/.coverage" PYTHONPATH="$SCRATCH/pytools" "$PY" -m pytest -q -o cache_dir="$SCRATCH/vp1/pytest_cache" --cov=ankerctl --cov=cli --cov=libflagship --cov=web --cov-report=term-missing` -> **525 passed, 15 skipped, 9 warnings, 74% total statement coverage** (9,970 / 13,489 statements; 3,519 missed).

| Module | Stmts | Miss | Cover | Key Uncovered / Highest-Risk Paths |
|---|---:|---:|---:|---|
| `libflagship/mqttapi.py` | 147 | 112 | **24%** | Entire `AnkerMQTTBaseClient` lifecycle (`login`, TLS setup, `connect`, `_on_message` decode, `command`/`query`/`await_response`) |
| `libflagship/cyclic.py` | 75 | 41 | **45%** | Embedded `TestCyclic(unittest.TestCase)` (L89–134) never executed by pytest |
| `web/notifications.py` | 329 | 174 | **47%** | `_capture_live_snapshot` light toggle/ffmpeg path (L106–204), preview fallback (L213–324) |
| `libflagship/notifications/apprise_client.py` | 262 | 135 | **48%** | Multipart attachment upload & HTTP retry/error handling (L216–335) |
| `web/service/pppp.py` | 313 | 136 | **57%** | `worker_start` LAN/WAN fallback (L268–377), `_resync_xzyh`/`_recv_aabb`/`worker_run` DRW loops |
| `libflagship/pktdump.py` | 19 | 8 | **58%** | Binary `--pppp-dump` serialization |
| `web/service/video.py` | 541 | 226 | **58%** | `_live_auth_data`, `_ensure_pppp_ready`, `_recycle_pppp_in_place`, frame pump error loops |
| `cli/pppp.py` | 240 | 97 | **60%** | `pppp_send_file` rate-limit/error paths, `pppp_capture_video` |
| `cli/config.py` | 199 | 72 | **64%** | LevelDB slicer auto-detect & token prefix recovery, config migration error paths |
| `libflagship/ppppapi.py` | 392 | 141 | **64%** | `AnkerPPPPBaseApi.run`/`process` state machine, sync `recv_xzyh`/`aabb_request`, socket config errors |
| `cli/mqtt.py` | 87 | 30 | **66%** | `mqtt_open`, `mqtt_gcode_dump`, `mqtt_command`, unused `mqtt_query` |
| `ankerctl.py` | 467 | 147 | **69%** | Interactive `mqtt gcode`, `pppp print-file`, `config show`, `config login` error branches |
| `web/__init__.py` | 3,740 | 978 | **74%** | Filament swap error paths, direct MQTT helpers, upload/camera edge cases, debug routes |
| `web/platform.py` | 46 | 12 | **74%** | Windows/macOS launcher helpers |
| `web/service/timelapse.py` | 1,043 | 264 | **75%** | Video/light orchestration, ffmpeg assembly error cleanup, orphan recovery edge cases |
| `web/camera.py` / `homeassistant.py` / `timelapse_settings.py` / `countrycodes.py` | 719 | 156 | **78%** | External MJPEG/RTSP recovery, HA REST camera registration errors |
| `web/service/mqtt.py` | 1,384 | 293 | **79%** | `worker_start` connect/backoff, Z-offset wait timeouts, debug `simulate_event` |
| `web/lib/service.py` | 476 | 94 | **80%** | Crash/restart/shutdown race paths |
| `libflagship/megajank.py` / `web/service/filetransfer.py` | 244 | 47 | **81%** | ECDH helper branches, upload abort/session release failures |
| `web/service/filament.py` / `libflagship/pppp.py` | 1,077 | 182 | **83%** | Corruption recreation, rare packet codecs |
| `web/service/history.py` / `libflagship/httpapi.py` | 622 | 91 | **85%** | Corruption recreate, migration steps, secondary HTTP APIs |
| Remaining 15 modules (`cli/util.py`, `logincache.py`, `model.py`, `amtypes.py`, `mqtt.py`, `web/config.py`, `seccode.py`, etc.) | 1,107 | 87 | **92%** | Minor error branches (7 modules at 100%) |
| **TOTAL** | **13,489** | **3,519** | **74%** | **525 passed, 15 skipped (all security stubs), 9 warnings** |

### 1.6 Detailed Findings (`ARCH-01` through `ARCH-11`)

#### ARCH-01: Broken `transwarp` Codegen Pipeline and Hand-Edited Generated Code Drift
- **Severity:** Medium *(downgraded from High in adversarial review — dev-only, zero runtime impact)* | **Status:** `CONFIRMED`
- **Evidence:** `specification/pppp.stf:181-182` inline `#` comments crash `transwarp` (`ValueError: invalid literal for int() with base 0`); `requirements-dev.txt:4` omits `mako` and `lxml`; `git submodule status` shows `-2393480... transwarp`; commit `ca95fac` edited `_Duid.from_string()` directly in `libflagship/pppp.py:333-339` instead of `templates/python/pppp.py.tpl:100-105`; `.github/workflows/ci.yml` never runs `make diff`.
- **Impact:** Protocol changes cannot be regenerated cleanly, and running `make update` after fixing `pppp.stf` will silently revert `_Duid.from_string()` validation.
- **Recommendation:** Move the two inline comments in `specification/pppp.stf:181-182` onto standalone comment lines, port `_Duid.from_string()` validation into `templates/python/pppp.py.tpl`, run `make update`, pin `mako`/`lxml` in `requirements-dev.txt`, and add a temp-dir CI drift check.

#### ARCH-02: Flask Request Handlers Bypass Service Layer for Direct Synchronous MQTT I/O (with Socket Leak)
- **Severity:** Medium *(downgraded from High in adversarial review to align with `BUG-17`)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:3988-4073` (`_read_bed_leveling_grid`, MQTT open at L4014 — **no `_disconnect_mqtt_client()` call**), `L4129-4166` (`_probe_printer_storage_files`), `L4267-4301` (`_read_printer_report`), and `L4330-4367` (`_read_printer_settings_summary`) all open fresh synchronous `cli.mqtt.mqtt_open()` connections in Flask threads, block up to ~15 s on `M114` drain probes, and omit `app.config.get("mqtt_ca_cert")`.
- **Impact:** Violates `AGENTS.md`'s service-layer invariant, leaks an open TLS MQTT socket per `GET /api/printer/bed-leveling` call until GC/timeout, and breaks custom CA cert pinning for programmatic `webserver(..., mqtt_ca_cert=...)` callers.
- **Recommendation:** Immediately wrap `_read_bed_leveling_grid()` in `try ... finally: _disconnect_mqtt_client(client)` and pass `app.config.get("mqtt_ca_cert")` to all four calls. Longer term, route GCode dump / storage queries through `MqttQueue`.

#### ARCH-03: Monolithic `web/__init__.py` & `static/ankersrv.js` Drive 7 Circular Import Cycles
- **Severity:** Medium *(downgraded from High in adversarial review; unified with `QUAL-02`)* | **Status:** `CONFIRMED`
- **Evidence:** AST scan detected 7 circular dependency cycles passing through `web/__init__.py` (6,182 LOC, 92 routes) via `web.notifications`, `filetransfer`, `pppp`, `mqtt`, `homeassistant`, `timelapse`, and `video`, worked around by 24 lazy inside-function imports (10 in `timelapse.py` alone) and 4 redundant lazy `import cli.mqtt` statements in `web/__init__.py:4000,4236,4268,4340`.
- **Impact:** Tight coupling to the `web.app` global singleton forces 12 `importlib.reload(web)` calls in tests and raises refactoring risk.
- **Recommendation:** Extract shared app runtime state (`app`, `ServiceManager`, service-name resolvers, `_ffmpeg_path`) into a leaf `web/runtime.py` module to break all 7 cycles immediately, then extract Flask Blueprints per Section 5.4.

#### ARCH-04: Broken Fork Release Automation, Upstream HA Image Pin, Docker Compose Mismatch, and `docker-import.sh` Bug
- **Severity:** High *(upheld with caveat in adversarial review: affects Docker/HA/release consumers rather than bare-metal Pi systemd directly; overlaps `OPS-12`/`OPS-13`)* | **Status:** `CONFIRMED`
- **Evidence:**
  1. `.github/workflows/build-and-publish.yml:130` checks out `ref: master` to push `hassio-addon/config.yaml` bumps; this fork's default branch is `main`.
  2. `hassio-addon/config.yaml:18` (`image: ghcr.io/django1982/ankermake-m5-protocol-ha`) and `hassio-addon/Dockerfile:1` (`BUILD_FROM=ghcr.io/django1982/ankermake-m5-protocol:latest`) still pull upstream images instead of `doublegate`, silently omitting fork security fixes (`a8910f2`, `2d176d6`, `1856632`).
  3. `docker-compose.yaml:3` & `docker-compose_offline.yaml:42` specify `image: django01982/ankerctl:local` with no `build:` section, breaking `README.md:91-94` (`ankerctl:local`) and `docker compose build`.
  4. `docker-import.sh:31-35` copies eufyMake `user_info` to `/tmp/user_info` then hardcodes `ankerctl.py -k config import /tmp/login.json` as `root`, failing for `user_info`, disabling TLS verification, writing to `/root/.config/`, and leaving credentials in `/tmp`.
- **Impact:** Fork release tags fail in GitHub Actions; HA add-on users silently run upstream code; Docker Compose installs fail out of the box.
- **Recommendation:** Change `ref: master` -> `ref: main` in `build-and-publish.yml:130`, retarget HA add-on images to `ghcr.io/doublegate/...`, fix `docker-compose*.yaml` to `image: ankerctl:local` with `build: .`, and fix `docker-import.sh` (`-u ankerctl`, drop `-k`, consistent temp filename + `rm -f`).

#### ARCH-05: Severe Coverage Gaps in Core Protocol/Notification Paths and 15 Permanently Skipped Security Stubs
- **Severity:** Medium *(downgraded from High in adversarial review — test debt)* | **Status:** `CONFIRMED`
- **Evidence:** `pytest --cov` measured `libflagship/mqttapi.py` at **24%** (hiding its paho v1 `mqtt.Client()` deprecation at L76), `web/notifications.py` **47%**, `apprise_client.py` **48%**, `web/service/pppp.py` **57%**, `web/service/video.py` **58%**, `cli/pppp.py` **60%**, `cli/config.py` **64%**, `libflagship/ppppapi.py` **64%**. All 15 skipped tests are unconditional `_pending_security_coverage(...)` stubs in `tests/test_security_validation.py:199-456` (contradicting `docs/agents/development.md:146`). `tests/test_camera_helpers.py:23` writes to tracked `Path(".tmp")` instead of `tmp_path`. `.github/workflows/ci.yml:54` pins `pytest==8.4.2` vs `requirements-dev.txt:2` (`9.1.1`).
- **Impact:** Regressions in MQTT TLS/decryption, PPPP error loops, and Apprise uploads pass CI undetected.
- **Recommendation:** Add mocked unit tests for `mqttapi.py`, `notifications.py`, `apprise_client.py`, and `ppppapi.py`; implement the enforceable skipped security tests; switch `test_camera_helpers.py` to `tmp_path`; align CI `pytest` with `requirements-dev.txt`.

#### ARCH-06: Undocumented Magic `commandType` Literals vs `.stf` Spec and Dead Generated `static/libflagship.js`
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** Active firmware `commandType` values `1057` (`web/service/mqtt.py:78`), `1085` (`mqtt.py:1239`, `ankersrv.js:529,1678`), and `1086` (`mqtt.py:1243`, `ankersrv.js:1680`) are missing from `specification/mqtt.stf`. `git grep "libflagship\.js"` shows **zero** template/JS references to generated `static/libflagship.js` while `ankersrv.js` hardcodes 14 numeric `commandType` literals.
- **Impact:** Protocol definitions drift between `.stf` specs and scattered magic integers; dead JS codegen adds maintenance overhead.
- **Recommendation:** Add `1057`/`1085`/`1086` to `specification/mqtt.stf` and either load `static/libflagship.js` in `static/base.html` or remove the unused JS codegen target.

#### ARCH-07: Two-Way Environment Variable Documentation Drift
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** AST scan found **62** live app env vars vs 40 in `.env.example` (claimed "authoritative" in `README.md:186`): 23 live vars are absent from `.env.example` (including `PRINTER_INDEX`, `FLASK_PERMANENT_SESSION_LIFETIME`, `ANKERCTL_MQTT_CA_CERT`, `HA_BASE_URL`, `HA_TOKEN`, and 14 `FILAMENT_*` vars), 1 documented var (`ANKERCTL_PRINT_CONTROLS`, `.env.example:62`) is dead, and `FLASK_PERMANENT_SESSION_LIFETIME` is absent from `docs/agents/configuration.md`.
- **Impact:** Operators miss key deployment knobs and may set no-op variables.
- **Recommendation:** Regenerate `.env.example` in English covering all 62 active env vars, delete `ANKERCTL_PRINT_CONTROLS`, and update `docs/agents/configuration.md`.

#### ARCH-08: Committed Binary Build Artifacts, Scratch Files, and Unused Assets Ship in Releases
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `ankernet_probe.obj` (988 KB unstripped x86-64 COFF), `examples/ankernet_probe.{exe,exp,lib}` (~405 KB PE32+/COFF), 8 scratch `.tmp/tmp*.jpg` files, and unreferenced `static/i18n/en_EN.json` (184 LOC, 0 callers) are tracked in git and packaged verbatim into source release `.zip`/`.tar.gz` archives by `.github/workflows/build-and-publish.yml:162-167`.
- **Impact:** ~1.4 MB of opaque Windows binaries shipped in release archives (AV false positives and supply-chain noise).
- **Recommendation:** `git rm` the compiled Windows artifacts and `.tmp/tmp*.jpg`, add `*.obj`/`*.exe`/`*.exp`/`*.lib` to `.gitignore`, and delete or wire up `static/i18n/en_EN.json`.

#### ARCH-09: Stale, Conflicting Working Docs and Cross-Manifest Version Drift
- **Severity:** Medium *(corrected per adversarial review: `CODE_REVIEW_REPORT.md` H1 is still partially open per `BUG-03`, not fully fixed)* | **Status:** `CONFIRMED`
- **Evidence:** Version drift across `pyproject.toml:3` (`1.11.0`), `hassio-addon/config.yaml:2` (`1.11.1`), and non-monotonic `CHANGELOG.md` (`[1.0.0]`/`[1.0.1]` above `[1.11.1]`/`[1.11.0]`). Root & `documentation/` retain conflicting/obsolete docs: `CODE_REVIEW_REPORT.md` (9 of 16 items fixed, 7 partially open/open), duplicate `PROGRESS.md` vs `documentation/PROGRESS.md` (German personal runbook leaking `<lan-ip>`), `IMPLEMENTATION_PLAN.md` (wrong timelapse tab), `SECURITY_AUDIT.md` (contradicts `_PROTECTED_GET_PATHS` and WS auth), `MQTT_COMMANDS.md:107` (contradicts `ct=1001` progress guidance), drifting German `ankerctl-plugin/`, and minor factual errors (`docs/agents/features.md:70` bed filename format, `install-from-git.md:4` `ankerctly.py`).
- **Impact:** Contributors and agents receive contradictory instructions on auth policy, versions, and open bugs.
- **Recommendation:** Archive historical planning/review docs under `docs/history/`, reconcile manifest versions before tagging, and correct `MQTT_COMMANDS.md`, `SECURITY_AUDIT.md`, and `docs/agents/*.md`.

#### ARCH-10: Dead Production Functions and Embedded `unittest.TestCase` in `libflagship/cyclic.py`
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:** Zero callers in code or tests for `cli/mqtt.py:155` (`mqtt_query`), `libflagship/notifications/events.py:32` (`is_known_event`), `web/__init__.py:421` (`_camera_feature_available`), `L1055` (`_stop_switchable_services`), `L1729` (`_send_filament_service_gcode`), and `static/ankersrv.js:91,6146` (`getPercentage`, `dbgRefreshBedLevel`). `libflagship/cyclic.py:86-134` embeds unexecuted `TestCyclic(unittest.TestCase)`. Zero dead or duplicate Flask/WS routes were found across all 92 routes.
- **Impact:** Clutter and distorted coverage (`cyclic.py` 45%) plus unnecessary `import unittest` at runtime.
- **Recommendation:** Move `TestCyclic` to `tests/test_cyclic.py` and delete the 5 dead Python helpers and 2 dead JS functions.

#### ARCH-11: Frontend HTTP Error Formatting Loses Reason Text Over HTTP/2 Reverse Proxies
- **Severity:** Info | **Status:** `CONFIRMED`
- **Evidence:** `static/ankersrv.js:2342` displays `HTTP Error ${resp.status}: ${resp.statusText}` without reading JSON `error` (and `L5433,5509,5916` fall back to `resp.statusText`); HTTP/2 (Caddy) omits `statusText` per RFC 9113, yielding blank `"HTTP Error 401: "` banners (`docs/operations/authentication-and-sessions.md:97-98`).
- **Impact:** Poor operator diagnostics behind Caddy HTTP/2.
- **Recommendation:** Route `fetch()` error extraction through a shared helper (`data?.error || resp.statusText || \`HTTP ${resp.status}\``; see `QUAL-08`, `FEAT-01`).

---

## Viewpoint 2: Correctness and Bugs

The test suite is deterministic (`5/5` consecutive runs passed with `525 passed, 15 skipped, 9 warnings`, 0% flake rate), confirming that commit `1856632` resolved the intermittent `test_print_history.py` lock race. However, line-by-line review and isolated local reproductions uncovered **24 confirmed bugs** (`2 Critical`, `11 High`, `10 Medium`, `1 Low` after adversarial calibration), including **7 of 16 `CODE_REVIEW_REPORT.md` items that remain unfixed or only partially fixed**.

### 2.1 `CODE_REVIEW_REPORT.md` (2026-06-11 @ `64b8b2b`) Verification vs HEAD `2d176d6`

| ID | Original Finding | Fix Commit | Status @ `2d176d6` | Verification & Residual Findings |
|---|---|---|---|---|
| **H1** | Timelapse join-under-lock 12 s deadlock | `3fc61d3` (#90) | **PARTIALLY FIXED (OPEN)** | Removed `self._lock` only from `_capture_loop`'s `finally`. `_stop_capture_thread().join(12)` still runs inside `with self._lock:` while `_capture_loop`/`_take_snapshot` acquires `self._lock` at 4 sites (`BUG-03`). |
| **H2** | Apprise sync snapshot under `_state_lock` | `0d4d64a` (#91) | **FIXED** (minor residuals) | Moved to `_notification_worker` thread (`mqtt.py:121-127`); residuals: unbounded queue, no stop sentinel, `cleanup_attachments` not in `finally` (`BUG-14`). |
| **H3** | `_timelapse.start_capture` missing None-guard | `3fc61d3` (#90) | **FIXED** (sister paths open) | Guarded at `mqtt.py:395,423`, but all 11 `self._ha.*` calls and all 7 timelapse HTTP routes lack None-guards (`BUG-05`). |
| **M1** | Unbounded `/ws/mqtt` & `/ws/upload` queues | `66f88ed` (#92) | **FIXED** | Bounded to `500` items (`web/__init__.py:366-367`). |
| **M2** | Sync orphan timelapse assembly on init | `0d4d64a` (#91) | **PARTIALLY FIXED (OPEN)** | Init recovery uses daemon threads, but `fail_capture()` (`L756`) and `start_capture()` stale recovery (`L661`) still run 120 s sync `ffmpeg` under `_state_lock` (`BUG-04`). |
| **M3** | DB recreate leaves `-wal`/`-shm` sidecars | `3fc61d3` (#90) | **FIXED** | Both `history.py:99-103` and `filament.py:355-359` unlink `-wal`/`-shm` (but see `OPS-01`: destructive `unlink` on `OperationalError`). |
| **M4** | Upload holds GCode multiple times in RAM | `c197b8d` (#93) | **PARTIALLY FIXED (OPEN)** | Lowered default `UPLOAD_MAX_MB` 2048 -> 512 and used `memoryview` in `Channel.write`; missed `O(N^2)` `split_chunks()` and 4x full decode/`splitlines()` -> `6.89x` RAM (`BUG-02`). |
| **M5** | PPPP `Wire` pipe + unsynchronized `Channel` | `c197b8d` (#93) | **PARTIALLY FIXED (OPEN)** | `Wire` migrated to `bytearray` + `Condition`, `_tx_lock` added for `backlog`; `skip_rx_gap()`/`_resync_xzyh()` still mutate `rx.buf` unlocked, and `reset_tx()` races `poll()`/`rx_ack()` (`BUG-15`). |
| **M6** | Double channel-1 draining in `PPPPService` | `66f88ed` (#92) | **FIXED** | Redundant `_drain_xzyh(chan=1)` removed (`web/service/pppp.py:493-536`). |
| **L1–L3, L5, L6** | JS double `JSON.parse`, video `slice(0)`, trailing sleep, root logger in `pppp.py`, unsorted retransmits | `a2ae708` (#94) | **FIXED** | All 5 verified fixed (minor: `cli/logfmt.py` still lacks a `pppp.log` FileHandler, `BUG-17`). |
| **L4** | `_connect()` None-check on `self._conn` | `3fc61d3`, `1856632` | **PARTIALLY FIXED** | None-check added to both stores; `1856632` locked `PrintHistory._connect()`, but `FilamentStore._connect()` still lacks `self._lock` (`BUG-06`). |
| **L7** | `_init_db()` uncaught second DB error | *(none)* | **STILL OPEN** | Unhandled in both `history.py:125-129` and `filament.py:371-379` (`BUG-21`). |

### 2.2 Pytest 5-Run Flakiness Assessment & Skipped Test Inventory

Executed 5 consecutive runs: `PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest -rs -o cache_dir="$SCRATCH/vp2/pytest_cache"`.

| Run | Exit | Passed | Failed | Skipped | Warnings | Wall (s) | Pytest (s) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0 | 525 | 0 | 15 | 9 | 22.42 | 21.91 |
| 2 | 0 | 525 | 0 | 15 | 9 | 23.08 | 22.57 |
| 3 | 0 | 525 | 0 | 15 | 9 | 21.48 | 21.17 |
| 4 | 0 | 525 | 0 | 15 | 9 | 22.09 | 21.83 |
| 5 | 0 | 525 | 0 | 15 | 9 | 21.08 | 20.82 |

- **Flake rate:** `0/5` (0%).
- **All 9 warnings:** Identical `DeprecationWarning: Callback API version 1 is deprecated` from `web/service/homeassistant.py:183` under `paho-mqtt==2.1.0` (`libflagship/mqttapi.py:76` emits the same warning when instantiated).
- **All 15 skips:** Unconditional `_pending_security_coverage(...)` stubs in `tests/test_security_validation.py:22-23,199-456` (timelapse traversal L199, filename/printer XSS L219/223, oversized upload L231, upload rate L246, filament name/temp L296/300, GCode/printer injection L308/312, CSRF L424, rate limit L432, env metacharacters L440, log/config permissions L448/452, timelapse temp cleanup L456). None are platform/environment-gated.

### 2.3 Detailed Findings (`BUG-01` through `BUG-24`)

#### BUG-01: Fixed UDP Port 32108 (`SO_REUSEADDR`) Silently Steals 100% of PPPP Traffic Across Printers, Probes, Uploads, and LAN Search
- **Severity:** Critical *(upheld with caveat in adversarial review: Critical for multi-printer Linux installs; on single-printer Pi `PRINTER_INDEX=0`, triggers when running LAN Search or Debug PPPP test while streaming)* | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/ppppapi.py:28-60,362-381,489`; `web/service/pppp.py:61-120`; `web/__init__.py:2486-2551,2978-2988`.
  `_configure_udp_socket()` binds every LAN PPPP socket to `('', 32108)` with `SO_REUSEADDR=1` and catches `EADDRINUSE` assuming duplicate binds fail. On Linux, `SO_REUSEADDR=1` lets multiple same-UID UDP sockets bind `0.0.0.0:32108` silently and delivers **100% of unicast UDP replies to the most recently bound socket**, starving earlier sockets. Worse, `AnkerPPPPBaseApi.recv()` (`ppppapi.py:489`) runs `data, self.addr = self.sock.recvfrom(65535)`, unconditionally overwriting `self.addr` with the stolen printer's IP. Local loopback repro (`$SCRATCH/vp2/repro_extra.py`): `s1 (first/Printer0) received 0/10 pkts, s2 (second/Printer1) stole 10/10 pkts!`.
- **Impact:** Multi-printer simultaneous PPPP streaming/probing/uploads are completely broken on Linux; clicking LAN Search (`POST /api/printers/lan-search`) or running `/api/debug/services/pppp:0/test` during active video/timelapse stalls the live stream.
- **Recommendation:** Multiplex a single shared UDP socket on port 32108 demuxed by remote `(ip, port)`/DUID, or assign per-printer/ephemeral local ports without `SO_REUSEADDR` (note `Django1982` PR #110 trade-off with `ufw`). Filter `recv()` by expected peer IP once `self.addr` is established:
  ```python
  data, sender = self.sock.recvfrom(65535)
  if self._expected_host and sender[0] != self._expected_host:
      continue
  self.addr = sender
  ```

#### BUG-02: `O(N^2)` Quadratic `split_chunks()` + 6.5–6.89x RAM Amplification on GCode Upload Causes Multi-Minute Stalls & Pi 3B OOM
- **Severity:** Critical *(upheld in adversarial review; overlaps `PERF-01`, `PERF-02`, `OPS-02`)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/util.py:120-126` (`split_chunks`), `L217-371` (`patch_gcode_time`, `extract_gcode_thumbnail`, `extract_layer_count`, `extract_filament_info`); `web/service/filetransfer.py:47-105,140`; `cli/pppp.py:340`.
  `split_chunks()` executes `data = data[chunksize:]` in a loop (`3,200` iterations copying `~160 GiB` for a 100 MiB file; `~40 GiB` for 50 MiB). On top of `raw = fd.read()`, four helpers each run full-file `.decode("utf-8").splitlines()`. Measured on i9-10850K: `split_chunks` `5 MiB = 30 ms`, `10 MiB = 93.9–680 ms`, `20 MiB = 1.16–2.44 s`, `50 MiB = 14.33 s`; clean peak `VmHWM` = `194.1 MiB` (`+137.9 MiB`, `6.89x`) for 20 MiB and `400.8 MiB` (`+344.5 MiB`, `6.89x`) for 50 MiB.
- **Impact:** On a 1 GB Pi 3B, a 50–100 MiB upload (well below default `UPLOAD_MAX_MB=512`) stalls for minutes in `split_chunks` (tripping slicer/Caddy timeouts) and triggers Linux OOM-kill or severe swap thrashing.
- **Recommendation:** Replace `split_chunks()` with `O(N)` `memoryview` slicing (`[bytes(mv[i:i+chunksize]) for i in range(0, len(mv), chunksize)]` or lazy generator in `pppp_send_file`), and scan only header/footer windows (first 256 KiB + last 128 KiB) via streaming file I/O instead of four full-file UTF-8 `.splitlines()` passes.

#### BUG-03: Residual H1 12-Second Deadlock in `TimelapseService` Under `MqttQueue._state_lock`
- **Severity:** High *(upheld in adversarial review; refutes `ARCH-09` claim that H1 was fixed)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/timelapse.py:247,277,584,678-679,731-732,778-803,842-880`; `web/service/mqtt.py:945`.
  Commit `3fc61d3` removed `with self._lock:` only from `_capture_loop`'s `finally` block. `_stop_capture_thread()` (`join(timeout=_SNAPSHOT_TIMEOUT + 2)` = 12 s) is still called **inside `with self._lock:`** in `start_capture`, `finish_capture`, and `fail_capture`, while `_capture_loop`/`_take_snapshot` still acquires `self._lock` in `is_capture_paused()`, `_set_recovery_state()`, `_await_video_frame()`, and `_request_video_recovery()`. Reproduced (`$SCRATCH/vp2/repro_all.py`): `finish_capture stalled for 2.50s (full _SNAPSHOT_TIMEOUT+2=2.5s deadlock; 12.0s in production)`. Worse, light-wait + 10 s ffmpeg + restore = 12.5 s > 12 s join timeout, allowing `_current_dir = None` while `_take_snapshot` still runs.
- **Impact:** Print completion/cancellation during a snapshot freezes `MqttQueue` and every Flask route reading `_state_lock` for 12 s.
- **Recommendation:** Detach `thread = self._capture_thread; self._capture_thread = None; self._stop_event.set()` under `self._lock`, `thread.join(...)` **outside `self._lock`**, then re-acquire `self._lock` to finalize `_current_dir`.

#### BUG-04: Synchronous Up-to-120 s `ffmpeg` Assembly in `fail_capture()` and `start_capture()` Runs Under `MqttQueue._state_lock`
- **Severity:** High *(upheld)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/timelapse.py:656-661,720-722,755-761,1300`; `web/service/mqtt.py:290,396,424,945`.
  Unlike `finish_capture(final=True)` (daemon thread), `fail_capture()` and `start_capture()` stale-capture recovery run `_finalize_capture_dir()` / `_finalize_now()` (ffmpeg `timeout=120`) synchronously on the MQTT worker thread while `MqttQueue._state_lock` is held. Reproduced (`$SCRATCH/vp2/repro_all.py`): both ran synchronously on caller's thread.
- **Impact:** On Pi 3B software `libx264`, every cancelled/failed/recovered print freezes MQTT processing for 30–120 s (exceeding the 90 s MQTT silence watchdog and hanging all web API reads).
- **Recommendation:** Extract `_spawn_finalize_thread(...)` and dispatch all finalize paths (`finish_capture`, `fail_capture`, `start_capture` stale recovery, `_scan_in_progress_captures`) asynchronously.

#### BUG-05: 11 Unguarded `self._ha.*` Calls in `MqttQueue` (Infinite Stop Loop) and 7 Unguarded `mqtt.timelapse.*` Web Routes
- **Severity:** High *(upheld with caveat: requires init error in HA/Timelapse)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/mqtt.py:133-161,240-241,291,348,405,952-953,1347,1441,1460,1605,1620`; `web/lib/service.py:238-243`; `web/__init__.py:5465-5653`.
  `worker_init()` sets `self._ha = None` or `self._timelapse = None` on init failure, yet 11 `self._ha.*` call sites (including `worker_stop()` L952-953) and 7 Flask timelapse routes lack None-guards. Because `Service._attempt_stop()` catches exceptions and retries forever every 1 s, an `AttributeError` in `worker_stop()` traps `MqttQueue` in an infinite stop loop. Reproduced: all 3 tested `MqttQueue` methods raised `AttributeError` and `GET /api/timelapses` returned `500`.
- **Impact:** Any HA init fault takes down `MqttQueue` permanently; any Timelapse init fault (e.g., read-only captures dir) causes HTTP 500 across the Timelapse and Snapshots UI.
- **Recommendation:** Add a guarded `_ha_update(**kwargs)` helper in `MqttQueue` (`if self._ha:`) and guard `mqtt.timelapse` in all 7 web routes (returning `503` or empty lists).

#### BUG-06: `FilamentStore._connect()` Does Not Acquire `self._lock` (Latent Parity Defect Matching Commit `1856632`)
- **Severity:** Medium *(downgraded from High in adversarial review — 100% of current production callers in `filament.py` already hold `self._lock` and no background thread exists; unifies with `QUAL-04` and `OPS-18`)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/filament.py:305-339,529-539`; `web/service/history.py:120-129,232-248,526`.
  Unlike `PrintHistory._connect()` (fixed in `1856632`), `FilamentStore._connect()` does not acquire `self._lock`. Direct concurrent callers (reproduced locally) trigger `sqlite3.ProgrammingError` on `close()` and cross-thread aborted-transaction commits. Separately, `PrintHistory._init_db()` lacks `self._lock` and `PrintHistory._prune()` daemon thread raises uncaught `RuntimeError` if `close()` runs concurrently.
- **Impact:** Latent concurrency trap if any future caller or background task invokes `FilamentStore._connect()` directly, plus noisy shutdown tracebacks from `history-prune`.
- **Recommendation:** Acquire `with self._lock:` inside `FilamentStore._connect()` (and wrap `duplicate()` in one lock), wrap `PrintHistory._init_db()` in `with self._lock:`, and catch `RuntimeError` in `PrintHistory._prune()`.

#### BUG-07: `AnkerPPPPBaseApi.run()` Lacks `try/finally: self.stopped.set()` -> Permanent `api.stop()` & `reserve_session()` Deadlock
- **Severity:** High *(upheld)* | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/ppppapi.py:390-412,457-462,496`; `web/service/filetransfer.py:128-188`.
  `FileTransferService.send_bytes()` runs threaded `AnkerPPPPApi` (`cli.pppp.pppp_open`) inside `with reserve_session(idx):` and calls `finally: api.stop()` (which waits indefinitely on `self.stopped.wait()` and never closes `api.sock`). Any uncaught exception in `run()` — such as a single malformed UDP packet hitting `assert magic == 0xF1` (`pppp.py:316`), `msg.chan >= 8` (`IndexError`), or `OSError` in `send(PktClose())` — terminates `run()` without setting `self.stopped`. Reproduced (`$SCRATCH/vp2/repro_all.py`): single corrupt datagram killed thread with `stopped.is_set()=False`, hanging `api.stop()` indefinitely.
- **Impact:** One stray/corrupt LAN UDP packet during upload permanently deadlocks `_session_locks`, blocking all uploads, video, and timelapse for that printer until process restart.
- **Recommendation:** Wrap `AnkerPPPPBaseApi.run()` in `try ... finally: self.stopped.set()`, validate `0 <= msg.chan < len(self.chans)`, catch `(ValueError, AssertionError, struct.error)` per packet, add a timeout to `stop()`, and close `api.sock` in `FileTransferService`'s `finally`.

#### BUG-08: `HomeAssistantService.stop()` AB/BA Deadlock with `_handle_light_command()`, 30 s Blocking `_on_connect()`, and Dropped Pre-Connect State
- **Severity:** High *(upheld)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/homeassistant.py:216-237,242-278,296-310,316-336,553-564,603`.
  1. `stop()` holds non-reentrant `self._lock` across a 10 s blocking REST DELETE and unbounded `self._client.loop_stop()`, while paho's network thread inside `_handle_light_command()` (`L303`) acquires `self._lock` -> permanent AB/BA deadlock (reproduced).
  2. `update_state()` (`L325-326`) returns early when `not self._connected` without saving to `self._state`, dropping `mqtt_connected=True` on startup (also reported in upstream `Django1982` PR #128).
  3. `_on_connect()` mutates `_connected`/`_availability_thread` without `self._lock` and runs up to 3x 10 s blocking HTTP calls (`_register_ha_mjpeg_camera`) on paho's network thread.
  4. `_publish_discovery()` (`L557-564`) hardcodes `http://{flask_host}:{flask_port}/api/snapshot` with neither `?printer_index=` nor `?apikey=`.
- **Impact:** Reloading HA settings or shutting down while a HA light command arrives deadlocks the process; HA sensors stay stuck `OFF`/stale after startup.
- **Recommendation:** Detach `client` under `self._lock` and call `disconnect()`/`loop_stop()`/`_unregister_ha_mjpeg_camera()` outside the lock; always update `self._state` in `update_state()` and publish in `_on_connect()`; offload `_register_ha_mjpeg_camera()` to a background thread.

#### BUG-09: `ExitOnExceptionHandler` Aborts Corrupt-Config Recovery Before Rename and Kills Flask Threads on `log.critical()`
- **Severity:** High *(upheld; overlaps `OPS-08`)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/logfmt.py:37-42`; `cli/config.py:84-91,245-254`; `ankerctl.py:112`; `web/__init__.py:3136,5803`.
  `ExitOnExceptionHandler.emit()` raises `SystemExit(127)` synchronously on any `CRITICAL` log record, even in `webserver run`. `cli/config.py:86` calls `log.critical(...)` *before* `path.rename(corrupt_path)`, so corrupt `default.json` is never renamed aside (reproduced: `SystemExit(127)`, file untouched -> permanent crash loop). Calling `import_config_from_server()` from web POST routes hits `log.critical()` (`cli/config.py:250`) and kills the Flask request thread (`SystemExit` bypasses `except Exception`).
- **Impact:** Corrupt `default.json` causes infinite systemd restart loops; expired login imports drop HTTP connections with 502.
- **Recommendation:** Disable `ExitOnExceptionHandler` in `webserver` mode (prefer explicit `SystemExit` only in CLI commands) and perform `path.rename(corrupt_path)` before logging at `ERROR` level in `cli/config.py`.

#### BUG-10: `BaseConfigManager.save()` Thread Race (`tmp-<pid>`) and `merge_config_preferences()` Wiping User Settings on Re-Login
- **Severity:** High *(upheld; overlaps `OPS-09`/`OPS-16`)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/config.py:43-49,93-98,288-323`; `cli/model.py:226-235`.
  1. `save()` has no lock and writes to `default.json.tmp-{os.getpid()}` — shared by all Flask and PPPP threads in the webserver process. Concurrent saves reproduced `FileNotFoundError` and risk truncating `default.json`.
  2. `merge_config_preferences()` (`L288-306`) copies only `upload_rate_mbps` and `notifications`, silently wiping `timelapse`, `home_assistant`, `camera`, `filament_service` (including per-printer `all_metal_hotend`!), and `active_printer_index` on every re-login or re-import (reproduced).
  3. `attempt_config_upgrade()` (`L320`) calls `config.load("default", None)`, re-triggering the original `KeyError` (reproduced).
- **Impact:** Multi-threaded saves corrupt config; renewing an expired Anker token silently erases all integrations and hardware hotend settings.
- **Recommendation:** Guard `BaseConfigManager` with a `threading.RLock`, write via `tempfile.NamedTemporaryFile(dir=path.parent, delete=False)` + `fsync` + `0o600` + `os.replace`, preserve all 7 preference fields in `merge_config_preferences()`, and read raw dict in `attempt_config_upgrade()`.

#### BUG-11: `Service.start()`/`stop()` Lost-Wakeup Races, `ServiceManager.get()` vs `replace_service()` `AssertionError`, Unlocked `tap()`, and Wall-Clock `Holdoff`
- **Severity:** High *(upheld with caveat: narrow concurrency windows, reachable during `VideoQueue` PPPP recycle)* | **Status:** `CONFIRMED`
- **Evidence:** `web/lib/service.py:20-32,96-109,291-296,325-337,462-526,553-609`.
  1. `stop()` returns early if `state in (Stopping, Stopped)` without clearing `wanted=False` (losing a stop issued right after `start()`); symmetrically, `start()` returns early if `state in (Starting, Running)` without setting `wanted=True` (reproduced both).
  2. `replace_service()` resets `refs[name] = 0`, causing concurrent `get()` callers waking from `old.await_ready()` into `except ServiceError: self.put(name)` to hit `assert self.refs[name]` -> `AssertionError` (reproduced).
  3. `tap()` mutates `self.handlers` outside `_handlers_lock`; `Holdoff` uses wall-clock `datetime.now()` (stalling up to 1 h on backward NTP/DST steps on an RTC-less Pi 3B); `run()` skips `worker_stop()` if `running` turns False while `Stopping`.
- **Impact:** Unhandled `AssertionError` crashes or wedged services during PPPP/Video recovery; hour-long reconnect stalls after NTP adjustments.
- **Recommendation:** Gate `start()`/`stop()` solely on `self.wanted`, identity-check `self.svcs.get(name) is svc` in `ServiceManager.get()`/`put()`, lock `tap()`, and convert `Holdoff` to `time.monotonic()`.

#### BUG-12: Filament Swap Wizard Thermal-Safety Gap (No Cooldown on Timeout/Error) and Double-Spawn TOCTOU
- **Severity:** High *(upheld — physical printer thermal hazard on opt-in legacy swap)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:2136-2159,2242-2265,5343-5455`.
  1. In both `_run_legacy_swap_unload()` and `_run_legacy_swap_load()`, `except (RuntimeError, TimeoutError, ConnectionError)` sets `phase="error"` and returns **without sending `M104 S0`**. Reproduced: `After TimeoutError during heating: sent_gcodes=['M104 S180'], cooldown_M104_S0_sent=False`.
  2. `app_api_filament_service_swap_confirm()` checks `phase` outside `app.filament_swap_lock`; concurrent requests both returned `200` and spawned **2 simultaneous load/purge threads** (reproduced).
  3. On `swap/cancel`, if `join(timeout=2.0)` expires while worker is mid-command, the still-running worker can emit `M104 S<temp>` after cancel sent `M104 S0`.
- **Impact:** Unattended hotend stays at 180–300 C after timeout (heat-creep/clog hazard); double-confirm extrudes 2x filament and orphans the first thread.
- **Recommendation:** Send `M104 S0` on ALL error exits once heating started, and perform `await_manual_swap -> heating_load` compare-and-swap atomically under `app.filament_swap_lock`.

#### BUG-13: `web/camera.py` & Snapshot Route Leaks — Unbounded MJPEG Buffer OOM, Zombie `ffmpeg`, Orphaned Subprocess, and Temp File Leaks
- **Severity:** High *(upheld with caveat: MJPEG bugs require `/api/camera/stream`; temp leaks affect all cameras on timeout)* | **Status:** `CONFIRMED`
- **Evidence:** `web/camera.py:420-447`; `web/__init__.py:3494-3501,4546-4562,4702-4721,4748-4787`; `apprise_client.py:265-275`.
  1. `iter_mjpeg_frames()` only enforces `max_buffer` when `\xff\xd8` is absent; missing EOI `\xff\xd9` grew a 16 KB cap to 163 KB unbounded (reproduced).
  2. `stop_external_mjpeg_stream()` calls `proc.kill()` without `proc.wait()` and never closes `proc.stdout` (reproduced: `zombie=True, stdout_still_open=True`).
  3. External `/api/camera/stream` spawns `ffmpeg` before returning `Response(generate())` — client disconnect or `HEAD` orphans `ffmpeg` forever.
  4. `_capture_selected_camera_snapshot_temp()`, `app_api_snapshot()`, `app_api_notifications_test()`, and `AppriseClient._post_with_attachments()` leak temp files on timeout/exception (reproduced).
- **Impact:** Exhausts Pi 3B RAM, `/tmp` tmpfs, PIDs, or FDs on flaky streams or snapshot timeouts.
- **Recommendation:** Enforce `max_buffer` in `end < 0`, always `proc.wait(timeout=2)` + close `proc.stdout`, spawn external `ffmpeg` inside `generate()`, and wrap temp-file lifecycles in `try ... except` / `finally`.

#### BUG-14: `AnkerMQTTBaseClient.fetch()` 90 s Disconnect Blindness (100 Hz Spin), Uncaught `json.loads()`, and `MqttQueue.worker_stop()` Leaks
- **Severity:** High *(upheld)* | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/mqttapi.py:51-68,99-103,159-161,173-223`; `web/service/mqtt.py:901-956,1687-1703`.
  1. `fetch()` discards `self._mqtt.loop(timeout=timeout)` return code. After broker TCP FIN/RST, `loop()` returns `rc=7` (`MQTT_ERR_CONN_LOST`) in `0.000 s` without raising (reproduced), spinning `MqttQueue` at 100 Hz (`_SERVICE_MIN_ITERATION_SEC=0.010`) for 90 s while silently dropping user GCode/control publishes.
  2. `json.loads(pkt.data)` (`mqttapi.py:59`) sits outside `try/except` (reproduced: uncaught `JSONDecodeError`).
  3. `MqttQueue.worker_stop()` executes `del self.client` without `disconnect()`, never closes `self._history`, never stops `_notification_thread` (unbounded queue, `cleanup_attachments()` not in `finally`), and leaves timelapse capture threads/timers active.
- **Impact:** Every MQTT drop causes 90 s of stale UI and silently lost commands; service restarts leak sockets, SQLite handles, and threads.
- **Recommendation:** Check `rc != MQTT_ERR_SUCCESS` or `not self._connected` in `fetch()`/`connect()` and raise `ConnectionResetError`; move `json.loads` inside `try/except`; explicitly disconnect MQTT, close `_history`, and send a stop sentinel on shutdown.

#### BUG-15: `CyclicU16` 256-Packet Wraparound Window Drops Video & Residual `Channel` Lock Races
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/cyclic.py:36-40,65-77`; `libflagship/ppppapi.py:167-239,322-329`; `web/service/pppp.py:413-430`.
  `CyclicU16` uses `wrap=0x100` instead of RFC 1982 `0x8000` (`CyclicU16(0xFFF0) > CyclicU16(0x0100)` is `True` — reproduced), dropping all packets after >=256-chunk loss across 16-bit rollover; passing `wrap=` raises `TypeError` in `__new__`. `skip_rx_gap()` and `_resync_xzyh()` mutate `Wire.buf` without `Wire._cond`; `reset_tx()` uses `self.lock` while `poll()`/`rx_ack()` do not.
- **Impact:** HD video stalls on 64 MB counter rollover with burst loss; retry races with TX poll.
- **Recommendation:** Implement RFC 1982 modular comparison `(int(b) - int(a)) & 0xFFFF < 0x8000`, add locked `Wire.clear()`/`resync_magic()`, and unify TX locking on `self._tx_lock`.

#### BUG-16: Binary Protocol Parsing Edge Cases (`libflagship`) & Unbounded TCP Connect Timeout in `guess_region()`
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/pppp.py:314-322,439-452`; `mqtt.py:72-77,161-177`; `amtypes.py:19-43`; `megajank.py:35-38,262-281`; `httpapi.py:59-68,238-248`.
  Reproduced locally: `Xzyh.parse`/`Bytes.parse` silently return truncated payloads; `Zeroes.parse(b"", 8)` succeeds; `String.parse(b"", 4)` raises `IndexError`; `String.pack("ééééé", 6)` outputs 11 bytes (UTF-8 truncation bug); `Message.parse` uses `assert` (disabled under `-O`); `MqttMsg.parse` skips size check on M5C (`m5==1`); `MqttMsgType.pack` uses `"B"` for >=1000 values (`struct.error`); `httpapi._measure_host_connect_time()` lacks `s.settimeout(...)` (~127 s Linux SYN stall).
- **Impact:** Malformed frames silently truncate or crash workers; unreachable EU/US host hangs login auto-detect for >2 minutes.
- **Recommendation:** Fix codecs via `specification/*.stf` + `templates/` and `make update`; add `s.settimeout(5.0)` in `_measure_host_connect_time()`; guard empty inputs in `megajank.py` and non-JSON replies in `unwrap_api()`.

#### BUG-17: Resource Leaks — PPPP Failed-Connect Socket Leak, Bed-Leveling MQTT Leak, `PacketWriter` FD Leak, Unrotated Log Files
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/service/pppp.py:309-367` (reproduced `sock.fileno() != -1` on failed `worker_start`); `web/__init__.py:4013-4024` (`_read_bed_leveling_grid` omits `_disconnect_mqtt_client`); `libflagship/pktdump.py:15-18` (no `close()`); `cli/logfmt.py:53-70` (unrotated `FileHandler`, missing `pppp.log`).
- **Impact:** Accumulating socket/FD leaks across retries and unbounded log files on SD card.
- **Recommendation:** Close `api.sock` on `worker_start` error, add `finally: _disconnect_mqtt_client(client)`, add `PacketWriter.close()`, and switch `cli/logfmt.py` to `RotatingFileHandler`.

#### BUG-18: `/api/ankerctl/server/reload` Skips `register_services(app)` When Services Already Exist
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:3231-3246` guards `if not app.svc.svcs: register_services(app)` and never clamps out-of-range `app.config["printer_index"]`.
- **Impact:** Adding/removing printers on re-login leaves new printers unmonitored and removed printers crash-looping until manual restart.
- **Recommendation:** Always clamp `printer_index` and invoke idempotent `register_services(app)` before `restart_all()`.

#### BUG-19: Filename & Path Bugs — `..` Creates Un-Deletable Timelapses, UTF-8 `ENAMETOOLONG` Crash, Windows Backslash Leak, Wrong Video Sort
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/service/timelapse.py:632-637,1083-1086,1275-1277,1364-1382`; `web/__init__.py:5553-5643`.
  Sanitizer keeps `".."` in filenames (e.g. `part..v2.gcode`), which routes later reject with `400`; 75-char CJK filename hits `OSError(36, ENAMETOOLONG)` inside `os.makedirs` (reproduced); `os.path.basename` on Linux preserves Windows `C:\...` prefixes; `list_videos()` sorts lexicographically by name instead of `st_mtime` (reproduced: `zebra...20260101.mp4` ahead of `apple...20261128.mp4`).
- **Impact:** Un-deletable media entries, print-start crashes on long non-ASCII filenames, and misordered timelapse gallery.
- **Recommendation:** Centralize filename sanitization (strip `/` and `\`, collapse `..`, cap UTF-8 stem to `<=120` bytes) and sort `list_videos()` by `st_mtime` descending.

#### BUG-20: Timezone, DST, and Wall-Clock Correctness Bugs Across History, Timelapse, PPPP, and MQTT
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/service/history.py:237,494-565` (naive UTC + negative `duration_sec` on backward NTP step); `timelapse.py:631,1059-1378` (naive local timestamps -> UTC/browser skew and DST fall-back `shutil.rmtree` collision); `pppp.py`, `ppppapi.py`, `mqttapi.py`, `cli/pppp.py`, `web/__init__.py:2618-2674` (wall-clock `datetime.now()`/`time.time()` deadlines).
- **Impact:** Wrong gallery timestamps in Docker/non-UTC browsers, negative print durations, and hour-long timeout stalls after NTP jumps on RTC-less Pi 3B.
- **Recommendation:** Use `time.monotonic()` for all deadlines/intervals and store timezone-aware UTC (`...Z`) timestamps everywhere (`max(0, ...)` for durations).

#### BUG-21: Uncaught Second DB Error (*L7*), Missing `if not mqtt:` Guards, Dead Camera Integration URLs, and `/ws/ctrl` Primitive-JSON Crash
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `history.py:120-129` & `filament.py:361-379` (reproduced uncaught error on 2nd `_init_db` failure); `web/__init__.py:3520` checks `camera_config.get("external_configured")` instead of `camera_config["external"]["configured"]` (`printer_stream_url`/`external_stream_url` always `None`, reproduced); `web/__init__.py:2775-2785` crashes `/ws/ctrl` on non-dict JSON (`123`/`null`); 11 routes omit `if not mqtt:` after `borrow_mqtt()`.
- **Impact:** Broken camera integration URLs, HTTP 500s when MQTT is offline, and crash on persistent DB failure.
- **Recommendation:** Catch 2nd DB failure with degraded `:memory:` fallback, fix `L3520` nested lookup, enforce `isinstance(msg, dict)` in `/ws/ctrl`, and check `if not mqtt:` (or raise `ServiceStoppedError` in `borrow_mqtt()`).

#### BUG-22: `MqttQueue._forward_to_ha()` Logic Bugs (Unreachable `complete`, Ignored `total_layer`, Dropped Layer `0`) & Unsynchronized `self.client`
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/service/mqtt.py:942,1310-1345,1947-2111`. Reproduced: `elif progress >= 100 and self._state == PrintState.PRINTING` at L1344 is dead code (shadowed by L1342); `total_layer` injected at L942 is ignored by L1312; layer `0` is dropped via `or` truthiness; request threads access `self.client` while `worker_stop()` runs `del self.client`.
- **Impact:** Stale HA status/layer counts and sporadic `AttributeError` on commands during MQTT reconnect.
- **Recommendation:** Reorder `progress >= 100` check ahead of generic `PRINTING`, use explicit `is not None` checks including `"total_layer"`, and capture `client = getattr(self, "client", None)`.

#### BUG-23: `VideoQueue`, `AppriseNotifier`, and `FileTransferService` Cross-Thread State & Timing Bugs
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/service/video.py:85-88,113-120,632,792-809` (`set_timelapse_enabled`/`set_light_control_enabled` unlocked; `id(pppp._api)` vulnerable to address reuse; shared `Event.clear()` loses concurrent frame wakeups); `web/notifications.py:352-384` (turns light on + sleeps 1.5 s *before* starting `VideoQueue`, defeating exposure wait); `web/service/filetransfer.py:36,185` (runs 10 s Apprise HTTP POST inside `reserve_session()` and hardcodes printer 0).
- **Impact:** Dark Apprise snapshots, delayed video recovery after uploads, and subtle viewer/timelapse lock races.
- **Recommendation:** Lock `VideoQueue` mutators, use monotonic PPPP session ID + `Condition`, start `VideoQueue` before lighting sleep in `AppriseNotifier`, and run `_notify_apprise_upload()` outside `reserve_session()`.

#### BUG-24: CLI Bugs in `ankerctl.py` (`UnboundLocalError`, `NoneType` Read) and `paho-mqtt` Callback API v1 Deprecation
- **Severity:** Low *(unified with `QUAL-01` in adversarial review)* | **Status:** `CONFIRMED`
- **Evidence:** `ankerctl.py:705` references `E` outside `except APIError as E:` (reproduced: `UnboundLocalError`); `ankerctl.py:594-599,620-626` call `fd.read()` when `_find_login_file()` returns `None` (reproduced: `AttributeError`); `homeassistant.py:183` and `mqttapi.py:76` use deprecated paho Callback API v1.
- **Impact:** Ugly CLI crashes on error paths; future `paho-mqtt 3.0` breakage.
- **Recommendation:** Save `last_err = str(E)` inside `except`, check `if fd is None:` before `read()`, and migrate both MQTT clients to `CallbackAPIVersion.VERSION2`.

---

## Viewpoint 3: Security (Adversarial)

The fork's recent security commits (`a8910f2`, `2d176d6`) made meaningful improvements — HMAC-SHA256 session-to-API-key binding (`hmac.compare_digest`), open-redirect hardening (`_safe_same_site_redirect_target`), parameterized SQLite queries, and 26 protected GET paths. However, exhaustive enumeration of all **93 Flask/Sock URL rules**, Flask `test_client()` probing, automated SAST/SCA/secret scans, and Tailscale/Caddy threat modeling uncovered **17 actionable security findings** (`0 Critical`, `7 High`, `8 Medium`, `2 Low` after adversarial calibration) plus **1 Informational** protocol summary.

### 3.1 Complete Route & WebSocket AuthN/AuthZ Matrix (93 URL Rules)

Enumerated programmatically from `web.app.url_map` with `ANKERCTL_DEV_MODE=true` (87 HTTP app routes, 5 WebSocket routes, 1 Flask `/static/` route) and verified with unauthenticated `test_client()` probes while `ANKERCTL_API_KEY` was configured.
- **Hook order (`web/__init__.py`):** (1) `_require_printer_for_control` (`L6052`) -> (2) `_block_unsupported_device` (`L6064`) -> (3) `_check_api_key` (`L6111`).
- **Trailing-slash check:** Flask's `strict_slashes=True` returned `404` for trailing-slash variants of exact-matched `_PROTECTED_GET_PATHS` and `401` for `/api/debug/state/` (prefix-matched); no trailing-slash auth bypass exists.

| Route | Methods | Auth Mechanism | Protected? | Unauth Probe | Gaps / Notes |
|---|---|---|---|---|---|
| `/` | `GET` | None (exempt GET) | **No** | `200` | **`SEC-05`:** Leaks email, partial tokens, SN, IP, MAC, DUID, hosts, `ankerctl_root` in HTML |
| `/static/<path:filename>` | `GET` | None (static) | No | `200`/`404` | Intended; serves vendored JS + `.map` sourcemaps (`SEC-15`) |
| `/video` | `GET` | Inline (`L2821`) | Yes | `401` | Accepts `?apikey=`; leaks key in Werkzeug logs (`SEC-08`) |
| `/api/health` | `GET` | None (exempt GET) | No | `200` | Intended liveness probe (`{"status":"ok"}`) |
| `/api/version` | `GET` | None (exempt GET) | No | `200` | **`SEC-10`:** Caddy-exempt; `?apikey=` acts as oracle & mints 365-day session cookie |
| `/api/files/printer` | `GET` | **None (missing)** | **No** | **`200`** | **`SEC-05`:** Omitted from `_PROTECTED_GET_PATHS`; triggers live MQTT storage probe |
| `/api/printer/alerts` | `GET` | **None (missing)** | **No** | **`200`** | **`SEC-05`:** Omitted from `_PROTECTED_GET_PATHS`; leaks printer alerts & names |
| `/api/ankerctl/config/import-slicer` | `POST` | `_check_api_key` | Yes | `401` | Same-site form CSRF (`SEC-02`) |
| `/api/ankerctl/config/login` | `POST` | `_check_api_key` | Yes | `401` | Same-site CSRF (`SEC-02`); `log.critical` crash (`SEC-17`/`BUG-09`) |
| `/api/ankerctl/config/upload` | `POST` | `_check_api_key` | Yes | `401` | Multipart buffers up to 512 MB before 8 MB check (`SEC-06`); same-site CSRF (`SEC-02`) |
| `/api/ankerctl/config/upload-rate` | `POST` | `_check_api_key` | Yes | `401` | Same-site form CSRF (`SEC-02`) |
| `/api/ankerctl/server/reload` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | **`SEC-12`:** State-changing `GET` (restarts all services); same-site CSRF |
| `/api/camera/frame` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Spawns `ffmpeg` (`SEC-03`, `SEC-08`); leaks `str(exc)` (`SEC-17`) |
| `/api/camera/stream` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Spawns `ffmpeg` without `-protocol_whitelist` (`SEC-03`, `SEC-08`) |
| `/api/console/logs` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | **`SEC-08`:** Exposes unredacted `?apikey=` from Werkzeug logs |
| `/api/debug/bed-leveling` | `GET` | Prefix `/api/debug/` | Yes | `401` | Dev mode only; sends `M420 V` |
| `/api/debug/config` | `POST` | `_check_api_key` | Yes | `401` | Dev mode only |
| `/api/debug/logs` | `GET` | `_PROTECTED_GET_PATHS` + prefix | Yes | `401` | Dev mode only; lists `*.log` |
| `/api/debug/logs/<filename>` | `GET` | Prefix `/api/debug/` | Yes | `401` | **`SEC-17`:** No `.log` suffix check; leaks `str(e)`; exposes `?apikey=` in `ankerctl.log` |
| `/api/debug/printer-report/<name>` | `GET` | Prefix `/api/debug/` | Yes | `401` | Dev mode only; leaks `str(exc)` |
| `/api/debug/services` | `GET` | `_PROTECTED_GET_PATHS` + prefix | Yes | `401` | Dev mode only |
| `/api/debug/services/<name>/restart` | `POST` | `_check_api_key` | Yes | `401` | Dev mode only |
| `/api/debug/services/<name>/test` | `POST` | `_check_api_key` | Yes | `401` | Dev mode only |
| `/api/debug/simulate` | `POST` | `_check_api_key` | Yes | `401` | Dev mode only |
| `/api/debug/state` | `GET` | `_PROTECTED_GET_PATHS` + prefix | Yes | `401` | Dev mode only |
| `/api/filaments` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Pre-auth `503` leak (`SEC-12`) |
| `/api/filaments` | `POST` | `_check_api_key` | Yes | `401` | **`SEC-01`:** Stores raw HTML in `filament_diameter` & unquoted `color` (Stored XSS) |
| `/api/filaments/<int:profile_id>` | `PUT` | `_check_api_key` | Yes | `401` | Same Stored XSS surface (`SEC-01`) |
| `/api/filaments/<int:profile_id>` | `DELETE` | `_check_api_key` | Yes | `401` | Pre-auth `503` leak (`SEC-12`) |
| `/api/filaments/<int:profile_id>/apply` | `POST` | `_check_api_key` | Yes | `401` | Server-side temp clamp (good) |
| `/api/filaments/<int:profile_id>/duplicate` | `POST` | `_check_api_key` | Yes | `401` | Pre-auth `503` leak (`SEC-12`) |
| `/api/filaments/service/move` | `POST` | `_check_api_key` | Yes | `401` | Temp & length clamped |
| `/api/filaments/service/preheat` | `POST` | `_check_api_key` | Yes | `401` | Nozzle temp clamped |
| `/api/filaments/service/swap` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Exposes active swap token |
| `/api/filaments/service/swap/cancel` | `POST` | `_check_api_key` | Yes | `401` | Token optional if omitted (`L5426`) |
| `/api/filaments/service/swap/confirm` | `POST` | `_check_api_key` | Yes | `401` | Token optional (`L5351`); double-spawn TOCTOU (`BUG-12`) |
| `/api/filaments/service/swap/start` | `POST` | `_check_api_key` | Yes | `401` | Temp & lengths clamped |
| `/api/files/local` | `POST` | `_check_api_key` | Yes | `401` | **`SEC-02`, `SEC-06`, `SEC-10`:** Caddy-exempt; same-site CSRF print-start; pre-auth Werkzeug drain DoS; 512 MB RAM blowup |
| `/api/files/printer/print` | `POST` | `_check_api_key` | Yes | `401` | Validates `/tmp/udisk/` or `/usr/data/local/model/` prefix |
| `/api/files/printer/thumbnail` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | **`SEC-01`, `SEC-03`:** SSRF + redirects + unbounded read + arbitrary `Content-Type` XSS |
| `/api/history` | `GET`, `DELETE` | `_PROTECTED_GET_PATHS` / write | Yes | `401` | Protected |
| `/api/history/<int:entry_id>/reprint` | `POST` | `_check_api_key` | Yes | `401` | Archive path `realpath`-checked |
| `/api/history/<int:entry_id>/thumbnail` | `GET` | Prefix+suffix (`L6163`) | Yes | `401` | **`SEC-01`, `SEC-03`:** Fallback `preview_url` SSRF + arbitrary `Content-Type` XSS |
| `/api/history/delete` | `POST` | `_check_api_key` | Yes | `401` | Protected |
| `/api/mqtt/reconnect` | `POST` | `_check_api_key` | Yes | `401` | Redundant `_check_api_key()` call ignores return value (`L3904`, `SEC-12`) |
| `/api/notifications/settings` | `GET`, `POST` | `_PROTECTED_GET_PATHS` / write | Yes | `401` | Plaintext `key` read (`SEC-14`), unvalidated `server_url` SSRF (`SEC-03`), `format_map` (`SEC-14`) |
| `/api/notifications/test` | `POST` | `_check_api_key` | Yes | `401` | **`SEC-03`:** Immediate SSRF with unsaved `server_url` |
| `/api/printer/autolevel` | `POST` | `_check_api_key` | Yes | `401` | Blocked while printing |
| `/api/printer/bed-leveling`, `.../last` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Leaks `str(exc)` on MQTT failure (`SEC-17`) |
| `/api/printer/control` | `POST` | `_check_api_key` | Yes | `401` | Allowlists `{0, 2, 3, 4}` |
| `/api/printer/gcode` | `POST` | `_check_api_key` | Yes | `401` | **`SEC-13`:** Mid-print motion guard bypassed by `G00`, `G01`, `G1X10`, `N10 G28`, `M112`, `M502` |
| `/api/printer/home` | `POST` | `_check_api_key` | Yes | `401` | Allowlists `{"all", "xy", "z"}` |
| `/api/printer/runtime-state` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Protected |
| `/api/printer/settings-summary` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Leaks `str(exc)` |
| `/api/printer/z-offset` (`GET`/`POST`), `.../nudge`, `.../refresh` | `GET`/`POST` | `_PROTECTED_GET_PATHS` / write | Yes | `401` | Clamped to +/-2.0 mm |
| `/api/printers` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Protected, but identical data leaked on `GET /` (`SEC-05`) |
| `/api/printers/active`, `.../lan-search` | `POST` | `_check_api_key` | Yes | `401` | Protected |
| `/api/settings/camera` | `GET`, `POST` | `_PROTECTED_GET_PATHS` / write | Yes | `401` | **`SEC-08`, `SEC-03`:** Echoes plaintext `ANKERCTL_API_KEY`; scheme-only URL check |
| `/api/settings/filament-service` | `GET`, `POST` | `_PROTECTED_GET_PATHS` / write | Yes | `401` | Protected |
| `/api/settings/filament-service/advanced` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Exposes local filesystem `path` |
| `/api/settings/filament-service/advanced/open` | `POST` | `_check_api_key` | Yes | `401` | **`SEC-11`:** Spawns server-side `xdg-open`/`os.startfile` |
| `/api/settings/launcher-bat` | `POST` | `_check_api_key` | Yes | `401` | **`SEC-07`:** Unquoted `%ANKERCTL_DIR%` cmd.exe injection |
| `/api/settings/mqtt` | `GET`, `POST` | `_PROTECTED_GET_PATHS` / write | Yes | `401` | **`SEC-03`, `SEC-14`:** Plaintext `mqtt_password`/`ha_token`; arbitrary `ha_base_url` `file://`/SSRF & `HA_TOKEN` exfil |
| `/api/settings/timelapse` | `GET`, `POST` | `_PROTECTED_GET_PATHS` / write | Yes | `401` | **`SEC-04`:** Unvalidated `output_dir` enables arbitrary directory targeting |
| `/api/snapshot` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Side-effect: saves & prunes disk on GET (`OPS-07`); `ffmpeg` argv (`SEC-08`) |
| `/api/timelapse-snapshot/<collection_id>` | `DELETE` | `_check_api_key` | Yes | `401` | `shutil.rmtree` inside user-configurable `output_dir` (`SEC-04`) |
| `/api/timelapse-snapshot/<collection_id>/<filename>` | `GET`, `DELETE` | Prefix / write | Yes | `401` | `realpath`-checked within `output_dir` (`SEC-04`) |
| `/api/timelapse-snapshots`, `/api/timelapses` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Lists inside `output_dir` |
| `/api/timelapse/<filename>` | `GET`, `DELETE` | Prefix / write | Yes | `401` | `realpath`-checked within `output_dir` (`SEC-04`) |
| `/api/timelapse/current/{start,dismiss,pause,resume,stop}` | `POST` | `_check_api_key` | Yes | `401` | Protected (5 routes) |
| `/ws/ctrl`, `/ws/mqtt`, `/ws/pppp-state`, `/ws/upload`, `/ws/video` | `GET` (WS) | `_validate_ws_auth` inline | Yes (post-101) | WS close | **`SEC-02`:** Completes HTTP 101 before auth; **zero `Origin` checks** (CSWSH); `isinstance(True, int)` on `/ws/ctrl` quality (`SEC-17`) |

*(Compact grouping above accounts for all 93 URL rules: 87 HTTP routes + 5 WS routes + `/static/`.)*

### 3.2 Automated Scanner Summary

| Scanner | Scope | Raw Hits | Triage / Key True Positives |
|---|---|---:|---|
| `osv-scanner 2.7.1` | Full `$WT` | 6 (3 pkgs) | **1 pinned TP:** `setuptools==84.0.0` (`GHSA-xmj3-9gf7-h52w`, CVSS 1.0, fix `84.1.0`). 2 unpinned transitive alerts (`certifi` `GHSA-6q48-6c7w-9gw2`, `idna` `GHSA-65pc-fj4g-8rjx`) already fixed in venv (`2026.11.20`, `3.20`) but lack floors in `requirements.txt`. |
| `pip-audit 2.10.1` | `requirements.txt` & venv | 1 vuln (1 skip) | Confirmed `setuptools==84.0.0` (`GHSA-xmj3-9gf7-h52w`); local `transwarp==0.12.0` skipped. |
| `bandit 1.9.4` | `ankerctl.py`, `cli/`, `libflagship/`, `web/` | 78 (5H/30M/43L) | **TPs:** `B310` (`web/__init__.py:4194`, `homeassistant.py:623` SSRF/`file://`), `B603`/`B606` (`xdg-open`, `ffmpeg`). **Protocol-bound:** 5 `B324` MD5. **FPs:** 17 `B608` (verified parameterized SQL), 7 `B104`, 4 `B108`. |
| `semgrep 1.187.0` (`p/python`, `p/flask`) | 42 Python files | 6 | 5 protocol-bound MD5; 1 FP (`cli/config.py:41` `0o700` dir chmod). |
| `gitleaks 8.30.1` (`--no-git`) | Full `$WT` | 45 | **0 production secrets.** All 45 `generic-api-key` hits are synthetic fixtures across 8 `tests/*.py` files (`test_settings_and_notifications_api.py`: 32, `test_cli_config.py`: 4, `test_web_helpers_and_api.py`: 4, 5 others: 1 each). |
| `shellcheck 0.11.0` | 4 `.sh` scripts | 13 (10W/3I) | `docker-import.sh:34,35,37` (3x `SC2086` unquoted `${CONTAINER}`); `hassio-addon/run.sh` (10x `SC2155`). |

### 3.3 Caddy / Tailnet Exposure & Commits `a8910f2` / `2d176d6` Review

- **Pre-Caddy-Auth Surface (`/api/version`, `/api/files/local`):** Caddy exempts only these two paths (`docs/operations/caddy-and-slicer-access.md:31`). Caddy normalizes `..` before matching, and Flask enforces `strict_slashes=True`. However, `GET /api/version?apikey=` silently validates candidate keys and mints a 365-day session cookie (`SEC-10`), and `/api/files/local` lacks a Caddy `request_body { max_size ... }` ceiling (`SEC-06`).
- **Sibling-Tailnet Same-Site Exposure (`SEC-02`):** Verified directly in `/usr/share/publicsuffix/public_suffix_list.dat:15936-15937`: Mozilla's PSL lists `ts.net` and `*.c.ts.net` (NOT `*.ts.net`). Therefore `<tailnet>.ts.net` is one registrable site (eTLD+1), and every other web service at `https://<other>.<tailnet>.ts.net` is **same-site**, causing browsers to attach `SameSite=Strict` cookies automatically to Caddy-exempt `POST /api/files/local` and all 5 `/ws/*` sockets.
- **Session Design (`a8910f2` & `2d176d6`):** Storing a 128-bit truncated HMAC-SHA256 fingerprint (`api_key_fp`) cleanly keeps the plaintext API key out of Flask's signed cookie and invalidates all browser sessions upon key rotation. Minor hygiene gaps: (1) 365-day sliding lifetime amplifies XSS/CSRF/cookie exposure with no UI logout button; (2) `_api_key_fingerprint` shares `app.secret_key` without a domain-separation label; (3) `_mark_session_authenticated()` does not call `session.clear()`.

### 3.4 Detailed Findings (`SEC-01` through `SEC-18`)

#### SEC-01: Stored & Reflected DOM XSS with Plaintext API-Key Escalation
- **Severity:** High *(downgraded from Critical in adversarial review: requires authenticated JSON write, literal `"` in filename on Linux/USB/MQTT, or direct navigation to proxied thumbnail — still the #1 security priority)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/filament.py:15-29,464-518`; `static/ankersrv.js:224-229,3001,3760-3764,4456-4479,5868-5878,6031,6753-6767`; `web/__init__.py:3517,4184-4214,5988-5995`.
  1. `FilamentStore.create()`/`update()` omits type/text checks on `filament_diameter` (SQLite dynamic typing stores HTML strings verbatim — verified in `:memory:` DB), which `ankersrv.js:6767` inserts unescaped into `tr.innerHTML`. `_SANITIZE_RE` (`filament.py:18`) caps at `{0,1000}`, leaving >1000-char tags intact.
  2. `escapeHtml()` (`ankersrv.js:224-229`) uses `div.appendChild(createTextNode); return div.innerHTML`, which **never escapes `"` or `'`**, enabling attribute-breakout XSS in `p.color` (`L6758`), `buildGCodeThumbnail` (`L3763`, untrusted printer/history filenames), `loadHistory` (`L4461,4468,4474`), and debug/bed attributes.
  3. `_proxy_preview_image_response()` (`web/__init__.py:4196,4212`) reflects arbitrary upstream `Content-Type` (`text/html`, `image/svg+xml`) on `ankerctl`'s origin.
  4. CSP (`web/__init__.py:5990`) permits `script-src 'self' 'unsafe-inline'` and omits `object-src`/`base-uri`/`frame-ancestors`.
  5. `GET /api/settings/camera` (`L3517`) returns plaintext `ANKERCTL_API_KEY` inside integration URLs.
- **Impact:** Arbitrary JS execution in an authenticated browser session escalates immediately to stealing `ANKERCTL_API_KEY`, HA/Apprise secrets, and issuing arbitrary `POST /api/printer/gcode` heating/motion commands.
- **Recommendation:** Fix `escapeHtml()` to escape `& < > " '` via regex, construct table/thumbnail DOM nodes via `textContent`/`setAttribute`/`addEventListener`, enforce numeric `float` + `#RRGGBB` color regex in `filament.py`, allowlist `{image/png, image/jpeg, image/webp, image/gif}` + magic bytes + `Content-Security-Policy: default-src 'none'; sandbox` on proxied thumbnails, and remove `'unsafe-inline'` from `script-src`.

#### SEC-02: Same-Site CSRF & Cross-Site WebSocket Hijacking (CSWSH) Across Tailnet Siblings
- **Severity:** High *(upheld — PSL verified directly)* | **Status:** `CONFIRMED`
- **Evidence:** `/usr/share/publicsuffix/public_suffix_list.dat:15936-15937` (`ts.net`, `*.c.ts.net`, NOT `*.ts.net`); `web/__init__.py:622,2373-2404,2406,2439,2567,2726,2748,3260,6111-6182`; `docs/operations/caddy-and-slicer-access.md:30-36`.
  Verified via `test_client()`: a cross-origin `POST /api/files/local` (`multipart/form-data`, CORS-safelisted, Caddy `basic_auth`-exempt) with `Origin: https://<pi-host>.<tailnet>.ts.net` and ONLY the session cookie passed `_check_api_key()` and reached upload handling. All 5 `@sock.route` handlers complete HTTP `101` before `_validate_ws_auth()` and perform zero `Origin` checks (enabling sibling-tailnet CSWSH with key set, or internet-wide CSWSH on unkeyed installs).
- **Impact:** Any untrusted/compromised web app on a sibling `*.<tailnet>.ts.net` tailnet node can silently upload GCode and start physical prints, toggle lights/video via `/ws/ctrl`, read telemetry/video, or trigger `GET /api/ankerctl/server/reload`.
- **Recommendation:** Enforce strict `Origin` / `Sec-Fetch-Site` host matching for cookie-authenticated writes and in a `@app.before_request` guard on `/ws/*` *before* HTTP 101 upgrade; require an explicit header (`X-Api-Key` or CSRF token) on `POST /api/files/local`.

#### SEC-03: Multi-Vector SSRF, `urllib` `file://` Scheme Abuse, and `HA_TOKEN` Exfiltration
- **Severity:** High *(upheld with caveat: `ffmpeg` HTTP HLS/concat `file://` local-file-read sub-claim **refuted** on modern `ffmpeg` >= 5.1/n9.1; HTTP SSRF, MQTT-driven `_fetch_remote_image`, `urllib` `file://`, and `HA_TOKEN` exfil all confirmed)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:4184-4202`; `web/camera.py:32-42,252-284,311-338`; `web/service/homeassistant.py:141,609-631,682`; `apprise_client.py:215-299`.
  1. `_fetch_remote_image()` (Bandit `B310`) fetches MQTT-supplied `preview_url` checking only `http(s)://`, follows 302 redirects to loopback/RFC1918/Tailscale/metadata IPs, and calls unbounded `remote.read()`.
  2. External camera `ffmpeg` commands allow direct loopback/private HTTP SSRF (verified `hit_internal` via loopback `.m3u8`) and lack explicit `-protocol_whitelist` hardening.
  3. `_ha_rest_request()` (Bandit `B310`) passes unvalidated `ha_base_url` to `urllib.request.urlopen()` (which natively supports `file://`/`ftp://`) with `Authorization: Bearer <ha_token>` and hardcodes `"verify_ssl": False` (`L682`). Updating `ha_base_url` via `POST /api/settings/mqtt` exfiltrates an env-configured `HA_TOKEN`.
  4. `POST /api/notifications/test` immediately POSTs to unsaved user-supplied `server_url`; `AppriseClient._post_with_attachments()` downloads HTTP attachments without a size cap and opens non-HTTP attachment strings as local files (`L282-288`).
- **Impact:** Internal/tailnet service scanning (e.g., localhost Caddy admin/OctoPrint/MQTT), `HA_TOKEN` theft, `file://` probing via HA REST, and unbounded memory/disk consumption.
- **Recommendation:** Centralize `validate_outbound_url()` (DNS resolution rejecting loopback/link-local/metadata IPs, redirect validation, Anker CDN allowlist for `preview_url`), cap download bytes (5 MB), pass `-protocol_whitelist http,https,tcp,tls,rtsp,rtmp,udp,rtp` to `ffmpeg`, enforce `http(s)://` on `ha_base_url`/`server_url`, and prevent API writes from redirecting env-sourced `HA_TOKEN`.

#### SEC-04: Arbitrary Filesystem Directory Targeting via Unvalidated Timelapse `output_dir`
- **Severity:** High *(upheld with caveat: requires authenticated write; `shutil.rmtree` scoped to `<output_dir>/snapshots/*`)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:3598-3628`; `web/timelapse_settings.py:48-65,90-116`; `web/service/timelapse.py:104-122,167-168,985-1028,1529`.
  `POST /api/settings/timelapse` accepts arbitrary `output_dir` (verified `"/etc"` accepted), overrides `TIMELAPSE_CAPTURES_DIR` via `Config > Env` (`OPS-10`), executes `os.makedirs`, and targets `<output_dir>` for `.mp4`/`.jpg` reads/deletes and recursive `shutil.rmtree` (for printer 0, any subdirectory under `<output_dir>/snapshots/` without a `printer_` prefix matches even with no `.meta` file).
- **Impact:** Breaks the web-API-to-host-filesystem boundary, enabling directory creation, media file exfiltration, and recursive deletion outside the captures directory.
- **Recommendation:** Make `TIMELAPSE_CAPTURES_DIR` env-only (remove writable `output_dir` from the HTTP API) or enforce `os.path.realpath()` containment beneath a fixed captures root.

#### SEC-05: Unauthenticated Metadata Leak on `GET /` & Missing Auth on `/api/files/printer` and `/api/printer/alerts`
- **Severity:** High *(upheld with caveat: mitigated on the live Pi by Caddy `basic_auth`; fully exposed on LAN/Docker installs)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:2863-2946,3311-3348,4467-4473,6001-6037`; `web/config.py:47-87`; `static/tabs/setup.html:87,176,193,697`.
  Unauthenticated `test_client()` probes with `ANKERCTL_API_KEY` configured confirmed: `GET /` (`200`) renders account email, 10-char prefixes of `user_id`/`auth_token`, full printer serial, LAN IP, Wi-Fi MAC, P2P DUID, API/P2P hosts, and `ankerctl_root` in HTML (defeating `_PROTECTED_GET_PATHS` for `/api/printers`); `GET /api/files/printer` (`200`) triggers live outbound MQTT probes and lists stored GCode filenames; `GET /api/printer/alerts` (`200`) leaks live printer alerts.
- **Impact:** Full reconnaissance of account identity, hardware identifiers (`seccode.py` uses SN + MAC), internal paths, and forced MQTT logins on unproxied installs.
- **Recommendation:** Add `"/api/files/printer"` and `"/api/printer/alerts"` to `_PROTECTED_GET_PATHS`, and omit `anker_config`/email/serials/IPs/MACs/paths from `app_root()` HTML when an API key is configured and the browser session is unauthenticated.

#### SEC-06: Pre-Auth 10 GB Werkzeug Body-Drain DoS on Caddy-Exempt `POST /api/files/local` & Post-Auth 512 MB OOM
- **Severity:** High *(upheld with caveat: directly exploitable for indefinite thread-pinning on unproxied/Docker installs; behind Caddy on the live Pi, Go's `net/http.Transport` closes upstream TCP on early `401` + `Connection: close`, preventing slowloris pinning while burst drains and post-auth 512 MB OOM remain)* | **Status:** `CONFIRMED`
- **Evidence:** `werkzeug/serving.py:303,343-368` (Werkzeug `3.1.9`); `web/__init__.py:552-564,3116-3139,3260-3308,5836`; `docs/operations/caddy-and-slicer-access.md:30-36`.
  Even when `_check_api_key()` returns `401` without reading `request.stream`, Werkzeug's `WSGIRequestHandler.run_wsgi` `finally:` drains up to `10 GB` in `10 MB` RAM reads (`self.rfile.read(10_000_000)`) with no socket timeout and unbounded threads. Loopback repro confirmed thread pinning (`2 -> 7` pinned threads) and `+19.7 MB` RSS spike on a single 50 MB 401 stream. Post-auth, `MAX_CONTENT_LENGTH=512 MB` triggers `6.89x` RAM amplification (`BUG-02`/`PERF-02`), and `/api/ankerctl/config/upload` parses up to 512 MB before checking `MAX_LOGIN_FILE_BYTES = 8 MB`.
- **Impact:** Unauthenticated or post-auth OOM/thread exhaustion on the 1 GB Pi 3B.
- **Recommendation:** Add `request_body { max_size 150MB }` (and optionally require `header X-Api-Key *`) on `/api/files/local` in `/etc/caddy/Caddyfile`; lower `UPLOAD_MAX_MB=128` on 1 GB hosts; move off Werkzeug's dev server to a bounded WSGI server; validate `request.content_length` before parsing `config/upload`.

#### SEC-07: Windows `.bat` Launcher Command Injection
- **Severity:** Medium *(downgraded from High in adversarial review — requires auth JSON POST, zero impact on Linux Pi host, requires Windows operator download + execution)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:518-549,3563-3581`. `_build_windows_launcher_bat(r"C:\ankerctl & whoami")` emits unquoted `echo %ANKERCTL_DIR%` inside `|| ( ... )`, executing `cmd.exe` metacharacters (`&`, `|`, `>`, `<`, `)`, `^`, `!`).
- **Impact:** Windows workstation command execution if `install_dir` is manipulated via XSS/social engineering.
- **Recommendation:** Reject `cmd.exe` metacharacters with a strict path allowlist regex and emit `setlocal EnableDelayedExpansion` + `echo(!ANKERCTL_DIR!`.

#### SEC-08: Plaintext `ANKERCTL_API_KEY` Leakage in Console Logs, Server Logs, Camera Settings API, and `ffmpeg` Process Arguments
- **Severity:** High *(unified from Medium to High in adversarial review to match `OPS-04`)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:49-70,567-588,3511-3526,4549,4667`; `cli/logfmt.py:45-74`; `web/notifications.py:375-384`; `web/camera.py:11-14,228-239,347-348,477`.
  Werkzeug logs `?apikey=<KEY>` unredacted into `journalctl -u ankerctl`, `ankerctl.log`, and `_ConsoleLogBuffer` (`GET /api/console/logs`), completely bypassing Caddy's redaction (`docs/operations/caddy-and-slicer-access.md:56-60`). `GET /api/settings/camera` echoes plaintext `ANKERCTL_API_KEY`. `ffmpeg` receives either `-headers X-Api-Key: ...` or `?apikey=` (`notifications.py:375-384`) on argv (visible in `/proc/<pid>/cmdline`), and `_scrub_url_credentials()` fails to strip `?apikey=`.
- **Impact:** Recovers master `ANKERCTL_API_KEY` from logs, console tab, XSS, or local `ps aux`.
- **Recommendation:** Install a root + `werkzeug` `logging.Filter` redacting `apikey=`, `/notify/<key>`, and `user:pass@`; stop returning plaintext `ANKERCTL_API_KEY` in `GET /api/settings/camera`; feed H.264 bytes to `ffmpeg` over `stdin` (`pipe:0`) instead of loopback HTTP with keys on argv.

#### SEC-09: Missing `Secure` Flag on Live HTTPS Session Cookie & Broken `SESSION_COOKIE_SECURE` Documentation
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `docs/operations/authentication-and-sessions.md:47` shows live Pi `Set-Cookie` lacks `Secure`. `documentation/SECURITY_AUDIT.md:253` wrongly instructs `SESSION_COOKIE_SECURE=True`, which Flask's `from_prefixed_env()` (`web/__init__.py:288`) ignores (verified: only lowercase `FLASK_SESSION_COOKIE_SECURE=true` sets `True`).
- **Impact:** 365-day session cookie could be sent over accidental cleartext `http://` requests.
- **Recommendation:** Set `FLASK_SESSION_COOKIE_SECURE=true` in `/etc/ankerctl.env` immediately, add explicit case-insensitive env parsing + auto-`Secure` behind trusted `X-Forwarded-Proto: https`, and fix `SECURITY_AUDIT.md`.

#### SEC-10: Caddy-Exempt `GET /api/version?apikey=` Session Minting & Unthrottled API-Key Oracle
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:3074-3082,6138-6146`. Verified via `test_client()`: `GET /api/version?apikey=<VALID>` returns `200` + `Set-Cookie: session=...` (365-day cookie), whereas an invalid key omits `Set-Cookie`. Both Caddy-exempt endpoints (`/api/version`, `/api/files/local`) lack rate limiting.
- **Impact:** Mints persistent browser sessions and verifies leaked/guessed keys without passing Caddy `basic_auth`.
- **Recommendation:** Restrict `?apikey=` session cookie minting strictly to `request.path == "/"` (never on `/api/*`).

#### SEC-11: Server-Side Desktop File Opener Execution via HTTP (`xdg-open` / `os.startfile`)
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:1538-1547,3771-3790` (`POST /api/settings/filament-service/advanced/open`) runs `subprocess.Popen(["xdg-open", str(path)])` on the server host and leaks full server paths on headless 500 errors.
- **Impact:** Spawns local GUI processes on desktop servers or probes headless host paths.
- **Recommendation:** Gate to local loopback without `X-Forwarded-For` and with `$DISPLAY`/`$WAYLAND_DISPLAY`, or replace with an in-browser JSON editor/download API.

#### SEC-12: State-Changing `GET /api/ankerctl/server/reload`, Pre-Auth `503` Ordering Leak, and Ignored Auth Return Value
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:3213-3258` (`GET` restarts all services), `L6052-6087` (`_require_printer_for_control`/`_block_unsupported_device` run *before* `_check_api_key`, returning `503` instead of `401` to unauthenticated callers), `L3904` (calls `_check_api_key()` inside handler and discards return value).
- **Impact:** Same-site GET/prefetch service disruption; pre-auth configuration state disclosure.
- **Recommendation:** Convert reload to `POST`, register `_check_api_key` first among `@app.before_request` hooks, and remove the dead inline `_check_api_key()` call at L3904.

#### SEC-13: GCode Mid-Print Motion Safety Guard Bypass
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:3794-3812,3840-3844` (`_gcode_unsafe_while_printing`). Verified programmatically: `G00 X10`, `G01 X10`, `G1X10`, `N10 G28`, `M420 S0.0`, `M112` (halt), and `M502` (factory EEPROM reset) all return `blocked=False` while printing.
- **Impact:** Bypasses mid-print crash/EEPROM interlocks via valid Marlin syntax.
- **Recommendation:** Parse canonical GCode commands with regex stripping optional `N\d+` prefixes and `*checksum` suffixes, normalizing `^([GM])0*(\d+)` and blocking `G0–G3, G28, G29, G90–G92, M18, M84, M112, M502` and `M420 S0*`.

#### SEC-14: Apprise `format_map` Template Width-DoS/Attr Traversal, Plaintext HA MQTT, and Unmasked Credential Reads
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `apprise_client.py:166-172` (verified `{filename.__class__.__name__}` -> `'str'`; width specifiers like `{filename:999999999}` allocate GBs of RAM); `homeassistant.py:181-203` (plaintext TCP MQTT without TLS option); `web/__init__.py:3446,3640` (`GET /api/settings/mqtt` and `/api/notifications/settings` return plaintext `mqtt_password`, `ha_token`, and Apprise `key`).
- **Impact:** Memory DoS via notification template, LAN credential sniffing, and secret theft via XSS/UI.
- **Recommendation:** Replace `format_map` with simple regex token substitution `re.sub(r"\{([a-zA-Z0-9_]+)\}", ...)`, add optional HA MQTT TLS, and mask write-only secrets on GET.

#### SEC-15: Dependency CVEs, Pre-Release Bootstrap Alpha, and Container Hardening Gaps
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `requirements.txt:10` pins `setuptools==84.0.0` (`GHSA-xmj3-9gf7-h52w`, fixed `84.1.0`) and lacks transitive minimum pins for `certifi>=2026.10.18` / `idna>=3.15`; `static/vendor/bootstrap-5.3.0-alpha3-dist/` ships a 2023 alpha (`CVE-2024-6485`) with `.map` files; `Dockerfile:2,21` mixes EOL `python:3.11-bullseye` with floating `python:3.11-slim` and omits `USER`; `hassio-addon/Dockerfile:1` pulls mutable upstream `django1982:latest`.
- **Impact:** Known low/frontend CVEs, supply-chain drift, and HA add-on missing fork security fixes.
- **Recommendation:** Bump `setuptools>=84.1.0` (or remove `pip`/`setuptools` from runtime `requirements.txt`), add transitive floors, upgrade Bootstrap to latest stable `5.3.x`, and pin matching Bookworm base digests.

#### SEC-16: Secret File TOCTOU Permissions, World-Readable Offline TLS Key, and `docker-import.sh` Hygiene
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:5778-5779` (`flask_secret.key`) and `cli/config.py:96-97` write under default umask before `chmod(0o600)` (mitigated by `0o700` parent dir); `offline/setup-certs.sh:32` runs `chmod 644 server-key.pem` (world-readable private key); `docker-import.sh:34-37` leaks `/tmp/login.json`, passes `-k`, and has 3 `SC2086` unquoted vars.
- **Impact:** Local permission weaknesses on multi-user hosts and credential leftovers in container `/tmp`.
- **Recommendation:** Use `os.open(..., 0o600)` / `NamedTemporaryFile` + `os.replace`, `chmod 600 ca-key.pem` / `chmod 640 server-key.pem`, and harden `docker-import.sh`.

#### SEC-17: Log Viewer Missing `.log` Suffix, `str(exc)` Leakage (`M2` Regression), `ExitOnExceptionHandler` Thread Crash, and Minor Hygiene
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:** `/api/debug/logs/<filename>` (`web/__init__.py:5883-5907`) lacks `.log` suffix validation; 50+ handlers return raw `str(exc)` regressing `SECURITY_AUDIT.md` M2; `cli/config.py:245-253` `log.critical()` kills Flask worker threads; `/ws/ctrl` (`L2798`) accepts `bool` for `isinstance(v, int)`; `_api_key_fingerprint` lacks domain separation and `_mark_session_authenticated` omits `session.clear()`.
- **Impact:** Internal error disclosure, abrupt request drops on failed config import, minor defense-in-depth gaps.
- **Recommendation:** Enforce `.log` suffix, return generic `5xx` messages while logging with `log.exception()`, drop `log.critical()` in library code, reject `bool` in `/ws/ctrl`, add HMAC domain separator + `session.clear()`.

#### SEC-18: Protocol-Mandated Cryptographic Constraints & Verified Positive Controls
- **Severity:** Info | **Status:** `CONFIRMED`
- **Evidence:** Hardcoded MQTT AES-256-CBC IV `3DPrintAnkerMake` (`megajank.py:25-30`), hardcoded login-cache AES-ECB key (`logincache.py:10`), 5 protocol-bound MD5 usages (`httpapi.py`, `ppppapi.py`, `seccode.py`), and Docker `network_mode: host` are mandated by AnkerMake's protocol. Positive controls verified: `_safe_same_site_redirect_target()` blocks open redirects (`//`, `/\`, `javascript:`); constant-time key/fingerprint checks; zero `pickle`/`yaml.load`/`eval`/`exec`/`|safe`; all 17 Bandit `B608` SQL warnings verified safe; `__type__` JSON deserialization allowlisted; zero real secrets in git.
- **Recommendation:** Annotate protocol-bound MD5 calls with `usedforsecurity=False` and replace `random.getrandbits(64)` (`cli/pppp.py:285`) with `secrets.randbits(64)`.

### 3.5 Verification of `documentation/SECURITY_AUDIT.md` Claims

| Audit ID | Claimed Status (2026-02-17) | Verified Reality at `2d176d6` | Verdict |
|---|---|---|---|
| **K1** | Optional API key; GET open, POST protected | Superseded by 26+ `_PROTECTED_GET_PATHS`, but `GET /`, `/api/files/printer`, and `/api/printer/alerts` still leak (`SEC-05`) | **Partially Stale / Gap** |
| **K2, H1, H2, M3, M5** | Config `0o700`, `secrets.randbelow`, `/ws/ctrl` `isinstance`, MQTT checksum `ValueError`, mutable default fixed | Verified intact (minor TOCTOU on secret files `SEC-16`; `bool` is `int` on `/ws/ctrl` `SEC-17`) | **Verified Fixed** |
| **M1** | Docker runs as non-root `ankerctl` | `Dockerfile` lacks `USER`; starts as `root` then drops via `gosu` (`entrypoint.sh`) | **Partially Inaccurate** |
| **M2** | Errors do not leak internal details | 50+ handlers in `web/__init__.py` return raw `str(exc)` (`SEC-17`) | **Regressed** |
| **M4** | `UPLOAD_MAX_MB=512` limit | Bypassed by pre-auth Werkzeug drain; 512 MB OOMs 1 GB Pi (`SEC-06`/`BUG-02`) | **Insufficient on Pi 3B** |
| **AR1** | WebSockets unauthenticated | All 5 WS routes now call `_validate_ws_auth()`, but none check `Origin` (`SEC-02`) | **Stale** |
| **AR2** | `?apikey=` only in server logs | Also leaks into `_ConsoleLogBuffer` (`/api/console/logs`) & `ankerctl.log` despite Caddy redaction (`SEC-08`/`OPS-04`) | **Understated** |
| **AR3** | `SameSite=Strict` blocks CSRF | **False for sibling tailnet hosts** under PSL `ts.net` (`SEC-02`) | **Incorrect for Tailnet** |
| **AR4** | 144-bit key resists brute force | Generated key is `token_hex(16)` = 128 bits (`ankerctl.py:767`); `/api/version?apikey=` acts as oracle (`SEC-10`) | **Partially Inaccurate** |
| **AR5** | Reverse-proxy users set `SESSION_COOKIE_SECURE=True` | **Broken:** ignored by Flask; must be `FLASK_SESSION_COOKIE_SECURE=true` (`SEC-09`) | **Broken Guidance** |

---

## Viewpoint 4: Performance and Profiling

Live profiling and isolated micro-benchmarking on the x86_64 audit workstation (Intel i9-10850K, CPython 3.11.15, zero-`tracemalloc` clean subprocesses for headline RSS/wall time plus `tracemalloc` and `pyinstrument 5.1.4` for attribution) uncovered **two critical Raspberry Pi 3B failure modes** on GCode upload (`PERF-01`, `PERF-02`) and **one high-severity CPU bottleneck** saturating a full Pi 3B core during 720p H.264 video streaming (`PERF-03`), alongside **8 Medium** and **3 Low** findings (post-adversarial calibration). Full raw benchmark tables, `EXPLAIN QUERY PLAN` results, and reproduction commands appear in [Appendix A](#appendix-a-benchmarks-and-profiling).

### 4.1 Raspberry Pi 3B Scaling Model

| Factor | x86_64 Audit Host (i9-10850K) | Raspberry Pi 3B (BCM2837, Cortex-A53 @ 1.2 GHz, `armv7l`) | Scaling Multiplier |
|---|---|---|---|
| Single-core Python CPU | 4-wide OoO @ 4.8–5.2 GHz | 2-wide in-order @ 1.2 GHz | **8x–15x slower (~10x midpoint)** |
| Large memcpy (>L2 cache) | ~25–35 GB/s (20 MiB L3) | ~0.5–1.0 GB/s (512 KiB L2, LPDDR2) | **25x–50x slower** |
| Available RAM headroom | 39 GiB free / 62 GiB total | **~600–700 MiB** safe ceiling (1 GiB total minus OS + GPU + Tailscale + Caddy) | 32-bit pointers reduce Python object overhead ~30–40%, still OOM-prone |
| Storage latency / wear | NVMe SSD | UHS-I microSD (finite flash endurance) | **5x–20x slower random I/O** |

### 4.2 Detailed Findings (`PERF-01` through `PERF-14`)

#### PERF-01: Quadratic `O(N^2)` `cli.util.split_chunks()` Copies ~40 GiB of RAM for a 50 MiB Upload
- **Severity:** Critical *(upheld; overlaps `BUG-02`/`OPS-02`)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/util.py:120-126`, invoked on every upload at `cli/pppp.py:340`. `while data: res.append(data[:chunksize]); data = data[chunksize:]` copies `~40.0 GiB` over 1,600 iterations for 50 MiB (`~160 GiB` for 100 MiB). Clean zero-`tracemalloc` measurements (`bench_protocol.py` / `bench_memory_clean.py`): `10 MiB = 93.87 ms`, `20 MiB = 1,164.38 ms`, **`50 MiB = 14,332.72 ms`** (`15,687 ms` / `+99.97 MiB` traced). An `O(N)` comprehension runs in **`27.86 ms`** (**514x faster**); zero-copy `memoryview` runs in **`0.17 ms`** (**84,310x faster**).
- **Impact:** On a Pi 3B (~0.5–1.0 GB/s DRAM copy bandwidth), a 50 MiB upload stalls for **~40–80+ seconds** at 100% CPU before transmitting the first UDP packet, tripping slicer and Caddy proxy timeouts.
- **Recommendation:** Replace `split_chunks` with indexed slicing `[data[i:i + chunksize] for i in range(0, len(data), chunksize)]` and iterate lazily via `memoryview` / file handle in `cli/pppp.py:340`.

#### PERF-02: `6.89x` Peak RAM Amplification on GCode Upload + Archive Risks OOM-Kill on 1 GB Pi 3B
- **Severity:** Critical *(upheld; overlaps `BUG-02`/`OPS-02`)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/filetransfer.py:48,68-70,97,105`; `web/service/history.py:262-275`; `cli/util.py:217-371`.
  `raw = fd.read()` plus four sequential full-file `.decode().splitlines()` passes (`extract_layer_count`, `extract_filament_info`, `patch_gcode_time`, `extract_gcode_thumbnail` — materializing ~1.5M Python `str` objects for 50 MiB) spike clean zero-`tracemalloc` `VmHWM` from `56.2 MiB` to **`194.07 MiB` (+137.87 MiB, `6.89x`) for 20 MiB** and **`400.80 MiB` (+344.52 MiB, `6.89x`) for 50 MiB** (`18.19 s` CPU+disk on i9; 25 MiB 4-pass metadata CPU = `833.74 ms` -> ~8.3 s on Pi 3B).
- **Impact:** A 100 MiB GCode file (20% of default `UPLOAD_MAX_MB=512`) pushes a 1 GB Pi 3B past 900 MiB total RAM even with 32-bit pointer savings (~4.5–5.5x), causing Linux OOM-kill or microSD swap thrashing.
- **Recommendation:** Stream uploads to disk, scan only the first 256 KiB (header/thumbnail/`G28`) and last 128 KiB (Orca/Prusa footer comments) using `bytes` scanning, compute MD5 incrementally, and splice `;TIME:` without full-file UTF-8 decode. Reduces peak delta from `+345 MiB` to `< 2 MiB` and metadata CPU from `1.77 s` to `< 15 ms`.

#### PERF-03: Unconditional Packet Re-Parsing, Eager Debug Formatting, and 8-Channel Polling in PPPP Hot Path
- **Severity:** High *(upheld)* | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/ppppapi.py:486-509,596-608`; `web/service/pppp.py:471-476`.
  `send()` executes `msg = Message.parse(resp)[0]; log.debug(f"TX  --> {str(msg)[:128]}")` unconditionally even at `WARNING` level (**`8.508 us` vs `0.824 us`, `10.3x` slower** on 1 KB `PktDrw`; **`6.520 us`, `6.5x` slower** on `PktDrwAck`). `recv()` runs `gettimeout`/`settimeout`x2 + eager `str(msg)` (**`6.416 us` vs `2.456 us`, `2.61x` slower**). `api.poll()` polls all 8 channels (`8.01 us`/call) on every packet in the 4,096-packet drain loop. Full loopback `PPPPService._attempt_run()` at 720p H.264 rate (1,500 pkt/s + ACKs) burned **`10.56%` of 1 i9 core** (`73.27 us`/pkt).
- **Impact:** Projects to **~85–100%+ of one Cortex-A53 core** on Pi 3B solely for UDP RX + DRW ACK during 720p camera streaming, starving XZYH parsing/WebSockets/`ffmpeg` and contributing to video stalls.
- **Recommendation:** Guard `log.debug` with `if log.isEnabledFor(log.DEBUG):` and log `pkt` directly (delete `Message.parse(resp)` in `send()`); cache `_sock_timeout` to avoid redundant `settimeout` calls; fast-return `[]` in `Channel.poll()` when `not self.txqueue and not self.backlog`. Expected **3–4x** PPPP CPU reduction.

#### PERF-04: Uncached `BaseConfigManager.load()` & Eager Throwaway `Config()` Defaults Cause 1–4 Disk Reads Per HTTP Request
- **Severity:** Medium *(downgraded from High in adversarial review: `~8–12 ms` q5s on Pi 3B = `~0.2%` of 1 core on a page-cached 2 KB file)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/config.py:76-107`; `web/__init__.py:6064-6087`; `pyinstrument` profiles.
  `AnkerConfigManager.open()` eagerly builds `default=Config(account=None, printers=[])` (invoking `PlatformDirs` + ~25 `os.getenv` calls) before loading disk JSON. Polled q5s, `GET /api/printer/runtime-state` (`0.794 ms` median) executes **3 `default.json` loads + 6 `Config` inits** (**66.3%** of request CPU). `GET /api/history` and `/api/settings/filament-service` run 2 loads each; even unauthenticated `401 POST /api/files/local` reads `default.json` first via `_block_unsupported_device`.
- **Impact:** Avoidable CPU churn and pre-auth config deserialization.
- **Recommendation:** Use a lazy `default_factory` in `BaseConfigManager`, cache parsed `default.json` by `(st_mtime_ns, st_size)`, memoize `_requested_printer_index()` on `flask.g`, and run `_check_api_key` before `_block_unsupported_device`.

#### PERF-05: Dead `user_agents` Import (`30.2%` of `import web`) and Eager `flask` Import in `cli/util.py`
- **Severity:** Low *(downgraded from High in adversarial review: one-time ~1.2 s boot delay + 3.2 MiB RSS = 0.3% of 1 GB RAM on a 24/7 daemon)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:259` imports `user_agent_parse` with **zero callers** anywhere in the repo (`requirements.txt:15`, `ankerctl.spec:22`), costing **`112.91 ms`** clean (`97.3–117.9 ms` in `ua_parser_builtins.regexes`, **`30.2%` of `import web` `373.58 ms`**) and `+3.22 MiB` RSS (90.1% of compiled regex heap). `cli/util.py:9` imports `flask` at top level solely for 4-line `http_abort()`, adding `66.12 ms` and `+14.48 MiB` RSS to every CLI command (`ankerctl.py --help` median `397.01 ms`).
- **Impact:** Slower startup and CLI responsiveness; wasted 3.2 MiB RSS.
- **Recommendation:** Delete `user_agents` from `web/__init__.py:259`, `requirements.txt`, and `ankerctl.spec`; move `http_abort()` to `web/util.py` (or lazy-import `flask`).

#### PERF-06: `PrintHistory._decorate_entry()` `os.path.realpath()` Syscall Storm (55–89% of `/api/history` Latency)
- **Severity:** Medium *(downgraded from High in adversarial review: user-triggered History tab click only, ~40–90 ms on Pi 3B, zero SD writes)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/history.py:286-303,354-375`. Every archived row triggers 4x `os.path.realpath()` + 2x `os.path.exists()` (300 syscalls per 50-row page; 3,000 for `limit=500`). `GET /api/history` median `3.943 ms`, p95 `8.772 ms`; `pyinstrument` shows `_decorate_entry` = **62.4%** of handler CPU (`realpath` alone **55.3%**, **11.5x** SQLite's `3.2%`); direct DB bench: `3.512 ms` (archived) vs `0.400 ms` (unarchived) = **88.6%** filesystem overhead.
- **Impact:** Slow History pagination under cold dentry cache or SD-card I/O contention.
- **Recommendation:** Cache `os.path.realpath(self._archive_dir)` once at init and snapshot `existing_files = set(os.listdir(self._archive_dir))` once per `get_history()` call (**~5–8x faster**).

#### PERF-07: SQLite Temp B-Tree Sort, Redundant Index, Full Table Scans in `_prune()`, and Unthrottled Prune Threads
- **Severity:** Medium *(downgraded from High in adversarial review: 1.64 MiB WAL over 50 prints spans weeks of 3D printing = ~50–100 KB/day, negligible vs logs/archives/snapshots)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/history.py:192-203,232-249,424-527,651-743`. `EXPLAIN QUERY PLAN` confirms `get_history(printer_index=0)` runs `MULTI-INDEX OR` + `USE TEMP B-TREE FOR ORDER BY` (`0.400 -> 1.448 ms` from 500 to 5,000 rows, `3.62x`); `get_count(printer_index=0)` scales `8.83x`; `_prune()` runs 3 full `SCAN print_history` queries (`0.252 -> 1.216 ms`); `idx_task_id` is redundant with `idx_print_history_task_printer`; spawning a `history-prune` thread on every `record_start()` yields `+1.64–2.12 MiB` WAL growth across 50 start/finish pairs and `record_finish` contention (`0.324 -> 0.970 ms`).
- **Impact:** Linear query slowdown if history cap is raised and unnecessary background prune lock contention.
- **Recommendation:** Add composite index `(printer_index, id DESC)`, drop redundant `idx_task_id`, add `started_at` and partial `WHERE status='started'` indexes, rewrite `_prune()` using an `O(log N)` cutoff subquery, throttle pruning (e.g., hourly), and skip `conn.commit()` on read-only queries.

#### PERF-08: `ppcs_crc16()` Recompiles `crcmod.mkCrcFun` Lookup Table on Every 32 KB Block
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/util.py:22-24` invokes `crcmod.mkCrcFun(0x11021, ...)` inside the function body on every `Aabb` frame. Benchmarked on 32 KB: **`223.83 us/op`** vs **`63.96 us/op`** precompiled (**3.50x faster**, saving `~5–7 s` CPU on Pi 3B per 50 MB upload).
- **Recommendation:** Hoist `_PPCS_CRC16 = crcmod.mkCrcFun(0x11021, rev=False, initCrc=0x0000, xorOut=0x0000)` to module level.

#### PERF-09: `Channel.poll()` Uses `O(N)` `list.pop(0)` on `backlog` / `txqueue` and Linear `list` Membership on `acks`
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/ppppapi.py:149-150,169,249-267`. Draining `backlog` scales `436.48 ms` (10 MiB) -> `3,271.18 ms` (50 MiB, `7.49x` for `5x` size). Mitigated during standard 32 KB `pppp_send_file` calls (`<=33` backlog entries), but affects direct multi-MB callers and steady retransmit overhead. *(Positive verification: `Wire` via `bytearray` + `Condition` outperformed `multiprocessing.Pipe` at `34.76 ms` vs `44.43 ms` wall and `34.87 ms` vs `60.39 ms` CPU for 10,000x 1 KB chunks.)*
- **Recommendation:** Use `collections.deque` for `backlog`, `heapq` for `txqueue`, and `set(acks)` in `rx_ack()`.

#### PERF-10: Idle Service Thread Wakeups, Polling Loops, and Per-Tab Multi-WebSocket Thread Fan-Out
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/lib/service.py:286` (`idle(timeout=0.1)` in `RunState.Stopped` wakes 4 stopped services **38.0 times/s**); `PPPPService` (`_min_iteration_sec=0.0`) verified **not** to busy-spin while blocking (`10 iter/s`, `0.18%` CPU) but lacks a 1 ms guard if socket becomes non-blocking; each open browser tab holds 4–5 persistent Werkzeug OS threads (`/ws/*`) waking at 1 Hz; `timelapse.py:391,403` and `notifications.py:263` poll with `time.sleep(0.1)` instead of `VideoQueue._frame_event`.
- **Recommendation:** Use `self.idle(timeout=None)` in `RunState.Stopped`, replace `0.1 s` sleep loops with `await_recent_frame()`, add a `1 ms` fast-return guard in `PPPPService`, and consider multiplexing non-video WebSockets.

#### PERF-11: Redundant Per-Request Work on `GET /` and Idle `GET /api/console/logs` Polls
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:92-124,220-252,336-355,2925,2932`. `GET /` (`1.979 ms`, 201 KB HTML) re-runs `json.dumps(country_codes)` (`5.1%` CPU) and uncached `shutil.which("ffmpeg")` (`5.0%` CPU) on every request; idle `GET /api/console/logs?after=1999` (`0.303 ms`, polled q2s) copies and scans all 2,000 deque entries (**73.0%** of handler CPU) to return `[]`.
- **Recommendation:** Add an `O(1)` `last_id <= after_id` fast-path in `_ConsoleLogBuffer.snapshot()` / `_PrinterAlertBuffer.snapshot()`, cache `_ffmpeg_path()`, and pre-serialize `_COUNTRY_CODES_JSON` at module load.

#### PERF-12: Frontend (`static/ankersrv.js`) Unthrottled Background Polling, DOM-Allocating `escapeHtml`, and Unconditional Chart.js Redraws
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `static/ankersrv.js:224-229,381-384,1791-1830,4302-4312`. 13 `setInterval` timers run with zero `document.hidden` throttling (**0.95 HTTP req/s per open tab indefinitely**); `escapeHtml()` allocates a DOM element + text node per call (800 DOM allocs per 400-line console `innerHTML` rebuild); Chart.js rebuilds 5 arrays up to 3,600 points every 2 s even with zero new samples or hidden tab; 62.5 Hz `videoPump` uses `Array.shift()`. *(Confirmed `ArrayBuffer.slice(0)` is already fixed and double `JSON.parse` occurs only on the first WS message.)*
- **Recommendation:** Pause/backoff timers when `document.hidden`, use a 5-char regex `escapeHtml`, append console lines incrementally via `textContent`, dirty-flag Chart.js updates with `update("none")`, use a ring-buffer index in `videoPump`, and enable `encode zstd gzip` in Caddy.

#### PERF-13: Unshared Per-Client `ffmpeg` MJPEG Transcodes & Uncapped `libx264` Timelapse Assembly on Pi 3B
- **Severity:** Low *(High if MJPEG streaming or timelapse is actively enabled on Pi 3B)* | **Status:** `CONFIRMED` (code structure) / `SUSPECTED` (exact Pi 3B fps/timeout)
- **Evidence:** `web/camera.py:341-367`, `web/__init__.py:4626-4728` spawn an independent 720p `ffmpeg` transcoder per `/api/camera/stream` viewer; `web/service/timelapse.py:1289-1301` uses default `libx264 -preset medium`, uncapped threads, and `timeout=120`; `_write_meta` rewrites JSON on every frame and `list_snapshots()` calls `os.stat()` on every archived `.jpg` every 15 s.
- **Recommendation:** Share one per-printer MJPEG broadcaster (`FEAT-06`), pass `-preset veryfast -threads 2` with configurable timeout (`>=300 s`), and cache immutable archived snapshot folder stats.

#### PERF-14: Minor Protocol/Crypto Micro-Inefficiencies (`xor_bytes`, Per-Packet `AES.new`, `Aabb` CRC Concat)
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/megajank.py:11-31,45-49` (`xor_bytes` pure-Python loop `3.93 us` = 18–26% of `MqttMsg.parse` `22.15 us` / `pack` `15.22 us`); `Aabb.pack_with_crc` (`pppp.py:362`) allocates a 32 KB concat copy. Negligible at real MQTT rates (<0.05% Pi 3B CPU).
- **Recommendation:** Opportunistic cleanup only (low priority relative to `PERF-01`–`PERF-08`).

---

## Viewpoint 5: Code Quality and Maintainability

`ankerctl` has accumulated severe structural debt in the web and UI layers without automated lint or type checks. While average cyclomatic complexity across all 1,219 analyzed blocks is `4.15 (A)`, four core Python files sit at Radon Maintainability Index **`0.00 (C)`**, `MqttQueue._handle_notification` reaches **`CC = 104 (F)`**, type annotation coverage is **`0.9%`**, and copy-pasted SQLite/ffmpeg logic has already caused real bug-fix divergence. Post-adversarial calibration yields **`0 Critical`, `0 High`, `10 Medium`, `5 Low`, `1 Info`** (`16` findings).

### 5.1 Ruff 0.17.6 Static Lint Breakdown (`--isolated`)

| Pass / Scope | Total Hits | Top Rule Counts | Highest-Signal Actionable Hits |
|---|---:|---|---|
| **Ruff 0.17.6 Default** — Full Repo | **567** | `BLE001` (130), `I001` (97), `LOG015` (93), `F401` (34), `S110` (33), `SIM117` (18), `PLW1508` (17), `PLR2044` (16) | **1 `F821`** (`ankerctl.py:705` `UnboundLocalError`), 17 `PLW1508` non-string `os.getenv` defaults, 6 `SIM115` unclosed file handles, 1 `E722` bare except (`examples/`), 1 `G010` (`log.warn`) |
| **Ruff 0.17.6 Default** — Hand-Written Runtime Core | **375** | `BLE001` (101), `LOG015` (93), `I001` (37), `S110` (26), `PLW1508` (17), `SIM117` (16), `F401` (13) | 0 `F811`, 0 `B006`, 0 `B023`; 23 hits in generated `libflagship/{pppp,mqtt,amtypes}.py` |
| **Classic Pyflakes/Pycodestyle** (`--select E4,E7,E9,F`) — Full Repo | **350** | `F405` (224, **100% generated**), `E402` (75; 73 runtime core), `F401` (34), `F841` (6), `F541` (3), `E721` (2), `E741` (2), `F403` (2 gen), `E722` (1), `F821` (1) | 93 hand-written runtime hits vs 229 noise hits in generated files via `import *` |
| **Extended (`--select B,C90,SIM,PIE,PERF`)** — Runtime Core | **143** | `C901` (39), `SIM105` (38), `SIM117` (16), `B904` (12), `SIM102` (8), `PERF401` (6), `SIM115` (6), `SIM108` (5), `B007` (5), `SIM114` (4) | 39 functions exceed McCabe CC 10; 12 lost exception chains (`B904`); 6 non-context-managed opens (`SIM115`) |

### 5.2 Complexity Hotspots (`radon cc` & `radon mi`) & Frontend Structure

Runtime Python raw metrics: `22,042 LOC`, `17,483 SLOC`, `14,597 LLOC`, `5%` comment ratio. Grade distribution across 1,009 hand-written blocks: `A: 725 (71.9%)`, `B: 192 (19.0%)`, `C: 78 (7.7%)`, `D: 10 (1.0%)`, `E: 3 (0.3%)`, `F: 1 (0.1%)`.

#### Lowest Maintainability Index (`radon mi -s`)

| File | MI Score (Grade) | LOC | SLOC | Comments |
|---|---:|---:|---:|---:|
| `web/__init__.py` | **0.00 (C)** | 6,182 | 4,952 | 150 |
| `web/service/mqtt.py` | **0.00 (C)** | 2,111 | 1,784 | 54 |
| `web/service/timelapse.py` | **0.00 (C)** | 1,581 | 1,321 | 40 |
| `web/service/video.py` | **0.00 (C)** | 812 | 685 | 15 |
| `web/camera.py` | **9.08 (B)** | 508 | 430 | 0 |
| `web/service/history.py` | **9.19 (B)** | 860 | 693 | 38 |
| `web/lib/service.py` | **10.38 (B)** | 644 | 511 | 23 |

#### Top 15 Cyclomatic Complexity Hotspots (`radon cc -s -a`)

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
| 15 | `web/__init__.py:5752-5836`, `6112-6182`, `2749-2810`, `web/camera.py:105-159` | `webserver`, `_check_api_key`, `ctrl`, `resolve_camera_settings` | **20 (C)** | 55–85 |

*(Frontend `static/ankersrv.js`: **7,226 LOC** inside one `$(function () { ... })` closure with 194 functions, 58 `fetch()` calls, max indentation 44 spaces, 118 lines >= 28 spaces; largest functions `_renderFilaments` 104 LOC, `timelapseSelectSnapshot` 93 LOC, `bedLevelCompare` 92 LOC.)*

### 5.3 Concrete Decomposition Proposal for `web/__init__.py` (6,182 LOC) & Secondary Monoliths

AST analysis of `web/__init__.py` catalogs **218 top-level functions**, **10 nested dev-mode routes**, **6 classes**, **73 module globals**, **87 HTTP routes**, **5 WebSocket routes**, and **5 Flask hooks**. Across `tests/`, **195 `monkeypatch`/`mock.patch` calls** target `web`/`app` (**47 targeting 22 private `web._*` symbols**), so extraction must preserve compatibility facades during incremental migration.

| Proposed Target Module | Moved AST LOC | Funcs | Routes | Ownership |
|---|---:|---:|---:|---|
| `web/filament_swap.py` | ~1,041 | 50 | 0 | Swap state lock/registry, constants, thermal/motion wait loops, `_run_legacy_swap_unload` (211 LOC) & `_load` (104 LOC) |
| `web/services_registry.py` | ~639 | 37 | 0 | Per-printer service naming, `borrow_*`/`stream_*`, `_requested_printer_index`, PPPP probe scheduler, `register_services` |
| `web/printer_ops.py` | ~427 | 14 | 0 | Z-offset helpers, GCode guard, bed-leveling & printer report MQTT readers |
| `web/routes/filaments.py` (`filaments_bp`) | ~422 | 12 | 12 | `/api/filaments*` CRUD & swap endpoints |
| `web/routes/config.py` (`config_bp`) | ~390 | 13 | 11 | `/`, `/api/health`, `/api/version`, `/api/printers*`, `/api/ankerctl/config/*`, `/api/ankerctl/server/reload` |
| `web/routes/settings.py` (`settings_bp`) | ~343 | 18 | 14 | `/api/notifications/*`, `/api/settings/*`, `_build_windows_launcher_bat` |
| `web/routes/ws.py` | ~311 | 5 | 5 | All 5 `@sock.route` handlers (split probe evaluator out of `pppp_state`) |
| `web/auth.py` | ~246 | 9 | 0 | `_PROTECTED_GET_PATHS`, HMAC fingerprint, session helpers, `_check_api_key`, `_validate_ws_auth`, security headers |
| `web/logging_buffers.py` | ~243 | 4 | 0 | `_AccessLogNoiseFilter`, `_ConsoleLogBuffer`, `_PrinterAlertBuffer` |
| `web/routes/camera.py` (`camera_bp`) + merge into `web/camera.py` | ~399 | 14 | 4 | `/video`, `/api/camera/{frame,stream}`, `/api/snapshot` + single owner for `_ffmpeg_path`, `_local_web_host_port`, snapshot helpers |
| `web/routes/files.py` (`files_bp`) | ~216 | 8 | 4 | `/api/files/{local,printer,printer/thumbnail,printer/print}` & preview proxy |
| `web/routes/printer.py` (`printer_bp`) | ~209 | 14 | 14 | `/api/printer/*`, `/api/mqtt/reconnect` |
| `web/routes/history.py` (`history_bp`) | ~196 | 5 | 5 | `/api/history*` |
| `web/routes/timelapse.py` (`timelapse_bp`) | ~168 | 12 | 12 | `/api/timelapse*` & `/api/timelapse-snapshot*` |
| `web/routes/debug.py` (`debug_bp`) | ~145 | 11 | 11 | `/api/console/logs` + 10 `/api/debug/*` routes gated dynamically by `app.config["DEV_MODE"]` (eliminates 12 `importlib.reload(web)` calls!) |
| `web/__init__.py` (remaining core) | ~189 | 2 | 0 | `create_app()` factory + default `app = create_app()`, `webserver()`, typed `AppState` in `app.extensions["ankerctl"]`, compat re-exports |

**Safe 7-step extraction order (green `make check` on every PR):** (1) Leaf pure helpers & logging buffers -> (2) `web/auth.py` -> (3) Dynamic `debug_bp` (eliminates `importlib.reload(web)`) -> (4) Camera/ffmpeg unification into `web/camera.py` + `camera_bp` (updating 18 ffmpeg test patches in lockstep) -> (5) `web/filament_swap.py` + `filaments_bp` -> (6) Remaining domain Blueprints one PR at a time (preserving `url_for("app_root")`) -> (7) `create_app()` factory + shared `tests/conftest.py` fixtures.

**Secondary monolith splits:**
- **`static/ankersrv.js` (7,226 LOC):** Zero-build native ES modules (`<script type="module" src="/static/js/main.js">`, already CSP-allowed) into 13 domain modules (`api.js`, `ui.js`, `camera.js`, `ws.js`, `printer.js`, `bed-level.js`, `gcode.js`, `temp-chart.js`, `history.js`, `timelapse.js`, `settings.js`, `filaments.js`, dynamically imported `debug.js`).
- **`web/service/mqtt.py` (2,111 LOC):** Split stateless decoders (`mqtt_decoders.py`), print lifecycle (`mqtt_print_lifecycle.py` — dropping `CC=104` to `~12–15`), and stored-file helpers (`mqtt_stored_files.py`).
- **`web/service/timelapse.py` (1,581 LOC):** Split filesystem/metadata store (`timelapse_store.py`) and ffmpeg encoder (`timelapse_encoder.py`) from the capture loop.

### 5.4 Type Annotation Coverage (`ast` Scan)

Across **971** hand-written runtime functions/methods: **9 (0.9%)** fully annotated, **11 (1.1%)** return-annotated, **43/1,267 (3.4%)** parameters annotated (`ankerctl.py` and hand-written `libflagship/` are at **0.0%**).

### 5.5 Detailed Findings (`QUAL-01` through `QUAL-16`)

#### QUAL-01: Unbound Exception Variable `E` in `ankerctl.py` Login Error Handler (`F821`)
- **Severity:** Low *(downgraded from High in adversarial review to unify with `BUG-24` — CLI-only error branch right before `SystemExit(127)`)* | **Status:** `CONFIRMED`
- **Evidence:** `ankerctl.py:688-706` (`ruff`: `ankerctl.py:705:50: F821 Undefined name 'E'`). Raises `UnboundLocalError` on any non-CAPTCHA `APIError` in `ankerctl config login`.
- **Recommendation:** Capture `last_error = E` inside `except` and add a CLI test in `tests/test_ankerctl_cli.py`.

#### QUAL-02: Four `MI = 0.00` Python Monoliths and 7,226-LOC Frontend Closure
- **Severity:** Medium *(downgraded from High in adversarial review; unified with `ARCH-03`)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py` (6,182 LOC, `MI=0.00`), `web/service/mqtt.py` (2,111 LOC, `MI=0.00`), `web/service/timelapse.py` (1,581 LOC, `MI=0.00`), `web/service/video.py` (812 LOC, `MI=0.00`), `static/ankersrv.js` (7,226 LOC single closure).
- **Recommendation:** Execute the incremental Blueprint and ES-module plans in Section 5.3.

#### QUAL-03: Extreme Cyclomatic Complexity Hotspots (`CC = 104` Grade F, Three Grade E)
- **Severity:** Medium *(downgraded from High in adversarial review — behavioral bugs inside `mqtt.py` tracked separately)* | **Status:** `CONFIRMED`
- **Evidence:** `MqttQueue._handle_notification` (`web/service/mqtt.py:1350-1626`, `CC=104 F`, 277 LOC, 3x copy-pasted print-completion sequences with mismatched call ordering at `L1455,1595,1610`), `pppp_state` (`CC=39 E`), `_forward_to_ha` (`CC=36 E`), `VideoQueue.worker_run` (`CC=31 E`), plus 10 Grade D functions.
- **Recommendation:** Dispatch `_handle_notification` by `commandType`, deduplicate print completion into `_finalize_completed_print()`, and enforce a `C901` ceiling (`<=15`) for new code in Ruff.

#### QUAL-04: Copy-Pasted SQLite Boilerplate Caused Concurrency Fix Divergence in `FilamentStore`
- **Severity:** Medium *(downgraded from High in adversarial review to match `BUG-06`/`OPS-18`)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/history.py:84-162` vs `web/service/filament.py:304-380`: near-identical connection/WAL/recovery boilerplate diverged when commit `1856632` locked `PrintHistory._connect()` but not `FilamentStore._connect()`, while `FilamentStore._init_db()` holds `self._lock` and `PrintHistory._init_db()` does not.
- **Recommendation:** Extract a shared `web/lib/sqlite_store.py` base class owning WAL setup, locked `_connect()`, safe `close()`, and non-destructive corruption handling.

#### QUAL-05: Duplicated Camera/ffmpeg Snapshot Plumbing Caused `api_key` URL Exposure and Port Divergence
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `web/notifications.py:375-384` omits `extra_headers` (leaking `?apikey=` on `ffmpeg` argv unlike `web/__init__.py:4549` and `timelapse.py:826`); `timelapse.py:820-823` ignores `app.config["port"]` (breaking CLI `--port`); `_resolve_ffmpeg_path` wraps `web._ffmpeg_path` forcing 18 test monkeypatches; MJPEG framing duplicated at `web/__init__.py:4679` and `4713`.
- **Recommendation:** Consolidate `ffmpeg_path()`, `local_web_host_port()`, `create_temp_snapshot_file()`, and automatic `X-Api-Key` header/stdin streaming inside `web/camera.py`.

#### QUAL-06: Broad Exception Swallowing (`BLE001`/`S110`) and Lost Exception Chains (`B904`)
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** Hand-written runtime core has `101 BLE001`, `26 S110` (`try-except-pass`), `1 S112`, `12 B904` (missing `from err`/`from None`), and `1 E722` (`examples/test_print_control.py:30`).
- **Recommendation:** Narrow cleanup handlers to specific exceptions (`contextlib.suppress`), log unexpected errors at `DEBUG`/`WARNING`, and add `from err` to all 12 `B904` sites.

#### QUAL-07: Invalid `os.getenv` Non-String Defaults (`PLW1508`), Crash-Prone Env Parsing, and Inconsistent Booleans
- **Severity:** Medium *(unified with `OPS-11`)* | **Status:** `CONFIRMED`
- **Evidence:** 17 `PLW1508` hits (`cli/model.py:55-91`, `web/__init__.py:1135-1148` import-time `int()`/`float()`, `ankerctl.py:111`); `ANKERCTL_DEV_MODE` checks `== "true"` only (`web/__init__.py:5833`) while `cli/model.py` accepts `("true","1","yes")`.
- **Recommendation:** Centralize `env_bool`/`env_int`/`env_float` in `cli/util.py` with string/`None` defaults and warning fallbacks.

#### QUAL-08: Frontend `fetch()` Duplication and HTTP/2 Blank `statusText` Error Bug
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** Across 58 `fetch()` calls in `static/ankersrv.js`, 4 incompatible error idioms exist; `L2342` displays `HTTP Error ${resp.status}: ${resp.statusText}` (blank over HTTP/2 Caddy) and `L5433/5509/5916` fall back to empty `resp.statusText` on non-JSON proxy errors; 13 callers omit `resp.ok` checks.
- **Recommendation:** Route all 58 calls through a shared `apiFetch()` helper parsing `data?.error || resp.statusText || \`HTTP ${resp.status}\``.

#### QUAL-09: Root-Logger Overuse (`LOG015`), Deprecated `log.warn`, and Paho Callback API v1 Warnings
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** 93 `LOG015` hits across 8 runtime modules using `import logging as log`; `"pppp"` missing from `cli/logfmt.py:58-64`; `libflagship/ppppapi.py:185` uses `log.warn` (`G010`); `web/service/homeassistant.py:183` emits 9 `DeprecationWarning`s every pytest run.
- **Recommendation:** Use `logging.getLogger(__name__)` across all 8 files, add `"pppp": "pppp.log"` to `cli/logfmt.py`, replace `log.warn`, and migrate to `CallbackAPIVersion.VERSION2`.

#### QUAL-10: Obsolete, Conflicting, and Unenforced Linter/Formatter Configs + CI `pytest` Drift
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** Five unenforced config files (`.pep8` for unreferenced `pycodestyle`, `.prettierrc` with unused `jsxSingleQuote`, `.hintrc` for Webhint, minimal `.editorconfig`, `pyproject.toml` with no `[tool.ruff]`); zero Python/JS lint checks in `Makefile` or `ci.yml`; `ci.yml:54` pins `pytest==8.4.2` vs `requirements-dev.txt:2` (`9.1.1`).
- **Recommendation:** Add `[tool.ruff]` to `pyproject.toml` (excluding generated files), run `ruff check` + `node --check static/ankersrv.js` in `make check` and CI, remove obsolete `.pep8`/`.hintrc`, and align `pytest` versions.

#### QUAL-11: Test Suite Maintainability Hazards (15 Skipped Stubs, Tautological Mock Test, 12x Reloads, Slow Sleeps, `.tmp/` Mutation)
- **Severity:** Medium | **Status:** `CONFIRMED`
- **Evidence:** `tests/test_security_validation.py:109-131` (`test_filament_profile_name_sql_injection`) mocks `FilamentStore` with `Mock()` and asserts the mock returns its own `return_value` without touching SQLite; 15 `_pending_security_coverage` skips; 12 `importlib.reload(web_module)` calls; 14 copies of `FakeConfigManager` + 6 copies of `_install_*_state`; 2 slow tests take **12.62 s / 23.24 s (54.3%)** (`test_snapshot_route_reports_expected_error_paths` sleeps 8.46 s); `tests/test_camera_helpers.py:23` writes into tracked `Path(".tmp")`.
- **Recommendation:** Test real SQLite in `test_filament_profile_name_sql_injection`, share fixtures in `tests/conftest.py`, use `tmp_path` in `test_camera_helpers.py`, and mock `_prewarm_video_service`/sleeps in the 2 slow tests.

#### QUAL-12: Near-Zero Type Annotation Coverage and Fragile `v.type == ...` Introspection (`E721`)
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:** 0.9% fully typed functions; `cli/model.py:141,153` compares `v.type == bytes` / `datetime`, which breaks under `from __future__ import annotations` or PEP 649 stringification.
- **Recommendation:** Use `typing.get_type_hints(cls)` + `is` checks in `cli/model.py` and annotate new/extracted modules incrementally.

#### QUAL-13: File-Descriptor Hygiene (`SIM115`), Mutable Class Defaults (`RUF012`), and Dead Variables (`F841`/`F401`)
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/pktdump.py:16` has no `close()`; `apprise_client.py:266,277,286` manually manages handles instead of `ExitStack`; `RUF012` on `AnkerHTTPApi.hosts` and `_ConsoleLogFormatter._MARKS`; unused `stale_probe_success` (`web/__init__.py:2663`) and `PktSessionReady` (`ppppapi.py:440`); 13 unused imports (`F401`) in runtime core.
- **Recommendation:** Add `PacketWriter.close()`, use `ExitStack`, annotate `ClassVar`, and clean dead vars/imports.

#### QUAL-14: Mixed German/English Comments, Config Docs, and Duplicated Roadmap Files
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:** `.env.example` has 31 German lines mixed with English; `CODE_REVIEW_REPORT.md`, `documentation/SECURITY_AUDIT.md`, and `documentation/PROGRESS.md` are German; `IMPLEMENTATION_PLAN.md:26` mixes German heading in an English file.
- **Recommendation:** Translate `.env.example` to English and archive historical German review/progress files under `docs/history/`.

#### QUAL-15: Tracked Binary/Temp Artifacts in Git and Pervasive `E402` Out-of-Order Imports
- **Severity:** Low | **Status:** `CONFIRMED`
- **Evidence:** `ankernet_probe.obj` (966 KB COFF) + 8 `.tmp/tmp*.jpg` files committed; 73 `E402` runtime-core hits (`web/__init__.py` 26, `ankerctl.py` 19).
- **Recommendation:** Remove tracked build/temp artifacts (`ARCH-08`) and restore top-of-file imports during Blueprint extraction.

#### QUAL-16: Generated `libflagship/` Modules Emit 229 Classic Ruff Diagnostics via `import *`
- **Severity:** Info | **Status:** `CONFIRMED`
- **Evidence:** `libflagship/{pppp,mqtt,amtypes}.py` emit `224 F405`, `2 F403`, `3 F401`, `16 PLR2044`, creating 65% linter noise if unconfigured.
- **Recommendation:** Exclude the 3 generated files in `[tool.ruff]` and optionally replace `import *` in `templates/python/`.

---

## Viewpoint 6: Operations and Deployment

`ankerctl`'s feature surface has outgrown its operational hardening for unattended Raspberry Pi 3B / `systemd` / microSD deployments. Read-only code inspection and sandbox reproductions confirmed **24 operational findings** (**2 Critical**, **8 High**, **10 Medium**, **3 Low**, **1 Info** after adversarial calibration), led by silent SQLite database deletion on transient `OperationalError` (`OPS-01`), the `O(N^2)` + `6.89x` RAM upload blowup (`OPS-02`), missing `SIGTERM` handling under `systemd` (`OPS-03`), `?apikey=` log leakage bypassing Caddy redaction (`OPS-04`), unbounded SD-card growth (`OPS-06`), `GET /api/snapshot` evicting timelapses on Home Assistant polling (`OPS-07`), and inverted `Config > Env` precedence (`OPS-10`).

### 6.1 Packaging & Runtime Matrix

| Deployment Target | Runtime / Base | Signal Handling | Health / Watchdog | Key Operational Blockers |
|---|---|---|---|---|
| **Bare-metal / Pi 3B `systemd`** (no unit file in repo) | Python >=3.10 (Pi: 3.11.2), Werkzeug dev server (`app.run`) | **No `SIGTERM` handler**: only `atexit` (`web/lib/service.py:390`) | `/api/health` (unauthed 200), no `sd_notify` | `OPS-01`, `OPS-02`, `OPS-03`, `OPS-04`, `OPS-05`, `OPS-06`, `OPS-16`, `OPS-18` |
| **Docker / Compose** (`Dockerfile`, `docker-compose.yaml`) | Build: `python:3.11-bullseye`; Runtime: `python:3.11-slim` + `ffmpeg` + `gosu` | `STOPSIGNAL SIGINT` workaround (`Dockerfile:57`) + `exec gosu` | `HEALTHCHECK` `/api/health` q30s | `CMD --host 0.0.0.0` overrides `FLASK_HOST` (`OPS-12`); base mismatch, no `.dockerignore`, un-chowned config mount, no `build:` in compose (`OPS-15`); broken `docker-import.sh` (`OPS-12`) |
| **Offline MQTT Stack** (`docker-compose_offline.yaml`) | `eclipse-mosquitto:2` + `django01982/ankerctl:local` (host net) | Same as Docker | `mosquitto_sub --insecure` on `127.0.0.1:8789` | `allow_anonymous true` on `0.0.0.0:8789`, `chmod 644 server-key.pem`, 365 d cert, `log_type all` (`OPS-19`, `OPS-06`) |
| **Home Assistant Add-on** (`hassio-addon/`) | `FROM ghcr.io/django1982/ankermake-m5-protocol:latest` (**upstream!**) | `exec /app/entrypoint.sh` -> `gosu` | `watchdog: http://[HOST]:4470/api/health` (hardcoded port) | Pulls upstream `django1982` (`OPS-13`); `full_access: true`, unmasked secrets, startup `chown -R /data` (`OPS-14`); UI edits ignored after first save (`OPS-10`) |
| **PyInstaller Bundles** (`packaging/pyinstaller/`) | Python 3.11, `pyinstaller<7` (no Linux ARM) | Same as bare metal | None | Smoke test runs `--help` only (never imports `web`); no `ffmpeg` (`OPS-23`) |
| **GitHub Actions CI/CD** (`.github/workflows/`) | CI: Py 3.10 & 3.13 (omits 3.11!); Release: Py 3.11 + QEMU multi-arch | N/A | N/A | `update-ha-config` pushes to `master` instead of `main`; release skips tests (`OPS-13`); `pytest==8.4.2` drift (`OPS-21`) |

### 6.2 Raspberry Pi 3B Memory & SD-Card Risk Matrix (1 GB RAM, microSD)

| Workload / Storage Path | Resource Behavior | Pruning / Cap | Pi 3B Risk |
|---|---|---|---|
| Baseline OS + Tailscale + Caddy + idle `ankerctl` | ~220–320 MB system + ~60–110 MB `ankerctl` (~600–700 MB headroom) | Stream queues bounded (`30`/`500`/`500`), console `2000` lines | Low |
| **GCode upload / reprint (`UPLOAD_MAX_MB=512`)** | **`6.89x` RAM** (`400.8 MiB` peak for 50 MiB) + `O(N^2)` copy (`~40–80+ s` Pi stall) | Default `512 MB` far exceeds 1 GB RAM | **Critical (`OPS-02`)** |
| `ffmpeg` MJPEG (`/api/camera/stream`) & timelapse (`libx264 medium`) | ~60–120 MB/viewer; ~150–300 MB + 400% CPU for assembly (`timeout=120`) | No shared transcoder; no `-threads` cap | **High if enabled (`OPS-17`)** |
| `ANKERCTL_LOG_DIR/*.log` (6 files) | Every component line written twice (`propagate=True`) via `FileHandler` | **NONE** (no `RotatingFileHandler`) | **High (`OPS-06`)** |
| `~/.config/ankerctl/gcode_archive/` | Full GCode stored on every print upload (no deduplication) | Count/age only (`500` rows / `90 d` -> **10–25 GB**) | **High (`OPS-06`)** |
| `captures/snapshots/` via `GET /api/snapshot` | Every GET creates dir + JPEG + `.meta` + `rmtree` prune | Shares `TIMELAPSE_MAX_VIDEOS=10` (evicts timelapses in ~100 s of HA polling!) | **High (`OPS-07`)** |
| `captures/snapshots/` raw timelapse JPGs | Raw JPGs retained after MP4 assembly (10x 12 h prints ~= **2.2 GB**) + `.meta` rewrite q30s | Count cap (`10`, disabled if `0`) | **High (`OPS-06`)** |
| `$ANKERCTL_LOG_DIR/bed_leveling/*.bed` & offline `mosquitto.log` | Unpruned `.bed` files; Mosquitto `log_type all` | **NONE** | Low (`.bed`) / **High** (offline Mosquitto) |
| `history.db` & `filament.db` (SQLite WAL) | Writes on print start/finish/fail + manual CRUD (`synchronous=NORMAL`) | History `500` rows / `90 d` | Low wear; **Critical data loss on `OperationalError` (`OPS-01`)** |

### 6.3 Environment Variable Surface Summary (62 Live Variables + 1 Dead)

Programmatic extraction across all 44 non-test Python files reconciled **62 live app variables** (plus Flask's wildcard `FLASK_*` via `app.config.from_prefixed_env()`):
- **23 live env vars missing from `.env.example`** (despite `README.md:186` calling it "authoritative"): `PRINTER_INDEX`, `FLASK_PERMANENT_SESSION_LIFETIME`, `UPLOAD_MAX_FORM_MEMORY_KB`, `UPLOAD_MAX_FORM_PARTS`, `ANKERCTL_MQTT_CA_CERT`, `ANKERCTL_CONSOLE_BUFFER_LINES`, `ANKERCTL_PRINTER_ALERT_BUFFER_SIZE`, `HA_BASE_URL`, `HA_TOKEN`, and all 14 `FILAMENT_*` vars.
- **1 dead documented variable:** `ANKERCTL_PRINT_CONTROLS=1` (`.env.example:62`, 0 occurrences in code).
- **Precedence split:** `ANKERCTL_API_KEY`, `UPLOAD_RATE_MBPS`, `APPRISE_*`, `HA_BASE_URL`, `HA_TOKEN` enforce **`Env > Config`**, whereas `TIMELAPSE_*` (7 vars), `HA_MQTT_*` (6 vars), and config-backed `FILAMENT_*` (8 vars) enforce **`Config > Env`** (silently ignoring `.env`/HA edits once `default.json` exists, `OPS-10`).
- **5 incompatible boolean parsers:** `== "true"` only (`ANKERCTL_DEV_MODE`), `("true","1","yes")` (`cli/model.py`), `("true","1","yes","on")` (`timelapse_settings.py`), `{"1","true","yes","on","y","t"}` (`apprise_client.py`), and `{"true","True","1"}` (`cli/util.py`).
- **Doc/default conflicts:** `TIMELAPSE_CAPTURES_DIR` defaults to `<config_root>/captures` (not `/captures` as documented); `APPRISE_SNAPSHOT_QUALITY=sd` silently falls back to `hd` (`web/notifications.py:25-28`); `.env.example`/`README.md` claim sessions reset without `FLASK_SECRET_KEY` despite `flask_secret.key` persistence (`web/__init__.py:5775`).

### 6.4 Detailed Findings (`OPS-01` through `OPS-24`)

#### OPS-01: Destructive SQLite "Corruption" Recovery Deletes Valid Databases on Transient `OperationalError` Without Backup
- **Severity:** Critical *(upheld with caveat in adversarial review: startup `_init_db()` only, but silent permanent DB destruction from transient Pi faults justifies Critical)* | **Status:** `CONFIRMED`
- **Evidence:** `web/service/history.py:84-103,120-130`; `web/service/filament.py:340-359,361-380`.
  Both `_init_db()` methods catch `sqlite3.DatabaseError` and immediately `os.unlink()` `history.db`/`filament.db` (plus `-wal`/`-shm`) with **no backup**. Because `issubclass(sqlite3.OperationalError, sqlite3.DatabaseError)` is `True`, transient lock (`database is locked`), read-only permissions, or disk-full (`database or disk is full`) faults trigger total DB deletion. Reproduced (`$SCRATCH/vp6/verify_more.py`): reopening a `0444` DB wiped valid `history.db` rows and custom `filament.db` profiles cleanly to empty defaults.
- **Impact:** Any transient SD-card, permissions, lock, or disk-full fault at startup permanently destroys all print history and custom filament profiles.
- **Recommendation:** Only treat genuine corruption (`exc.sqlite_errorcode in (SQLITE_CORRUPT, SQLITE_NOTADB)` or failed `PRAGMA quick_check`, excluding `OperationalError`) as corrupt; rename aside to `<db>.corrupt-<ts>` instead of `os.unlink()`; fail fast on `OperationalError`.

#### OPS-02: `O(N^2)` Upload Copy & 6.5–6.89x RAM Amplification Threatens OOM-Kill on 1 GB Pi 3B
- **Severity:** Critical *(upheld; overlaps `BUG-02`/`PERF-01`/`PERF-02`)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/util.py:120-126`; `web/service/filetransfer.py:47-147`; `web/__init__.py:555,4966-4987`. Measured 20 MiB upload: `130.3 MiB` Python heap / `194.1 MiB` clean `VmHWM` (`50 MiB`: `400.8 MiB` `VmHWM`, `14.33 s` in `split_chunks`).
- **Recommendation:** Fix `split_chunks` with `memoryview`, stream uploads & single-pass header/footer scan from disk, and immediately lower `UPLOAD_MAX_MB=128` in `/etc/ankerctl.env` on the Pi 3B.

#### OPS-03: No `SIGTERM` Handler — `systemd stop/restart` Bypasses `ServiceManager.atexit()` and Leaves Handles Unclosed
- **Severity:** High *(downgraded from Critical in adversarial review: SQLite WAL is ACID crash-safe against abrupt termination and systemd's default `KillMode=control-group` reaps child `ffmpeg`, while `KillSignal=SIGINT` immediately mitigates)* | **Status:** `CONFIRMED`
- **Evidence:** Zero `signal.signal` / `SIGTERM` occurrences across all 44 Python files (`Dockerfile:57` hacked around this with `STOPSIGNAL SIGINT`). `ServiceManager.atexit()` (`web/lib/service.py:390`) never runs on `SIGTERM`, and even on `SIGINT`, `await_stopped()`/`join()` (`L428,136`) has no timeout. `PrintHistory.close()` (`history.py:154`) and `FilamentStore.close()` (`filament.py:330`) have **zero callers anywhere in the repo**; `MqttQueue.worker_stop()` omits `client._mqtt.disconnect()`.
- **Impact:** Every `sudo systemctl restart ankerctl` fails to send `PktClose`/`CLOSE_LIVE`/HA `"offline"`, wedging the printer's single PPPP session slot for 30–60 s and delaying HA offline state until LWT timeout.
- **Recommendation:** Register a `signal.SIGTERM` handler in `web.webserver()` with bounded service shutdown timeouts, close SQLite DBs + MQTT client cleanly on shutdown, and add `KillSignal=SIGINT` + `TimeoutStopSec=15` to `ankerctl.service` immediately.

#### OPS-04: Plaintext API Keys, Apprise Keys, and `user_id` Leak Into Logs, `/api/console/logs`, and `ffmpeg` Argv
- **Severity:** High *(upheld; unifies `SEC-08`)* | **Status:** `CONFIRMED`
- **Evidence:** Reproduced (`$SCRATCH/vp6/verify_findings.py` & `verify_more.py`):
  1. Werkzeug logs `GET /?apikey=<KEY>` and `/video?...&apikey=<KEY>` unredacted through `_AccessLogNoiseFilter` (`web/__init__.py:49-69`) into `journalctl -u ankerctl`, `ankerctl.log`, and `/api/console/logs`, defeating Caddy's log redaction (`docs/operations/caddy-and-slicer-access.md:56-60`).
  2. `web/notifications.py:375-384` passes `api_key` without `extra_headers`, putting `?apikey=` on `ffmpeg`'s argv, and `web/camera.py:11-14` (`_scrub_url_credentials`) fails to scrub `?apikey=`.
  3. `apprise_client.py:240-243` logs `/notify/<APPRISE_KEY>` verbatim on `RequestException`.
  4. `libflagship/httpapi.py:36-38` omits `"user_id"` from `_SENSITIVE_JSON_KEYS` despite `user_id` acting as the MQTT password.
- **Recommendation:** Install a root + `werkzeug` redacting `logging.Filter` for `apikey=`, `/notify/<key>`, and `user:pass@`; fix `notifications.py` + `_scrub_url_credentials()`; add `"user_id"` to `_SENSITIVE_JSON_KEYS`.

#### OPS-05: Werkzeug Dev Server in Production Without `ProxyFix` or `SESSION_COOKIE_SECURE`
- **Severity:** Medium *(downgraded from High in adversarial review — Werkzeug DoS counted in `SEC-06`; remaining gaps align with `SEC-09` and `FEAT-03`)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:5836` (`app.run`), zero `ProxyFix` usage, `web/__init__.py:2911-2916` hardcodes `:80` when host omits port, `L3513` emits `http://` integration URLs behind HTTPS Caddy, and live Pi cookie lacks `Secure` (`docs/operations/authentication-and-sessions.md:47`).
- **Recommendation:** Set `FLASK_SESSION_COOKIE_SECURE=true` in `/etc/ankerctl.env` today, add opt-in `ANKERCTL_TRUST_PROXY_HOPS` (`ProxyFix`), and evaluate a bounded single-process production WSGI server (`waitress` / `gunicorn --worker-class gthread --workers 1`).

#### OPS-06: Unbounded SD-Card Disk Growth Vectors
- **Severity:** High *(upheld)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/logfmt.py:53,68-71` (6 unrotated `FileHandler`s with `propagate=True` double-writing every component line); `web/service/history.py:232-284` (no byte quota on `gcode_archive/` — 500x 20–50 MB = 10–25 GB); `web/service/timelapse.py:861,950,1172-1191` (keeps all raw JPGs after MP4 assembly ~2.2 GB + rewrites `.meta` every 30 s; `TIMELAPSE_MAX_VIDEOS=0` disables all pruning); `web/__init__.py:4060-4071` (unpruned `.bed` files); `offline/mosquitto/config/mosquitto.conf:12-14` (`log_type all`).
- **Impact:** Fills a 16–32 GB Pi microSD card, cascading directly into `OPS-01` (SQLite `OperationalError: disk full` -> DB wipe!).
- **Recommendation:** Switch `cli/logfmt.py` to `RotatingFileHandler`, add byte quotas (`PRINT_HISTORY_MAX_ARCHIVE_MB`, `TIMELAPSE_MAX_STORAGE_MB`), allow discarding raw JPGs post-MP4, cap `.bed` files, and avoid `ANKERCTL_LOG_DIR` on the Pi until rotation lands.

#### OPS-07: `GET /api/snapshot` Mutates Disk and Evicts Archived Timelapse Collections on Home Assistant Polls
- **Severity:** High *(upheld with caveat: triggers when HA MJPEG `still_image_url` or an authenticated poller hits `GET /api/snapshot`)* | **Status:** `CONFIRMED`
- **Evidence:** `web/__init__.py:4731-4787` (`GET /api/snapshot` unconditionally calls `timelapse.save_manual_snapshot()` at L4771); `web/service/timelapse.py:1108-1160` (`_prune_old_snapshot_collections()` counts manual snapshots and timelapse frame collections together against `max_videos=10` and runs `shutil.rmtree`); `web/service/homeassistant.py:557,564,606,680` publishes `/api/snapshot` as HA's camera image URL.
- **Impact:** Violates HTTP GET idempotency; 10 HA dashboard polls (~100 s) permanently delete all archived timelapse snapshot collections while thrashing microSD flash and spawning `ffmpeg` every 10 s.
- **Recommendation:** Make snapshot archival opt-in (`POST /api/snapshot` or `?save=1` from the UI button) and separate manual-snapshot retention from timelapse collections.

#### OPS-08: `ExitOnExceptionHandler` Breaks Corrupt-Config Recovery Into Crash-Loops & Kills Web Requests
- **Severity:** High *(upheld; overlaps `BUG-09`)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/logfmt.py:37-42`, `cli/config.py:84-91,245-253`, `web/__init__.py:3136`. Reproduced: corrupt `default.json` exits `127` *before* `path.rename(corrupt_path)`.
- **Recommendation:** Disable `ExitOnExceptionHandler` in webserver mode and rename corrupt files before logging at `ERROR`.

#### OPS-09: Config Re-Login Wipes 5/7 User Preference Groups & `attempt_config_upgrade()` Double-Fails
- **Severity:** High *(upheld; overlaps `BUG-10`)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/config.py:288-323`. Reproduced: `merge_config_preferences()` wipes `timelapse`, `home_assistant`, `filament_service` (`all_metal_hotend`), `camera`, and `active_printer_index`; `attempt_config_upgrade()` re-raises `KeyError` at L320.
- **Recommendation:** Preserve all 7 `Config` preference fields and read raw JSON dict inside `attempt_config_upgrade()`.

#### OPS-10: Inverted `Config > Env` Precedence Silently Ignores `.env`, `/etc/ankerctl.env`, and HA Add-on Option Edits
- **Severity:** High *(upheld)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/model.py:52-94,108-123,250-272`. Reproduced: once `default.json` exists, setting `TIMELAPSE_ENABLED=true`, `HA_MQTT_ENABLED=true`, or `HA_MQTT_HOST=<lan-ip>` in env has **zero effect** because `default.json` shadows env vars.
- **Recommendation:** Give explicitly set env vars (`name in os.environ`) precedence over `default.json` across all subsystems and flag env-overridden fields read-only in the UI.

#### OPS-11: 18 Unprotected `int()`/`float()` Env Parsers & Empty `FLASK_PERMANENT_SESSION_LIFETIME` HTTP 500
- **Severity:** Medium *(downgraded from High in adversarial review; unified with `QUAL-07`)* | **Status:** `CONFIRMED`
- **Evidence:** `cli/model.py:55-92` (9 vars), `web/__init__.py:1135-1148` (7 import-time vars), `history.py:61-62` (2 vars) raise `ValueError` on `""`/non-numeric env values; `FLASK_PERMANENT_SESSION_LIFETIME=""` stores `str` via `from_prefixed_env()` and returns HTTP 500 `TypeError` on login (reproduced).
- **Recommendation:** Route all numeric env vars (including `FLASK_PERMANENT_SESSION_LIFETIME`) through shared safe `_env_int`/`_env_float` helpers.

#### OPS-12: Docker `CMD --host 0.0.0.0` Silently Overrides `FLASK_HOST=127.0.0.1` + Broken `docker-import.sh`
- **Severity:** High *(upheld with caveat: affects Docker users; overlaps `ARCH-04`)* | **Status:** `CONFIRMED`
- **Evidence:** `Dockerfile:63` & `docker-compose_offline.yaml:54` pass CLI `--host 0.0.0.0`, overriding `envvar="FLASK_HOST"` (`ankerctl.py:797`) and exposing port 4470 to the LAN under `network_mode: host` even when `.env` sets `FLASK_HOST=127.0.0.1`. `docker-import.sh:30-38` runs as `root` (writing `/root/.config/`), fails on `user_info`, passes `-k`, and never deletes `/tmp/login.json`.
- **Recommendation:** Use `ENV FLASK_HOST=0.0.0.0` instead of `CMD --host 0.0.0.0`, and fix `docker-import.sh` (`-u ankerctl`, drop `-k`, consistent temp file + cleanup).

#### OPS-13 through OPS-24 (Medium / Low / Info Operations Summary)
- **OPS-13 [Medium, CONFIRMED]:** Release workflow checks out `ref: master` (fork uses `main`), runs no `pytest` gate, omits `GIT_COMMIT` build-arg, and HA add-on still pulls `ghcr.io/django1982/...` (`build-and-publish.yml:13-287`, `hassio-addon/config.yaml:18`, `Dockerfile:1`). **Fix:** Target `main`, add `checks` job dependency, pass `GIT_COMMIT`, retarget HA images to `doublegate`.
- **OPS-14 [Medium, CONFIRMED]:** HA add-on sets `full_access: true` (`hassio-addon/config.yaml:15`), leaves `flask_secret_key`/`ankerctl_api_key` unmasked (`str?` vs `password?`), hardcodes watchdog port `4470` (`L31`), and runs recursive `chown -R ankerctl:ankerctl /data` on every start (`run.sh:45`). **Fix:** Remove `full_access`, mask secret fields, use `[PORT:4470]`, scope `chown` to mismatched files.
- **OPS-15 [Medium, CONFIRMED]:** `Dockerfile` mixes EOL `python:3.11-bullseye` (stage 1) with floating `python:3.11-slim` (stage 2), has no `.dockerignore` (shipping `.git`/`.env`/`login.json`/`*.obj` to build context), omits `/home/ankerctl/.config/ankerctl` from `entrypoint.sh` `chown`, pins `pip`/`setuptools` in runtime `requirements.txt`, and `docker-compose.yaml` lacks `build: .`. **Fix:** Pin matching Bookworm stages, add `.dockerignore`, drop `pip`/`setuptools` from `requirements.txt`, fix `entrypoint.sh` and `docker-compose.yaml`.
- **OPS-16 [Medium, CONFIRMED]:** `cli/config.py:93-98` uses thread-shared `tmp-<pid>` with `write_text()` before `chmod(0o600)` and zero `fsync`; `flask_secret.key` (`web/__init__.py:5776-5781`) falls back to ephemeral key silently if 0-byte after power loss. **Fix:** Shared `RLock` + `NamedTemporaryFile(0o600)` + `fsync` + `os.replace` + regenerate empty `flask_secret.key`.
- **OPS-17 [Medium, CONFIRMED]:** Timelapse assembly (`timelapse.py:1289-1301`) uses uncapped `libx264 -preset medium` + 120 s timeout; `timelapse.py:820-823` & `homeassistant.py:553-590` read env instead of `app.config["port"]` and emit `127.0.0.1` URLs to remote HA (`L603` unquoted `api_key`, `L682` `verify_ssl: False`). **Fix:** Configurable `-preset veryfast -threads 2` + >=300 s timeout, read `app.config["port"]`, add `ANKERCTL_PUBLIC_URL`.
- **OPS-18 [Medium, CONFIRMED]:** No systemd unit template in repo, no `sqlite3.Connection.backup()` backup/export command (hot `cp`/`rsync` of WAL DBs is unsafe), `FilamentStore._connect()` lock parity (`BUG-06`), and `filament.py:422-432` sets `user_version = 1` even if `ALTER TABLE` fails. **Fix:** Ship `packaging/systemd/ankerctl.service.example`, add `ankerctl config backup`, abort `user_version` bump on failed migration.
- **OPS-19 [Medium, CONFIRMED]:** Offline Mosquitto binds anonymous `0.0.0.0:8789`, `offline/setup-certs.sh:32` sets `chmod 644 server-key.pem` (world-readable private key) and 365-day server cert with no renewal flag. **Fix:** `chmod 600`/`640` keys, add `--renew`, document firewall/auth, reduce `log_type`.
- **OPS-20 [Medium, CONFIRMED]:** Config surface drift (23 missing `.env.example` vars, dead `ANKERCTL_PRINT_CONTROLS`, 5 bool parsers, `APPRISE_SNAPSHOT_QUALITY=sd` & `TIMELAPSE_CAPTURES_DIR` & `FLASK_SECRET_KEY` doc conflicts). **Fix:** Single `cli/env.py` parser registry and synced English `.env.example`.
- **OPS-21 [Low, CONFIRMED]:** `.github/workflows/ci.yml` tests Python 3.10 & 3.13 (omitting production 3.11), pins `pytest==8.4.2`, never smoke-tests Docker `/api/health`, and `.github/dependabot.yml` omits `docker`. **Fix:** Add Python 3.11, install `requirements-dev.txt`, add container smoke test and `docker` Dependabot.
- **OPS-22 [Low, CONFIRMED]:** `ssl/ankermake-mqtt.crt` is a 100-year self-signed leaf cert (`Jun 2022`–`May 2122`, no `Basic Constraints`, pinned at `mqttapi.py:80-84` — fragile on cloud cert rotation); `mqttapi.py:76` uses deprecated paho v1; `httpapi.py:239` lacks `settimeout()`. **Fix:** Document cert-override recovery, migrate to paho v2, set 5 s socket timeout.
- **OPS-23 [Low, CONFIRMED]:** PyInstaller omits Linux ARM, only smoke-tests `--help` (never imports `web`), and release source zips ship 966 KB `ankernet_probe.obj`. **Fix:** Add `web` + `/api/health` smoke test and remove binary artifacts.
- **OPS-24 [Info, CONFIRMED]:** Headless `xdg-open` (`POST /api/settings/filament-service/advanced/open`) and state-mutating `GET /api/ankerctl/server/reload` (see `SEC-11`/`SEC-12`).

---

## Viewpoint 7: Feature Enhancements

Comparing `doublegate/ankermake-m5-protocol` (`2d176d6`) against local tracking branches, live GitHub activity on `Django1982`, `Ankermgmt`, and `anselor`, modern slicer/companion APIs (OctoPrint & Moonraker), and Raspberry Pi 3B + Caddy operational constraints yields **15 concrete, prioritized enhancement proposals (`FEAT-01` through `FEAT-15`)**.

### 7.1 Upstream Fork & Branch Comparison (Live GitHub Snapshot, 2026-11-28)

- **Local tracking branches (`django/codex/add-fan-telemetry`, `django/fix/forward-to-ha-phantom-complete`, `django/fix/mqtt-cpu-hotloop`, `upstream/*` `anselor`):** All already merged or superseded in `2d176d6`.
- **Live `Django1982/ankermake-m5-protocol` (`master` @ `0c34c9e`, 3 commits ahead of our `51ef4d9` baseline):**
  - Merged [PR #110](https://github.com/Django1982/ankermake-m5-protocol/pull/110) (`0c34c9e`, multi-printer UDP port isolation + IP/DUID reply filtering — note `ufw` firewall trade-off vs fixed `:32108`) plus dependency PRs #111/#112.
  - **4 high-value open PRs fixing confirmed bugs still present in `2d176d6`:**
    - [PR #128](https://github.com/Django1982/ankermake-m5-protocol/pull/128): Fixes `HomeAssistantService.update_state()` dropping pre-connect state (`BUG-08`), reports `mqtt_connected` on first message, wires `pppp_connected` from `PPPPService`.
    - [PR #126](https://github.com/Django1982/ankermake-m5-protocol/pull/126) ([Issue #125](https://github.com/Django1982/ankermake-m5-protocol/issues/125)): Preserves `PREPARING`/`PRE_PRINT` across silent-watchdog reconnects during heat-up (`900 s`) + `300 s` `progress=100` grace to prevent phantom print completions.
    - [PR #124](https://github.com/Django1982/ankermake-m5-protocol/pull/124) ([Issue #123](https://github.com/Django1982/ankermake-m5-protocol/issues/123)): Keeps HA MQTT bridge online during silent-printer watchdog restarts, stopping all HA entities from flapping `unavailable` every ~6.5 min when idle.
    - [PR #114](https://github.com/Django1982/ankermake-m5-protocol/pull/114): Fixes offline Mosquitto TLS healthcheck (`--cafile`), `extra_hosts`, leftover German `"Punkt"` string (`static/ankersrv.js:1670`), and M5C offline MQTT docs.
  - Other open PRs: [PR #115](https://github.com/Django1982/ankermake-m5-protocol/pull/115) (5 AnkerMake PLA+ profiles), [PR #121](https://github.com/Django1982/ankermake-m5-protocol/pull/121) (multi-camera viewer + separated status badges + LAN discovery fallback).
- **Original `Ankermgmt/ankermake-m5-protocol`:** Unmerged [PR #115](https://github.com/Ankermgmt/ankermake-m5-protocol/pull/115) (`chrivers/webserver-mainsail-rpc`) and [PR #124](https://github.com/Ankermgmt/ankermake-m5-protocol/pull/124) provide a Moonraker JSON-RPC/REST prototype and multi-slicer GCode metadata parsers.

### 7.2 Slicer & Companion API Compatibility Matrix (OctoPrint vs Moonraker vs `ankerctl`)

| Capability | OctoPrint API | Moonraker API | `ankerctl` (`2d176d6`) | Clients Expecting It |
|---|---|---|---|---|
| **Version / Handshake** | `GET /api/version`, `GET /api/server` | `GET /server/info`, `GET /printer/info` | `/api/version` only (`web/__init__.py:3074`) | OrcaSlicer, PrusaSlicer, Cura, OctoApp, Mobileraker, HA |
| **Connection State** | `GET /api/connection` | `GET /printer/info` | **Missing** | Cura, OctoApp, HA OctoPrint |
| **Upload & Print** | `POST /api/files/local` (`201` + `files.local`, `select`, `print`, `path`) | `POST /server/files/upload` (`201` + `item`) | Partial `/api/files/local` (`200` non-spec JSON; missing-file HTML 400; `print=false` not staged) | All slicers |
| **File List & Delete** | `GET /api/files`, `DELETE /api/files/local/<p>` | `GET /server/files/list`, `DELETE /server/files/gcodes/<p>` | **Missing** (native `/api/files/printer` + `/api/history`) | Cura, OctoApp, OrcaSlicer Device tab, Fluidd/Mainsail |
| **Temps & Active Job** | `GET /api/printer`, `GET /api/job` | `GET /printer/objects/query` | **Missing** (data already in `MqttQueue.get_state()`) | Cura, OctoApp, HA OctoPrint, Mobileraker, OrcaSlicer |
| **Job / Printer Control** | `POST /api/job`, `/api/printer/{command,tool,bed}` | `POST /printer/print/{pause,resume,cancel}`, `/gcode/script` | **Missing** (native `/api/printer/control` + `/gcode`) | Cura, OctoApp, Mobileraker, Fluidd/Mainsail |
| **Webcam & Live Push** | `GET /api/settings`, SockJS | `GET /server/webcams/list`, `/websocket` JSON-RPC 2.0 | Native `/api/camera/*`, `/ws/mqtt` only | Cura, OctoApp, Mobileraker, Mainsail/Fluidd |

> **Caddy security invariant:** Every new slicer/companion `GET` route (beyond `/api/version` and `/api/health`) **MUST** be added to `_PROTECTED_GET_PATHS` (or a protected prefix tuple requiring `X-Api-Key`) *before* exempting it from Caddy `basic_auth`.

### 7.3 Prioritized Feature Roadmap (`FEAT-01` through `FEAT-15`)

| Rank | ID | Proposal | Priority | Effort | Status | Evidence & Concrete Implementation Summary |
|---:|---|---|---|---|---|---|
| 1 | **FEAT-01** | Fix HTTP/2 Empty `statusText` Error Reporting & Shared JS Fetch Helper | High | S (2–3 h) | `CONFIRMED` | `static/ankersrv.js:2342,5433,5509,5916`, `docs/operations/authentication-and-sessions.md:97-98`. Shared `extractHttpError(resp, data)` returning `data?.error \|\| resp.statusText \|\| 'HTTP '+resp.status` + 401 re-auth hint. |
| 2 | **FEAT-02** | Adopt Upstream `Django1982` Reliability PRs (#124, #126, #128, #114) & Evaluate #110 | High | S (3–5 h) | `CONFIRMED` | Fixes HA 6.5-min `unavailable` flapping (#124), heat-up phantom print completions (#126), stuck `OFF` HA connectivity sensors (#128), German `"Punkt"` + offline TLS healthcheck (#114); gate #110 behind firewall-safe option. |
| 3 | **FEAT-03** | First-Class Reverse-Proxy Support (`ProxyFix`, `SESSION_COOKIE_SECURE`, `ANKERCTL_PUBLIC_URL`) | High | S (3–4 h) | `CONFIRMED` | `web/__init__.py:287,621,2911-2915`, `instructions.html:75` (displays `:80` behind HTTPS Caddy), `homeassistant.py:553-570` (`127.0.0.1` without `?apikey=`). Add `ANKERCTL_TRUST_PROXY_HOPS`, auto-`Secure` cookie, and `ANKERCTL_PUBLIC_URL`. |
| 4 | **FEAT-05** | Byte-Size Disk Quotas, Free-Space Guards & Pi-Friendly Timelapse Encoding | High | M (6–8 h) | `CONFIRMED` | `history.py:232-284`, `timelapse.py:1108-1133,1289-1301`. Add `PRINT_HISTORY_MAX_ARCHIVE_MB` (+ optional gzip 4–6x compression), `TIMELAPSE_MAX_STORAGE_MB`, `TIMELAPSE_KEEP_RAW_FRAMES`, `shutil.disk_usage()` guard, and `-preset veryfast -threads 2` + `os.nice(10)`. |
| 5 | **FEAT-04** | Complete OctoPrint REST Compatibility Layer (`web/api/octoprint.py`) | High | M (6–10 h) | `CONFIRMED` | Add `/api/server`, `/api/connection`, `/api/printer`, `/api/job`, `/api/files`, `POST /api/job`, `/api/printer/{command,tool,bed}`, `/api/settings`; upgrade `/api/files/local` to HTTP `201` spec JSON + local staging for `print=false`; gate all GETs in `_PROTECTED_GET_PATHS`. |
| 6 | **FEAT-06** | Shared Per-Printer MJPEG Broadcaster, 2 s Frame Cache & Pi Stream Caps | High | M (5–8 h) | `CONFIRMED` | `web/__init__.py:4565-4728`, `web/camera.py:341-367`. Reference-counted single `ffmpeg` producer serving N MJPEG viewers + satisfying `/api/camera/frame` from `latest_jpeg`, plus `CAMERA_STREAM_MAX_WIDTH` / FPS defaults for Pi 3B. |
| 7 | **FEAT-08** | Fix M5/M5C Hardware Capability Parity & Broken Home-Tab Nozzle Cap | Medium | S (3–4 h) | `CONFIRMED` | `static/tabs/home.html:323` checks `'M5C' in printer.model` (always False — hardware code is `V8110`!) and ignores `all_metal_hotend` 300 C (`web/__init__.py:1235`); `homeassistant.py:381` hardcodes `"model": "M5"`. Centralize `MODEL_CAPABILITIES` in `cli/model.py`. |
| 8 | **FEAT-11** | Authenticated `/api/health/details` Readiness Endpoint & Prometheus `/metrics` | Medium | S (3–4 h) | `CONFIRMED` | `web/__init__.py:2949,5839`. Expose per-printer link states, temps, progress, RSS, and disk free bytes in production without enabling `ANKERCTL_DEV_MODE`. |
| 9 | **FEAT-13** | Official Bare-Metal Linux Packaging (`systemd`, `logrotate`, Caddyfile, English `.env.example`) | Medium | S (3–4 h) | `CONFIRMED` | `packaging/` lacks systemd/logrotate templates; `.env.example` is German with dead `ANKERCTL_PRINT_CONTROLS`. Ship hardened `ankerctl.service` (`MemoryMax=512M`, `KillSignal=SIGINT`), `logrotate`, and Caddy example. |
| 10 | **FEAT-12** | Consistent Config & SQLite Online Backup / Export / Restore (CLI + API) | Medium | S (3–5 h) | `CONFIRMED` | Uses stdlib `sqlite3.Connection.backup()` + tar/zip (`--exclude-secrets` default, `--include-secrets` `0600` DR archive) for safe Pi SD-card backups while running. |
| 11 | **FEAT-09** | Expose Unused MQTT Controls (Fan, Speed, File Delete) & HA Action Buttons | Medium | S (4–6 h) | `CONFIRMED` | `specification/mqtt.stf:77,80,131` already defines `0x3ed`, `0x3ee`, `0x408`. Add bounded fan/speed/delete endpoints and opt-in HA `button` entities (`pause`/`resume`/`stop`/`cooldown`). |
| 12 | **FEAT-10** | GCode Filament Weight/Cost Analytics in History + Optional Spoolman Sync | Medium | S (4–6 h) | `CONFIRMED` | `cli/util.py:347-371` ignores `; filament used [g]/[mm]` and `; total filament cost`. Parse head/tail 64 KB on upload, bump `history.db` schema v3, optionally deduct spool weight in Spoolman. |
| 13 | **FEAT-07** | Thin Moonraker HTTP + Optional JSON-RPC Shim (`ANKERCTL_MOONRAKER_ENABLED`) | Medium | L (16–24 h) | `CONFIRMED` | Informed by `Ankermgmt` PR #115/#124: Phase 1 HTTP Blueprint (`8–10 h`) for `/server/info`, `/printer/info`, `/printer/objects/query`, `/server/files/upload`; Phase 2 optional `/websocket` JSON-RPC (`8–14 h`) for OrcaSlicer Device tab / Mobileraker / Mainsail. |
| 14 | **FEAT-15** | Adopt Upstream PLA+ Filament Profiles (PR #115) & Selective PR #121 Badge Fixes | Low | S (2–3 h) | `CONFIRMED` | Idempotent seed of 5 AnkerMake PLA+ presets (`Django1982` PR #115) and separated MQTT/PPPP/VIDEO/CTRL badges (PR #121; keep multi-cam popup gated on Pi until `FEAT-06`). |
| 15 | **FEAT-14** | PWA Manifest, Mobile Touch Polish & Inline Session-Expiry Re-Auth UX | Low | S (3–4 h) | `CONFIRMED` | Add `static/manifest.webmanifest` + navbar lock badge + inline API-key unlock modal so mobile browsers never require manual `?apikey=` URL editing after key rotation (`2d176d6`). |

---

## Appendix A: Benchmarks and Profiling

All raw measurements below were collected sequentially with `PYTHONDONTWRITEBYTECODE=1` and zero network traffic on the audit workstation (**Intel Core i9-10850K @ 3.60 GHz, x86_64, 62 GiB RAM, CPython 3.11.15**). Headline wall times and RSS (`VmRSS`/`VmHWM` from `/proc/self/status`) were recorded in clean **zero-`tracemalloc`** subprocesses so profiler hooks did not distort timings or heap figures; `tracemalloc` and `pyinstrument 5.1.4` (`interval=0.0005s`) were run in separate passes for attribution.

### A.1 How to Re-Run

All benchmark harnesses, synthetic fixtures, and profiles are reproducible against any clean checkout of `doublegate/ankermake-m5-protocol` at `2d176d6` (set `WT=<repo_path>`, `PY=<venv_python>`, `OUT=/tmp/ankerctl-bench`):

```bash
# 1. Import time profiling
cd "$WT"
PYTHONDONTWRITEBYTECODE=1 "$PY" -X importtime -c "import ankerctl" 2> "$OUT/importtime_ankerctl.log"
PYTHONDONTWRITEBYTECODE=1 "$PY" -X importtime -c "import web" 2> "$OUT/importtime_web.log"
PYTHONDONTWRITEBYTECODE=1 "$PY" -X importtime -c "import ankerctl; import web" 2> "$OUT/importtime_both.log"

# 2. Cold CLI & import startup (hyperfine)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$WT" hyperfine --warmup 2 --runs 15 \
  "$PY $WT/ankerctl.py --help" \
  "$PY -c 'import web'" \
  "$PY -c 'import ankerctl; import web'" \
  "$PY -c pass"

# 3. Full test suite + coverage + durations (read-only against WT)
cd "$WT"
PYTHONDONTWRITEBYTECODE=1 COVERAGE_FILE="$OUT/.coverage" \
  "$PY" -m pytest -rs --durations=20 -o cache_dir="$OUT/pytest_cache" \
  --cov=ankerctl --cov=cli --cov=libflagship --cov=web --cov-report=term-missing
```

*(The custom Python micro-benchmark harnesses — `bench_memory_clean.py`, `bench_memory.py`, `bench_flask.py`, `bench_protocol.py`, `bench_sqlite.py`, `bench_loops.py` — were executed from `$SCRATCH/vp4/` with mocked network/PPPP hooks and synthetic SQLite DBs / OrcaSlicer GCode files.)*

### A.2 Import Time & Cold Startup (`hyperfine` 15 runs, `-X importtime`)

| Command | Mean (ms) | Median (ms) | Min (ms) | Max (ms) | Peak RSS (MiB) | Est. Pi 3B Cold |
|---|---:|---:|---:|---:|---:|---:|
| `python -c pass` | 10.81 | 10.71 | 8.33 | 13.54 | 12.92 | ~0.10 s |
| `python ankerctl.py --help` | 393.72 | 397.01 | 268.65 | 547.49 | 43.73 | ~3.5–5.0 s |
| `python -c 'import web'` | 670.40 | 639.78 | 490.99 | 904.30 | 51.27 | ~5.5–8.0 s |
| `python -c 'import ankerctl; import web'` | 509.86 | 499.76 | 438.10 | 594.83 | 56.79 | ~4.5–6.5 s |

- `-X importtime` totals: `import ankerctl` = 474 modules (`200.77 ms` sum self); `import web` = 560 modules (`421.06 ms` sum self); both = 570 modules (`437.39 ms` sum self).
- Heaviest self-time imports in `import web`: `ua_parser_builtins.regexes` (**`97.32–117.92 ms`**, dead via `user_agents`), `web` (`49.24 ms`), `web.service.timelapse` (`25.56 ms`), `libflagship.pppp` (`13.99 ms`), `Cryptodome.Util._cpu_features` (`12.86 ms`), `web.service.mqtt` (`11.56 ms`).
- Isolated clean subprocess costs: `import user_agents` alone = **`112.91 ms` / `+3.22 MiB` RSS** (`763.7 KiB` regex tables = 90.1% of `re._compiler` heap); `import flask` alone (eagerly imported by `cli/util.py:9`) = **`66.12 ms` / `+14.48 MiB` RSS**.

### A.3 Steady-State Memory & Large GCode Upload Peak RSS (Clean Zero-`tracemalloc`)

| Stage / Payload | Clean Wall (ms) | Clean `VmRSS` (MiB) | Clean Peak `VmHWM` (MiB) | Delta vs Baseline (MiB) | RAM Multiplier | `tracemalloc` Peak (MiB) |
|---|---:|---:|---:|---:|---:|---:|
| Bare Python 3.11 | — | 18.24 | 18.24 | 0.00 | — | 0.00 |
| `import web` + `PrintHistory`(500) + `FilamentStore`(50) | 383.59 | 54.57 | 54.57 | +36.33 | — | 28.77 |
| After 100 mixed API `GET` requests | — | 55.41 | 55.41 | +37.17 | — | 28.77 |
| **`POST /api/files/local` 20.0 MiB** (upload + archive) | **1,867.74** | 124.66 | **194.07** | **+137.87** | **6.89x** | 132.66 (`6.63x`) |
| **`POST /api/files/local` 50.0 MiB** (upload + archive) | **18,192.76** | 73.89 | **400.80** | **+344.52** | **6.89x** | 330.62 (`6.61x`) |

**Stage-by-stage upload CPU breakdown (clean zero-`tracemalloc`):**
- `extract_layer_count` (`cli/util.py:318`): `58.91 ms` (20 MiB) / `146.08 ms` (50 MiB)
- `extract_filament_info` (`cli/util.py:353`): `252.51 ms` (20 MiB) / `654.53 ms` (50 MiB)
- `patch_gcode_time` (`cli/util.py:217`): `212.45 ms` (20 MiB) / `622.08 ms` (50 MiB; `330.88 MiB` traced peak)
- `extract_gcode_thumbnail` (`cli/util.py:265`): `121.73 ms` (20 MiB) / `344.10 ms` (50 MiB)
- `FileUploadInfo.from_data` (MD5, `ppppapi.py:100`): `21.36 ms` (20 MiB) / `56.68 ms` (50 MiB, `~935 MiB/s`)
- **`cli.util.split_chunks(raw, 32768)` (`cli/util.py:120`):** **`1,164.38 ms`** (20 MiB) / **`14,332.72 ms`** (50 MiB) vs **`27.86 ms`** (`O(N)` list comp, **514x faster**) and **`0.17 ms`** (`memoryview`, **84,310x faster**).

### A.4 Flask Endpoint Latency (`app.test_client()`, 200–300 iters) & `pyinstrument` Hotspots

| Endpoint | Min (ms) | Median (ms) | p95 (ms) | p99 (ms) | `config.load()` / Req | Est. Pi 3B Median | Top `pyinstrument` Hotspot |
|---|---:|---:|---:|---:|---:|---:|---|
| `GET /` (201 KB HTML) | 1.595 | **1.979** | 6.259 | 8.963 | 1 | ~20–30 ms | Jinja render `63.8%`, `config.open` `8.2%`, `json.dumps(country_codes)` `5.1%`, `shutil.which("ffmpeg")` `5.0%` |
| `GET /api/health` | 0.207 | **0.215** | 0.258 | 0.537 | 0 | ~2 ms | Flask dispatch |
| `GET /api/version` | 0.206 | **0.221** | 0.395 | 0.627 | 0 | ~2 ms | Flask dispatch |
| `GET /api/printers` | 0.414 | **0.556** | 1.468 | 2.620 | 1 | ~6–8 ms | `config.open` |
| `GET /api/history` (500 rows, limit=50) | 2.819 | **3.943** | 8.772 | 10.823 | 2 | ~40–90 ms | `_decorate_entry` **`62.4%`** (`os.path.realpath` **`55.3%`** vs SQLite `3.2%`), `url_for` `8.6%` |
| `GET /api/history?filter=all&limit=500` | 8.141 | **9.227** | 13.419 | 16.379 | 2 | ~90–180 ms | 3,000 `realpath`/`exists` syscalls |
| `GET /api/filaments` (50 rows) | 1.253 | **1.276** | 1.478 | 1.668 | 1 (`before_req`) | ~13–18 ms | SQLite + JSON serialize |
| `GET /api/printer/runtime-state` (q5s) | 0.781 | **0.794** | 0.854 | 0.924 | **3** (6 `Config`) | ~8–12 ms | **3x disk reads + 3x throwaway `Config()` = `66.3%`** |
| `GET /api/settings/filament-service` | 0.659 | **0.671** | 0.724 | 0.825 | 2 (+1 adv JSON) | ~7–10 ms | `config.open` `50.7%`, `json.loads(json.dumps(...))` `8.0%` |
| `GET /api/console/logs?after=1999` (q2s) | 0.276 | **0.303** | 0.404 | 0.641 | 0 | ~3 ms | `_ConsoleLogBuffer.snapshot` 2,000-item copy/scan **`73.0%`** |
| `POST /api/files/local` (unauth `401`) | 0.432 | **0.451** | 0.554 | 0.667 | 1 (`before_req`) | ~5 ms | `_block_unsupported_device` reads `default.json` before `401` |

### A.5 Protocol, Transport & Loop Micro-Benchmarks

| Benchmark (`file:line`) | Iters | Measured | Notes / Comparison |
|---|---:|---:|---|
| `PktDrw` (1 KB) `.pack()` / `Message.parse()` | 20,000 | `0.729 us` / `2.360 us` | Pure struct/dataclass |
| `AnkerPPPPBaseApi.send(PktDrw 1KB)` (current, WARNING) | 10,000 | **`8.508 us`** | **`10.3x` slower** than `0.824 us` (re-parses + `str(msg)`) |
| `AnkerPPPPBaseApi.send(PktDrwAck)` (current, WARNING) | 10,000 | **`6.520 us`** | **`6.5x` slower** than `1.002 us` `.pack()` |
| `AnkerPPPPBaseApi.recv(1KB DRW)` (current, WARNING) | 10,000 | **`6.416 us`** | **`2.61x` slower** than `2.456 us` (`settimeout`x2 + `str(msg)`) |
| `ppcs_crc16(32 KB)` current vs precompiled (`libflagship/util.py:22`) | 1,000 | **`223.83 us`** vs **`63.96 us`** | **`3.50x` slower** (calls `crcmod.mkCrcFun` every frame) |
| `Wire` (`bytearray`+`Condition`) vs `multiprocessing.Pipe` (10k x 1 KB) | 10,000 | **`34.76 ms`** (`34.87 ms` CPU) vs `44.43 ms` (`60.39 ms` CPU) | `Wire` is **22% faster wall / 42% lower CPU** |
| `Channel.poll()` backlog drain `10 MiB` vs `50 MiB` (`list.pop(0)`) | 1 | `436.48 ms` vs **`3,271.18 ms`** | `7.49x` for `5x` size (`O(N^2)`) |
| `MqttMsg.pack()` / `parse()` (273 B encrypted frame) | 1,000 | `15.222 us` / `22.148 us` | `AES-256-CBC` `7.0–7.3 us`, `xor_bytes` `3.93 us` |
| Loopback `PPPPService` @ **1,500 x 1 KB DRW/s + ACKs** (2.08 s) | 3,000 pkts | **`219.82 ms` CPU = `10.56%` i9 core** (`73.27 us`/pkt) | Projects to **~85–100%+ of 1 Pi 3B core** (`api.poll()` 8-ch = `8.01 us`) |
| 4 stopped `Service` threads idle wakeups (`web/lib/service.py:286`) | 2.0 s | **`38.0 wakeups/s`** | `idle(timeout=0.1)` instead of `timeout=None` |

### A.6 SQLite `PrintHistory` (500 vs 5,000 Rows) & `EXPLAIN QUERY PLAN`

| Query / Operation | 500 Rows Median (ms) | 5,000 Rows Median (ms) | Ratio | SQLite `EXPLAIN QUERY PLAN` |
|---|---:|---:|---:|---|
| `list_entries(limit=50)` (50 archived rows) | 3.5122 | 3.6103 | `1.03x` | Dominated `88.6%` by 300 `realpath`/`exists` syscalls |
| `get_history(offset=100, limit=50, printer_index=0)` (no archives) | 0.4003 | **1.4478** | **`3.62x`** | `MULTI-INDEX OR` -> **`USE TEMP B-TREE FOR ORDER BY`** |
| `get_count(printer_index=0)` | 0.0189 | **0.1668** | **`8.83x`** | `MULTI-INDEX OR` covering scan |
| `_prune()` no-op retention/cap check | 0.2516 | **1.2157** | **`4.83x`** | 3x full **`SCAN print_history`** + `TEMP B-TREE FOR DISTINCT` |
| `record_finish()` (contending w/ spawned `history-prune` thread) | 0.3241 | **0.9697** | **`2.99x`** | Lock contention + `+1,641.6 KiB` (500) / `+2,116.3 KiB` (5,000) WAL across 50 start/finish pairs |
| `FilamentStore.list_all()` (50 profiles) / `get(id)` | 0.5075 / 0.0171 | — | — | `SCAN filaments` / `INTEGER PRIMARY KEY` |

---

## Appendix B: Prioritized Remediation Roadmap

### Phase 0: Immediate Operator Mitigations (Zero Code Changes — Deployable Today on `octopi`)
1. **Set `FLASK_SESSION_COOKIE_SECURE=true`** in `/etc/ankerctl.env` (already supported via `from_prefixed_env()`, immediately adds `Secure` to the 365-day cookie behind HTTPS Caddy — mitigates `SEC-09`).
2. **Set `UPLOAD_MAX_MB=128`** in `/etc/ankerctl.env` (guards against accidental >150 MB OOM kills until streaming upload lands — mitigates `BUG-02`/`PERF-02`/`OPS-02`).
3. **Add `request_body { max_size 150MB }`** (and optionally `header X-Api-Key *`) to Caddy's `/api/files/local` route in `/etc/caddy/Caddyfile` (`SEC-06`), and enable `encode zstd gzip` (`PERF-12`).
4. **Update `/etc/systemd/system/ankerctl.service`** with `KillSignal=SIGINT`, `TimeoutStopSec=15`, `MemoryMax=512M`, `UMask=0077` so `systemctl restart` runs `ServiceManager.atexit()` cleanly (`OPS-03`).
5. **Keep `ANKERCTL_LOG_DIR` unset** on the Pi SD card until `RotatingFileHandler` is implemented (`OPS-06`), and back up SQLite DBs via `sqlite3 <db> ".backup <dest>"` instead of raw `cp` (`OPS-18`).

### Phase 1: Quick Wins (High-Impact Fixes, 1–2 Days)
1. **Fix `cli/util.py:split_chunks` (`O(N^2)` -> `memoryview`)** + hoist `ppcs_crc16()` to module scope (`PERF-01`, `PERF-08`, `BUG-02`) — 5-line change, eliminates multi-minute upload stalls.
2. **Narrow SQLite corruption catch & rename aside instead of `os.unlink()`** in `history.py` and `filament.py` (`OPS-01`) + hold `self._lock` in `FilamentStore._connect()` (`BUG-06`).
3. **Guard PPPP `send()`/`recv()` `log.debug` behind `isEnabledFor(DEBUG)`** and remove `Message.parse(resp)` in `send()` + cache `_sock_timeout` (`PERF-03`) — cuts 720p video CPU ~3–4x on Pi 3B.
4. **Close XSS & CSRF/CSWSH holes (`SEC-01`, `SEC-02`, `SEC-05`, `SEC-10`):** Fix `escapeHtml()` to escape `"`/`'`, validate numeric/hex fields in `filament.py`, allowlist image MIME types on thumbnail proxy, enforce `Origin`/`Sec-Fetch-Site` on cookie writes & pre-101 `/ws/*`, add `/api/files/printer` and `/api/printer/alerts` to `_PROTECTED_GET_PATHS`, stop leaking config metadata on unauthenticated `GET /`, and restrict `?apikey=` cookie minting to `GET /`.
5. **Redact secrets in logs & `ffmpeg` (`OPS-04`, `SEC-08`):** Add root + `werkzeug` redacting `logging.Filter`, fix `web/notifications.py` `extra_headers` (or `pipe:0` stdin), stop echoing plaintext `ANKERCTL_API_KEY` in `GET /api/settings/camera`, add `"user_id"` to `httpapi.py` redaction.
6. **Quick operational & UX wins:** Fix `ExitOnExceptionHandler` in webserver mode (`BUG-09`/`OPS-08`), preserve all 7 config groups in `merge_config_preferences()` (`BUG-10`/`OPS-09`), add `SIGTERM` handler + DB/MQTT close (`OPS-03`), fix `static/ankersrv.js` HTTP/2 empty `statusText` (`FEAT-01`/`QUAL-08`), delete dead `user_agents` import (`PERF-05`), fix `GET /api/snapshot` unconditional disk archival/eviction (`OPS-07`), and fix `ankerctl.py:705` `E` bug (`BUG-24`/`QUAL-01`).

### Phase 2: Next Fork Release (`v1.12.0` Hardening & Reliability)
1. **Streaming GCode upload & head/tail metadata scan** (`PERF-02`/`BUG-02`/`OPS-02`) — drops 50 MiB peak RSS delta from `+345 MiB` to `<2 MiB`.
2. **Deadlock & lifecycle sweep:** Fix `TimelapseService` H1 lock-join (`BUG-03`), async `fail_capture`/`start_capture` finalize (`BUG-04`), `self._ha`/`mqtt.timelapse` None-guards (`BUG-05`), `AnkerPPPPBaseApi.run()` `try/finally: self.stopped.set()` (`BUG-07`), `HomeAssistantService.stop()` AB/BA deadlock (`BUG-08`), `Service` start/stop/replace races (`BUG-11`), filament-swap `M104 S0` cooldown on timeout + atomic confirm (`BUG-12`), `web/camera.py` MJPEG buffer/zombie/temp leaks (`BUG-13`), and `mqttapi.fetch()` disconnect detection (`BUG-14`).
3. **UDP `:32108` multi-printer / probe isolation** (`BUG-01`) + `CyclicU16` RFC 1982 wraparound (`BUG-15`) + binary parser & `guess_region()` timeout fixes (`BUG-16`).
4. **Security hardening:** Shared outbound SSRF validator + `HA_TOKEN` protection (`SEC-03`), lock down `output_dir` (`SEC-04`), canonical mid-print GCode filter (`SEC-13`), Windows `.bat` allowlist (`SEC-07`), `POST /api/ankerctl/server/reload` & auth-first hook order (`SEC-12`), Apprise regex template substitution (`SEC-14`), bump `setuptools>=84.1.0` & Bootstrap `5.3.x` (`SEC-15`).
5. **Operations, Packaging & Upstream Adoption:** Adopt `Django1982` PRs #124, #126, #128, #114 (`FEAT-02`), add `ProxyFix` + `ANKERCTL_PUBLIC_URL` (`FEAT-03`), unify `Env > Config` precedence & safe env parsers (`OPS-10`/`OPS-11`/`QUAL-07`), add `RotatingFileHandler` + GCode/timelapse byte quotas + Pi `ffmpeg` preset/threads (`OPS-06`/`OPS-17`/`FEAT-05`), fix `build-and-publish.yml` (`ref: main` + tests), `hassio-addon/` (`doublegate` images), `Dockerfile`/`docker-compose.yaml`/`docker-import.sh` (`ARCH-04`/`OPS-12`–`OPS-15`), fix `transwarp` spec/template drift (`ARCH-01`), remove tracked `.obj`/`.exe`/`.tmp/*.jpg` (`ARCH-08`), add `[tool.ruff]` + CI lint gate + Python 3.11 matrix (`QUAL-10`/`OPS-21`).

### Phase 3: Longer Term (Architecture & Ecosystem)
1. **Incremental 7-step Flask Blueprint decomposition of `web/__init__.py` (6,182 LOC)** and zero-build ES-module split of `static/ankersrv.js` (7,226 LOC) + `mqtt.py`/`timelapse.py` extractions (`QUAL-02`/`QUAL-03`/`ARCH-03`).
2. **Shared per-printer MJPEG broadcaster + 2 s frame cache** (`FEAT-06`/`PERF-13`) and production WSGI server (`waitress` or single-worker `gunicorn gthread`) (`SEC-06`/`OPS-05`).
3. **Complete OctoPrint REST compatibility Blueprint (`FEAT-04`)** and optional Moonraker HTTP/JSON-RPC shim (`FEAT-07`), all protected by `_PROTECTED_GET_PATHS` before any Caddy exemption.
4. **Operator features & observability:** M5/M5C capability registry (`FEAT-08`), `/api/health/details` & Prometheus `/metrics` (`FEAT-11`), online SQLite/config backup CLI+API (`FEAT-12`), official `systemd`/`logrotate`/Caddy templates (`FEAT-13`), exposed MQTT fan/speed/delete + HA buttons (`FEAT-09`), GCode filament analytics + Spoolman (`FEAT-10`), PWA & mobile unlock UX (`FEAT-14`), and unit-test coverage expansion for `mqttapi.py`/`notifications.py`/`ppppapi.py` (`ARCH-05`).

---

## Appendix C: Adversarial-Review Appendix

An independent 8th subagent attempted to refute, disprove, or downgrade every **Critical** and **High** finding across Viewpoints 1–6 (**39 checklist entries / 42 individual findings**) plus cross-viewpoint contradictions, verifying directly against `$WT`, installed `werkzeug==3.1.9` source, `/usr/share/publicsuffix/public_suffix_list.dat`, modern `ffmpeg`, and isolated loopback tests.

### C.1 Verdict Summary (42 Critical/High Findings Reviewed)

- **UPHELD:** **14** (`33.3%`)
- **UPHELD WITH CAVEAT:** **11** (`26.2%`)
- **DOWNGRADED:** **17** (`40.5%` — 2 Critical -> High, 13 High -> Medium, 2 High -> Low)
- **UPGRADED FOR CROSS-VIEWPOINT PARITY:** **1** (`SEC-08` Medium -> High to align with `OPS-04`)
- **REFUTED / DROPPED (whole finding):** **0** (`0.0%`; **3 specific factual sub-claims / cross-report claims were refuted**)

### C.2 Complete Challenge & Verdict Ledger

| Finding ID(s) | Initial Sev | Verdict | Final Sev | Reason / Independent Proof |
|---|---|---|---|---|
| `SEC-01` | Critical | **DOWNGRADED** | **High** | All 5 XSS/CSP/key-echo flaws confirmed, but every path requires auth JSON write, literal `"` in filename (invalid on NTFS), or direct top-level navigation to thumbnail URL (`<img src>` blocks script). CVSS High (~8.0–8.7); still #1 security priority. |
| `SEC-02` | High | **UPHELD** | **High** | `/usr/share/publicsuffix/public_suffix_list.dat:15936-15937` lists `ts.net` and `*.c.ts.net` (NOT `*.ts.net`). Sibling `*.<tailnet>.ts.net` hosts ARE same-site; Caddy-exempt `POST /api/files/local` and all 5 `/ws/*` routes lack `Origin`/CSRF checks. |
| `SEC-03` | High | **UPHELD WITH CAVEAT** | **High** | **Sub-claim REFUTED:** Empirical test on modern `ffmpeg` (post-CVE-2016-1897) confirmed HTTP `.m3u8` `file://` is blocked by default (`Protocol 'file' not on whitelist`) and `ffconcat` blocks `file://` via default `-safe 1`. Stays High for confirmed MQTT `_fetch_remote_image` SSRF, `ffmpeg` HTTP SSRF, `urllib` `file://`, and `HA_TOKEN` exfil (`homeassistant.py:609-631`). |
| `SEC-04` | High | **UPHELD WITH CAVEAT** | **High** | Confirmed arbitrary `output_dir` overrides `TIMELAPSE_CAPTURES_DIR` (`OPS-10`) and permits `os.makedirs`, `.mp4`/`.jpg` reads/deletes, and `shutil.rmtree` on `<output_dir>/snapshots/*`. Caveat: requires auth write. |
| `SEC-05` | High | **UPHELD WITH CAVEAT** | **High** | Confirmed `GET /` metadata leak + unprotected `/api/files/printer` and `/api/printer/alerts`. Caveat: shielded by Caddy `basic_auth` on live Pi; fully exposed on default/Docker/LAN installs. |
| `SEC-06` | High | **UPHELD WITH CAVEAT** | **High** | Confirmed `werkzeug/serving.py:343-368` drains 10 GB in 10 MB reads and pins threads on stalled >8 KB POSTs on direct loopback. Caveat: behind Caddy, Go's `net/http.Transport` closes upstream TCP upon early `401` + `Connection: close`, blocking indefinite slowloris pinning against Werkzeug (burst drains & post-auth 512 MB OOM remain). |
| `SEC-07` | High | **DOWNGRADED** | **Medium** | Confirmed unquoted `echo %ANKERCTL_DIR%` cmd.exe injection, but requires auth JSON POST, zero impact on Linux Pi host, and operator manual execution on Windows. |
| `SEC-08` / `OPS-04` | Med / High | **UPHELD (UNIFIED)** | **High** | Confirmed Werkzeug `?apikey=` in `journald`/`ankerctl.log`/`/api/console/logs` (bypassing Caddy redaction), `ffmpeg` argv in `notifications.py`, `APPRISE_KEY` warnings, and unredacted `user_id`. Unified at High. |
| `BUG-01` | Critical | **UPHELD WITH CAVEAT** | **Critical** | Confirmed Linux `SO_REUSEADDR` UDP `:32108` steals 10/10 packets + `recv()` overwrites `self.addr`. Critical for multi-printer installs; on single-printer Pi, triggers on LAN Search / debug test while streaming. |
| `BUG-02` / `PERF-01` / `PERF-02` / `OPS-02` | Critical | **UPHELD** | **Critical** | Confirmed `O(N^2)` `split_chunks` + `6.89x` RAM blowup (`400.8 MiB` for 50 MiB, zero mitigations). Direct Pi 3B OOM & stall hazard. |
| `BUG-03` | High | **UPHELD** | **High** | Confirmed residual H1 12 s deadlock (`timelapse.py:584,679,732` join under `_lock` while `_capture_loop` acquires `_lock` at 4 sites). **Refutes `ARCH-09`'s claim that H1 was fixed.** |
| `BUG-04` | High | **UPHELD** | **High** | Confirmed sync 120 s ffmpeg in `fail_capture()` & `start_capture()` stale recovery under `MqttQueue._state_lock`. |
| `BUG-05` | High | **UPHELD WITH CAVEAT** | **High** | Confirmed 11 unguarded `self._ha.*` calls (infinite `_attempt_stop` loop) + 7 unguarded `mqtt.timelapse.*` routes. Caveat: requires init error in HA/Timelapse. |
| `BUG-06` / `QUAL-04` | High | **DOWNGRADED** | **Medium** | Repo-wide `git grep "_connect("` proved **100% of current production callers** in `filament.py` already hold `self._lock` and zero background threads exist. Downgraded to latent Medium parity defect (aligns with `OPS-18`). |
| `BUG-07` | High | **UPHELD** | **High** | Confirmed `FileTransferService` uses threaded `AnkerPPPPApi` inside `reserve_session()`; missing `try/finally: self.stopped.set()` in `run()` deadlocks permanently on 1 corrupt packet. |
| `BUG-08` | High | **UPHELD** | **High** | Confirmed `HomeAssistantService.stop()` AB/BA deadlock (`self._lock` + `loop_stop()` vs `_handle_light_command`), 30 s blocking `_on_connect()`, and dropped pre-connect state. |
| `BUG-09` / `OPS-08` | High | **UPHELD** | **High** | Confirmed `ExitOnExceptionHandler` installed in `webserver run` kills process before corrupt-config rename and crashes Flask threads on `import_config_from_server` errors. |
| `BUG-10` / `OPS-09` | High | **UPHELD** | **High** | Confirmed thread-shared `tmp-<pid>` write race, `merge_config_preferences()` wiping 5/7 preference groups (including `all_metal_hotend`), and broken `attempt_config_upgrade()`. |
| `BUG-11` | High | **UPHELD WITH CAVEAT** | **High** | Confirmed lost `start()`/`stop()` wakeups, `replace_service()` `AssertionError`, unlocked `tap()`, and wall-clock `Holdoff`. Caveat: narrow concurrency windows (reachable during PPPP recycle). |
| `BUG-12` | High | **UPHELD** | **High** | Confirmed `TimeoutError`/`RuntimeError` leaves nozzle heated indefinitely without `M104 S0` + `swap/confirm` double-spawn TOCTOU (opt-in legacy swap thermal hazard). |
| `BUG-13` | High | **UPHELD WITH CAVEAT** | **High** | Confirmed unbounded MJPEG buffer after `\xff\xd8`, zombie `ffmpeg` + open `stdout`, pre-Response orphan, and temp file leaks. Caveat: MJPEG issues require `/api/camera/stream`. |
| `BUG-14` | High | **UPHELD** | **High** | Confirmed `mqttapi.fetch()` discards disconnect `rc` (90 s blindness @ 100 Hz), uncaught `json.loads()`, and unclosed MQTT/SQLite/thread leaks in `worker_stop()`. |
| `ARCH-01` | High | **DOWNGRADED** | **Medium** | Confirmed broken `transwarp` codegen + `_Duid.from_string` template drift; downgraded because it is dev-only with zero runtime impact. |
| `ARCH-02` | High | **DOWNGRADED** | **Medium** | Confirmed 4 direct MQTT Flask helpers + bed-leveling socket leak; downgraded to align with `BUG-17` (low-frequency diagnostic routes). |
| `ARCH-03` / `QUAL-02` | High | **DOWNGRADED** | **Medium** | Confirmed monoliths (`6,182` / `7,226` LOC) & 7 intra-`web` cycles (0 top-level violations); structural maintainability debt, zero runtime outage. |
| `ARCH-04` / `OPS-12` | High | **UPHELD WITH CAVEAT** | **High** | Confirmed `ref: master`, upstream HA images, `CMD --host 0.0.0.0` overriding `FLASK_HOST=127.0.0.1` (LAN exposure), broken compose & `docker-import.sh`. Caveat: affects Docker/HA/release users, not bare-metal Pi systemd. |
| `ARCH-05` | High | **DOWNGRADED** | **Medium** | Confirmed 74% coverage (24% `mqttapi.py`) & 15 skipped security stubs; test debt (concrete bugs tracked individually). |
| `PERF-03` | High | **UPHELD** | **High** | Confirmed unconditional `Message.parse(resp)` + `str(msg)` on every TX/RX packet + 8-ch poll saturating ~85–100% of one Pi 3B core at 720p video. |
| `PERF-04` | High | **DOWNGRADED** | **Medium** | Confirmed 3x `default.json` reads q5s, but ~8–12 ms every 5 s on page-cached 2 KB file = ~0.2% of 1 Pi core. |
| `PERF-05` | High | **DOWNGRADED** | **Low** | Confirmed dead `user_agents` import (`112.9 ms` / `3.2 MiB`), but one-time ~1.2 s boot cost + 0.3% RAM on a 24/7 daemon is Low severity. |
| `PERF-06` | High | **DOWNGRADED** | **Medium** | Confirmed 300 `realpath`/`exists` syscalls/page (~40–90 ms on Pi 3B), but manual unpolled History tab click only (<100 ms UX, zero SD writes). |
| `PERF-07` | High | **DOWNGRADED** | **Medium** | Confirmed temp B-tree sort & 1.64 MiB WAL over 50 prints, but 50 prints spans weeks (~50–100 KB/day = negligible SD wear); SQL ~4–6 ms at 500 rows. |
| `QUAL-01` | High | **DOWNGRADED** | **Low** | Confirmed `ankerctl.py:705` `UnboundLocalError`; CLI-only error branch right before `SystemExit(127)` (unified with `BUG-24`). |
| `QUAL-03` | High | **DOWNGRADED** | **Medium** | Confirmed `MqttQueue._handle_notification` CC=104 (F); maintainability metric (concrete bugs tracked separately). |
| `OPS-01` | Critical | **UPHELD WITH CAVEAT** | **Critical** | Confirmed `sqlite3.OperationalError` triggers `os.unlink()` with zero backup. Caveat: startup `_init_db()` only, but silent permanent DB wipe justifies Critical. |
| `OPS-03` | Critical | **DOWNGRADED** | **High** | Confirmed missing `SIGTERM` handler; downgraded because SQLite WAL is ACID crash-safe (no DB loss), systemd `KillMode=control-group` reaps child `ffmpeg`, and `KillSignal=SIGINT` mitigates immediately. |
| `OPS-05` | High | **DOWNGRADED** | **Medium** | Werkzeug DoS already counted in `SEC-06`; remaining items are `SEC-09` (1-line env fix) + cosmetic `ProxyFix` URLs/IPs. |
| `OPS-06` | High | **UPHELD** | **High** | Confirmed unrotated double-written logs, uncapped `gcode_archive/` (10–25 GB), retained raw timelapse JPGs, unpruned `.bed`, and Mosquitto `log_type all` — cascades into `OPS-01`. |
| `OPS-07` | High | **UPHELD WITH CAVEAT** | **High** | Confirmed `GET /api/snapshot` saves & prunes against shared `max_videos=10` (`shutil.rmtree`); HA MJPEG `still_image_url` includes `?apikey=` and wipes all 10 archived timelapse collections in ~100 s of viewing. |
| `OPS-10` | High | **UPHELD** | **High** | Confirmed `Config > Env` precedence permanently shadows `TIMELAPSE_*`, `HA_MQTT_*`, and `FILAMENT_*` env/HA edits once `default.json` exists. |
| `OPS-11` | High | **DOWNGRADED** | **Medium** | Confirmed 18 unprotected `int()`/`float()` parsers & empty `FLASK_PERMANENT_SESSION_LIFETIME` 500; fails fast on invalid operator env config (unified with `QUAL-07`). |

### C.3 Cross-Viewpoint Factual Refutations Resolved
1. **`ARCH-09` vs `BUG-03` (`CODE_REVIEW_REPORT.md` H1):** `ARCH-09` initially stated H1 was fixed; verified **`BUG-03` is correct** (`timelapse.py:584,679,732` still join under `self._lock` while `_capture_loop` acquires `self._lock` in 4 active sites). Corrected in Section 1.6.
2. **VP1 Module Table vs VP2/VP4 (`libflagship/ppppapi.py` `Wire`):** VP1 initially described `Wire` as `multiprocessing.Pipe`; verified **VP2 and VP4 are correct** (`libflagship/ppppapi.py:118-141` uses `bytearray` + `Condition`). Corrected in Section 1.1.
3. **VP3 `SEC-03` (`ffmpeg` `file://` read):** Refuted empirically on modern `ffmpeg` (post-CVE-2016-1897 default protocol whitelist + `-safe 1`); corrected in Section 3.4.

---

## Appendix D: Limitations

1. **Zero live hardware, cloud, or Pi host interaction:** Per non-negotiable audit constraints, no real AnkerMake M5/M5C printer, AnkerMake/eufyMake cloud API, MQTT broker, Tailscale node, or SSH session to `octopi` was contacted. Live Pi deployment assumptions are grounded solely in `docs/operations/authentication-and-sessions.md` and `docs/operations/caddy-and-slicer-access.md`; firmware-specific MQTT message ordering (`ct=1000/1001/1044/1057`) and write-command responses (`0x3ee`, `0x408`) were verified against code and specs rather than live firmware captures.
2. **Benchmark host vs Raspberry Pi 3B extrapolation:** All timings and RSS benchmarks were measured directly on x86_64 (Intel i9-10850K, 62 GiB RAM); Pi 3B wall-clock latencies, 720p PPPP core load, and `libx264` timelapse encoding FPS (`PERF-13`) are projected via the calibrated scaling model in Section 4.1 rather than measured on ARMv7 hardware. `PYTHONDONTWRITEBYTECODE=1` was set to keep the audit worktree strictly read-only, slightly increasing first-party `.py` cold-parse times in `-X importtime` (third-party venv packages used precompiled `.pyc`).
3. **No live browser, container, or PyInstaller execution:** DOM XSS (`SEC-01`) and tailnet sibling CSRF/CSWSH (`SEC-02`) were verified via code-path tracing, SQLite storage tests, Flask `test_client()` probes, and PSL file inspection rather than live browser execution. Docker builds, Home Assistant Supervisor add-on installation, and PyInstaller freezing were audited statically rather than built/executed.
4. **Static tooling gaps:** No JavaScript AST linter (`eslint`/`oxlint`) or Python type checker (`mypy`/`pyright`, skipped given 0.9% annotation coverage) was run; `static/ankersrv.js` structural metrics relied on Python regex/brace scanning. Local package `transwarp==0.12.0` was skipped by `pip-audit` (non-PyPI) and diff-tested in an isolated scratch copy with stubbed `lxml.etree` (imported only for `--export xml`).
5. **External GitHub data:** Upstream `Django1982` and `Ankermgmt` PRs/issues were inspected read-only as untrusted external metadata; full diff security review and `make check` are required before cherry-picking any upstream PR.
