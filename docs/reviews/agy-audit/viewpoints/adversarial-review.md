# Independent Adversarial Review Ledger (`ankerctl` @ `2d176d6`)

- **Target Repository:** `doublegate/ankermake-m5-protocol` (`ankerctl`) at commit `2d176d6` (read-only worktree verified clean)
- **Review Date:** 2026-11-28
- **Scope:** Adversarial verification and severity calibration of all **39 Critical/High audit items (42 individual findings)** across Viewpoints 1–6 (`vp1_architecture.md` through `vp6_operations.md`), plus resolution of cross-viewpoint factual contradictions and severity conflicts.
- **Deployment Calibration Baseline:** Raspberry Pi 3B (1 GB RAM, quad-core ARMv7l Cortex-A53, microSD, Raspbian 12 Bookworm, Python 3.11.2, `systemd`), `ankerctl` listening on `127.0.0.1:4470`, fronted by Caddy HTTPS on Tailscale (`https://<pi-host>.<tailnet>.ts.net`) with `basic_auth` exempting `/api/version` and `/api/files/local`, and `ANKERCTL_API_KEY` configured. Both the live Pi deployment and default upstream/Docker/LAN deployments are weighted explicitly where exposure differs.
- **Verification Method:** Direct line-by-line inspection of `$WT` source code and installed `$VENV` library code (`werkzeug==3.1.9`, `paho-mqtt==2.1.0`, `flask==3.1.3`), Mozilla Public Suffix List inspection (`/usr/share/publicsuffix/public_suffix_list.dat`), and isolated loopback reproductions (modern `ffmpeg` HLS/concat protocol behavior and Werkzeug `WSGIRequestHandler` 401 socket-drain behavior). Zero network traffic to any printer, cloud host, or tailnet peer.

---

## 1. Executive Summary Statistics

| Category | Count | Share (of 42) | Finding IDs |
|---|---:|---:|---|
| **Total Reviewed** | **42** *(39 checklist entries)* | 100.0% | All Critical & High findings across VP1–VP6 |
| **UPHELD** | **14** | 33.3% | `SEC-02`, `BUG-02`/`PERF-01`/`PERF-02`/`OPS-02`, `BUG-03`, `BUG-04`, `BUG-07`, `BUG-08`, `BUG-09`/`OPS-08`, `BUG-10`/`OPS-09`, `BUG-12`, `BUG-14`, `PERF-03`, `OPS-04`, `OPS-06`, `OPS-10` |
| **UPHELD WITH CAVEAT** | **11** | 26.2% | `SEC-03` *(sub-claim refuted)*, `SEC-04`, `SEC-05`, `SEC-06`, `BUG-01`, `BUG-05`, `BUG-11`, `BUG-13`, `ARCH-04`/`OPS-12`, `OPS-01`, `OPS-07` |
| **DOWNGRADED** | **17** | 40.5% | **Crit -> High (2):** `SEC-01`, `OPS-03`; **High -> Med (13):** `SEC-07`, `BUG-06`/`QUAL-04`, `ARCH-01`, `ARCH-02`, `ARCH-03`, `ARCH-05`, `PERF-04`, `PERF-06`, `PERF-07`, `QUAL-02`, `QUAL-03`, `OPS-05`, `OPS-11`; **High -> Low (2):** `PERF-05`, `QUAL-01` |
| **REFUTED / DROPPED (whole finding)** | **0** | 0.0% | *(3 specific factual sub-claims / cross-report claims were refuted — see Section 4)* |

### Calibrated Severity Distribution (Post-Review)

| Final Severity | Before Review | After Review | Net Change | Findings |
|---|---:|---:|---:|---|
| **Critical** | 5 | **3** | -2 | `BUG-02`/`PERF-01`/`PERF-02`/`OPS-02`, `OPS-01`, `BUG-01` *(multi-printer)* |
| **High** | 37 | **24** | -13 | `SEC-01`..`SEC-06`, `BUG-03`..`BUG-05`, `BUG-07`..`BUG-14`, `ARCH-04`/`OPS-12`, `PERF-03`, `OPS-03`, `OPS-04`, `OPS-06`, `OPS-07`, `OPS-10` |
| **Medium** | 0 | **13** | +13 | `SEC-07`, `BUG-06`/`QUAL-04`, `ARCH-01`, `ARCH-02`, `ARCH-03`, `ARCH-05`, `PERF-04`, `PERF-06`, `PERF-07`, `QUAL-02`, `QUAL-03`, `OPS-05`, `OPS-11` |
| **Low** | 0 | **2** | +2 | `PERF-05`, `QUAL-01` |

---

## 2. Complete Verdict Table (All 39 Entries / 42 Individual Findings)

| # | Finding ID(s) | Original Sev | Verdict | Final Sev | Concise Verification / Calibration Basis |
|---:|---|---|---|---|---|
| 1 | `SEC-01` | Critical | **DOWNGRADED** | **High** | All 5 XSS/CSP/key-echo flaws confirmed (`filament.py:15,466`, `ankersrv.js:224-229,3763,4461,6757,6767`, `web/__init__.py:3517,4212,5990`). Downgraded from Critical because every path requires either authenticated JSON write (`POST /api/filaments`), a filename with literal `"` (invalid on Windows NTFS) printed via USB/Linux/MQTT, or direct top-level tab navigation to a thumbnail URL (`<img src>` blocks HTML/SVG script execution). |
| 2 | `SEC-02` | High | **UPHELD** | **High** | PSL verified verbatim (`/usr/share/publicsuffix/public_suffix_list.dat:15936-15937`: `ts.net` and `*.c.ts.net`, NOT `*.ts.net`), so `*.<tailnet>.ts.net` siblings ARE same-site. Cookie-only `multipart/form-data` `POST /api/files/local` (Caddy-exempt) and all 5 `/ws/*` routes lack `Origin`/CSRF checks. |
| 3 | `SEC-03` | High | **UPHELD WITH CAVEAT** | **High** | MQTT-driven `_fetch_remote_image` SSRF (`web/__init__.py:4184`), `HA_TOKEN` Bearer exfil & `urllib` `file://` (`homeassistant.py:609-631`), `ffmpeg` HTTP SSRF, and Apprise test SSRF all confirmed. **Sub-claim REFUTED:** modern `ffmpeg` already blocks HTTP HLS `file://` via default network whitelist and `ffconcat` via `-safe 1`. |
| 4 | `SEC-04` | High | **UPHELD WITH CAVEAT** | **High** | `POST /api/settings/timelapse` accepts arbitrary `output_dir` (`web/timelapse_settings.py:51-53`), permanently shadowing `TIMELAPSE_CAPTURES_DIR` (`OPS-10`), enabling arbitrary `os.makedirs`, `.mp4` read/delete, and `shutil.rmtree` under `<output_dir>/snapshots/*` (for printer 0, any non-`printer_` subdir matches without `.meta`). Caveat: requires authenticated write. |
| 5 | `SEC-05` | High | **UPHELD WITH CAVEAT** | **High** | Confirmed unauthenticated `GET /` renders email, partial tokens, SN, LAN IP, MAC, DUID, hosts, `ankerctl_root` (`web/config.py:58-87`, `static/tabs/setup.html:87,193,697`); `/api/files/printer` (live MQTT probe) & `/api/printer/alerts` absent from `_PROTECTED_GET_PATHS`. Caveat: shielded by Caddy `basic_auth` on live Pi; fully exposed on default/Docker/LAN installs. |
| 6 | `SEC-06` | High | **UPHELD WITH CAVEAT** | **High** | Verified verbatim in `werkzeug/serving.py:343-368` and empirically on loopback: after sending `401` + `Connection: close`, Werkzeug pins 1 thread indefinitely on stalled >8 KB POSTs and drains up to 10 GB in 10 MB reads. Caveat: behind Caddy on the live Pi, Go's `net/http.Transport` closes the upstream TCP socket upon receiving early `401` + `Connection: close`, blocking indefinite slowloris pinning against Werkzeug (burst loopback draining & post-auth 512 MB OOM remain). |
| 7 | `SEC-07` | High | **DOWNGRADED** | **Medium** | Confirmed unquoted `echo %ANKERCTL_DIR%` cmd.exe injection in `_build_windows_launcher_bat` (`web/__init__.py:518-549`). Downgraded: requires authenticated JSON POST, irrelevant to Linux Pi 3B host, and requires operator downloading + executing the tampered `.bat` on Windows past SmartScreen. |
| 8 | `BUG-01` | Critical | **UPHELD WITH CAVEAT** | **Critical** | Verified `libflagship/ppppapi.py:28-60,362-381,489`: Linux `SO_REUSEADDR` on UDP `:32108` silently delivers 100% of unicast packets to the latest socket and `recv()` overwrites `self.addr`. Critical for multi-printer Linux installs (matches upstream `Django1982` PR #110); on single-printer Pi (`PRINTER_INDEX=0`), only triggers during manual LAN Search or Debug PPPP test while streaming. |
| 9 | `BUG-02` / `PERF-01` / `PERF-02` / `OPS-02` | Critical | **UPHELD** | **Critical** | Verified `cli/util.py:120-126` (`O(N^2)` `data = data[chunksize:]` via `cli/pppp.py:340`) + `filetransfer.py:48` full-file read + 4× full decode/`splitlines()` passes = `6.89×` peak RAM (`400.8 MiB` for 50 MiB) and ~40–80s+ Pi 3B CPU stall before first packet. Zero mitigations exist. Unquestionably Critical on 1 GB Pi 3B. |
| 10 | `BUG-03` | High | **UPHELD** | **High** | Verified `web/service/timelapse.py:247,277,584,679,732,778-803,859,869,877`: `_stop_capture_thread()` still calls `join(12)` inside `with self._lock:` while `_capture_loop`/`_take_snapshot` acquires `self._lock` in 4 active sites, under `MqttQueue._state_lock`. Refutes `ARCH-09`'s claim that `H1` was fixed. |
| 11 | `BUG-04` | High | **UPHELD** | **High** | Verified `web/service/timelapse.py:656-661` (`start_capture` stale recovery) and `755-761` (`fail_capture`) execute up-to-120s synchronous `ffmpeg` on caller's thread while `MqttQueue._state_lock` is held (`mqtt.py:945`), exceeding the 90s MQTT silence watchdog on Pi 3B. |
| 12 | `BUG-05` | High | **UPHELD WITH CAVEAT** | **High** | Verified `mqtt.py:133-161` fallback assigns `_timelapse = None`/`_ha = None`, while 11 `self._ha.*` sites in `mqtt.py` and 7 `mqtt.timelapse.*` routes (`web/__init__.py:5465-5653`) lack None-guards; `worker_stop()` crash traps `Service._attempt_stop()` (`service.py:238-243`) in an infinite 1s loop. Caveat: requires init error in HA/Timelapse (e.g. bad env var/config/permissions) to trigger. |
| 13 | `BUG-06` / `QUAL-04` | High | **DOWNGRADED** | **Medium** | Verified `web/service/filament.py` + repo-wide `git grep "_connect("`: **100% of production callers** (`list_all`, `get`, `create`, `update`, `delete`, `_init_db`, `close`) already hold `self._lock`, and `FilamentStore` spawns **zero** background threads. Latent parity defect (aligns with `OPS-18` Medium), not an active production race. |
| 14 | `BUG-07` | High | **UPHELD** | **High** | Verified `filetransfer.py:128-130,187` invokes threaded `AnkerPPPPApi` (`cli.pppp.pppp_open`) inside `reserve_session()` and calls `api.stop()` (no `api.sock.close()`). `AnkerPPPPBaseApi.run()` (`ppppapi.py:394-411`) lacks `try/finally: self.stopped.set()`, so any malformed UDP packet / `chan >= 8` permanently deadlocks `api.stop()` and `reserve_session()`. |
| 15 | `BUG-08` | High | **UPHELD** | **High** | Verified `web/service/homeassistant.py:216-336`: `stop()` holds non-reentrant `self._lock` across 10s REST DELETE and unbounded `client.loop_stop()`, while paho's thread in `_handle_light_command()` (`L303`) acquires `self._lock` (AB/BA deadlock); `update_state()` (`L325`) drops pre-connect state (`Django1982` PR #128); `_on_connect()` blocks paho thread up to 30s. |
| 16 | `BUG-09` / `OPS-08` | High | **UPHELD** | **High** | Verified `ankerctl.py:112` installs `ExitOnExceptionHandler` (`cli/logfmt.py:37-42`) for `webserver run`. `cli/config.py:86` calls `log.critical()` BEFORE `path.rename(corrupt_path)` (defeating corrupt-config recovery into crash-loop), and `cli/config.py:245-253` kills Flask request threads with uncaught `SystemExit(127)`. |
| 17 | `BUG-10` / `OPS-09` | High | **UPHELD** | **High** | Verified `cli/config.py:93-98` writes unlocked `tmp-<pid>` shared across all Flask/PPPP threads; `merge_config_preferences()` (`L288-306`) wipes `timelapse`, `home_assistant`, `camera`, `filament_service` (including `all_metal_hotend`!), and `active_printer_index` on every re-login; `attempt_config_upgrade()` (`L320`) calls failing `config.load()`. |
| 18 | `BUG-11` | High | **UPHELD WITH CAVEAT** | **High** | Verified `web/lib/service.py:20-32,96-109,291,325-337,523-525,586-601`: lost `start()`/`stop()` wakeups, `replace_service()` resetting `refs[name]=0` while concurrent `get()` hits `assert self.refs[name]` (`AssertionError`), unlocked `tap()`, and wall-clock `Holdoff` (`datetime.now()` on RTC-less Pi). Caveat: narrow concurrency windows, realistically reachable during `VideoQueue` PPPP recycle. |
| 19 | `BUG-12` | High | **UPHELD** | **High** | Verified `web/__init__.py:2136-2143,2242-2249`: `except (RuntimeError, TimeoutError, ConnectionError)` returns WITHOUT sending `cooldown_nozzle` (`M104 S0`), leaving nozzle heated at 180–300°C after heating timeout; `swap/confirm` (`L5347-5380`) checks phase outside `filament_swap_lock` allowing double-spawn extrude. Physical thermal hazard (opt-in legacy swap). |
| 20 | `BUG-13` | High | **UPHELD WITH CAVEAT** | **High** | Verified `web/camera.py:420-447` (unbounded MJPEG buffer after `\xff\xd8`, zombie `ffmpeg` after `kill()` without `wait()`, unclosed `proc.stdout`) and `web/__init__.py:4546-4562,4702-4721,4748-4787` (pre-Response external `ffmpeg` orphan + temp file leaks on timeout/error). Caveat: MJPEG stream issues require `/api/camera/stream` usage; snapshot temp leaks hit all cameras on timeout. |
| 21 | `BUG-14` | High | **UPHELD** | **High** | Verified `libflagship/mqttapi.py:59,99-103,159-161` (ignores paho `loop()` disconnect `rc` -> 90s blindness at 100 Hz; uncaught `json.loads()`) and `web/service/mqtt.py:949-956` (`del self.client` without `disconnect()`, unclosed `_history`, unstopped `_notification_thread` & timelapse capture thread). |
| 22 | `ARCH-01` | High | **DOWNGRADED** | **Medium** | Verified `specification/pppp.stf:181-182` invalid inline `#` comments, `templates/python/pppp.py.tpl:100-105` missing `_Duid.from_string` validation from `libflagship/pppp.py:333-339`, uninitialized submodule, missing `mako`/`lxml`. Downgraded: zero runtime/production impact; dev-only codegen footgun. |
| 23 | `ARCH-02` | High | **DOWNGRADED** | **Medium** | Verified 4 Flask helpers bypass `MqttQueue` (`web/__init__.py:4014,4148,4285,4349`), omit `mqtt_ca_cert`, and `_read_bed_leveling_grid` omits `_disconnect_mqtt_client`. Downgraded to align with `BUG-17` (Medium): low-frequency manual diagnostic endpoints, socket reclaimed on GC/keepalive. |
| 24 | `ARCH-03` | High | **DOWNGRADED** | **Medium** | Verified 6,182-LOC `web/__init__.py`, 7,226-LOC `ankersrv.js`, 7 intra-`web` circular imports (24 lazy imports). Top-level layering has 0 violations; zero direct runtime outage/security impact. Pure structural maintainability debt -> Medium (unifies with `QUAL-02`). |
| 25 | `ARCH-04` / `OPS-12` | High | **UPHELD WITH CAVEAT** | **High** | Verified verbatim: `build-and-publish.yml:130` `ref: master` (fork uses `main`); `hassio-addon/config.yaml:18` & `Dockerfile:1` pull upstream `django1982` (missing fork security fixes); `Dockerfile:63` `CMD --host 0.0.0.0` silently overrides `FLASK_HOST=127.0.0.1` under `network_mode: host` (LAN exposure!); broken `docker-compose.yaml` & `docker-import.sh` (`root`, `-k`, `user_info` fail, `/tmp` leak). Caveat: does not affect bare-metal systemd Pi 3B directly. |
| 26 | `ARCH-05` | High | **DOWNGRADED** | **Medium** | Verified 74% overall coverage (525 passed, 15 skipped stubs in `tests/test_security_validation.py`), 24% on `mqttapi.py`. Downgraded: test-debt / regression exposure rather than an active vulnerability/outage (concrete bugs in uncovered modules are already tracked at High/Critical). |
| 27 | `PERF-03` | High | **UPHELD** | **High** | Verified `libflagship/ppppapi.py:486-510,596-608`: unconditional `Message.parse(resp)[0]` + `str(msg)` on every TX packet (`10.3×` slower), `get/settimeout` + `str(msg)` on every RX packet (`2.6×` slower), and 8-channel `poll()` per packet. Saturates ~85–100% of one Pi 3B core at 720p video rate (1,500 pkt/s). |
| 28 | `PERF-04` | High | **DOWNGRADED** | **Medium** | Verified `cli/config.py:76-107` & `web/__init__.py:6064-6087` (3× `default.json` loads + 3× throwaway `Config()` on `/api/printer/runtime-state`). Downgraded: `~8–12 ms` on Pi 3B every 5s = **`~0.2%` of one core** (page-cached 2 KB file, zero physical SD reads). Sloppy and easy to fix, not High. |
| 29 | `PERF-05` | High | **DOWNGRADED** | **Low** | Verified `web/__init__.py:259` `user_agents` is 100% dead (`112.9 ms` x86 / ~1.2s Pi 3B, +3.2 MiB RSS) and `cli/util.py:9` eagerly imports `flask`. Downgraded to **Low**: on a 24/7 systemd daemon, a one-time ~1.2s boot delay and 0.3% of 1 GB RAM has negligible operational impact (trivial high-ROI cleanup, low severity). |
| 30 | `PERF-06` | High | **DOWNGRADED** | **Medium** | Verified `web/service/history.py:286-303,354-375`: 4× `os.path.realpath()` + 2× `os.path.exists()` per row (300 syscalls/50 rows). Downgraded: user-triggered tab click only (not polled), ~40–90 ms on Pi 3B (below 100 ms UX threshold), zero SD writes. |
| 31 | `PERF-07` | High | **DOWNGRADED** | **Medium** | Verified temp B-tree sort on `get_history(printer_index=0)`, unthrottled `history-prune` thread, and 1.64 MiB WAL over 50 start/finish pairs. Downgraded: 50 prints = weeks of 3D printing (~50–100 KB/day WAL = negligible SD wear vs logs/archives/snapshots), and at default 500-row cap SQL takes ~4–6 ms on Pi 3B. |
| 32 | `QUAL-01` | High | **DOWNGRADED** | **Low** | Verified `ankerctl.py:705` `UnboundLocalError` on `E`. Downgraded to unify with `BUG-24` (**Low**): CLI-only (`ankerctl config login`, never called by Web UI), fires solely on an error path right before `log.critical()` -> `SystemExit(127)`. |
| 33 | `QUAL-02` | High | **DOWNGRADED** | **Medium** | Verified monolith sizes (`web/__init__.py` 6,182 LOC, `ankersrv.js` 7,226 LOC, `mqtt.py` 2,111 LOC, `timelapse.py` 1,581 LOC). Downgraded to align with `ARCH-03`: real maintainability debt, zero standalone runtime outage or security breach. |
| 34 | `QUAL-03` | High | **DOWNGRADED** | **Medium** | Verified `MqttQueue._handle_notification` (277 LOC, CC=104 Grade F, 3× copy-pasted completion blocks at `mqtt.py:1455,1595,1610`). Downgraded: complexity/change-risk indicator; actual behavioral bugs are tracked separately (`BUG-04`, `BUG-05`, `BUG-14`, `BUG-22`). |
| 35 | `OPS-01` | Critical | **UPHELD WITH CAVEAT** | **Critical** | Verified `history.py:84-103,120-130` & `filament.py:340-359,361-380`: catching `sqlite3.DatabaseError` catches `OperationalError` (locked, readonly, disk full) and immediately runs `os.unlink()` with **no backup**. Caveat: startup `_init_db()` only (not per-query), but silent permanent total DB destruction from transient Pi faults justifies Critical. |
| 36 | `OPS-03` | Critical | **DOWNGRADED** | **High** | Verified zero `signal.SIGTERM` handler (`atexit` bypassed on `systemctl stop/restart`) and unclosed DBs/MQTT in `worker_stop()`. Downgraded from Critical: SQLite WAL is ACID crash-safe (uncheckpointed WAL replays on reopen — **no data loss**), systemd default `KillMode=control-group` reaps child `ffmpeg`, and `KillSignal=SIGINT` mitigates immediately. Real 30–60s PPPP slot wedge + HA LWT lag = **High**. |
| 37 | `OPS-04` | High | **UPHELD** | **High** | Verified all 4 leak paths: Werkzeug `?apikey=` into `journalctl`/`ankerctl.log`/`/api/console/logs` (defeating Caddy redaction), `web/notifications.py:375-384` `?apikey=` in `ffmpeg` argv + unscrubbed in `camera.py:11-14`, `APPRISE_KEY` in `apprise_client.py:242` warning, and `user_id` missing from `httpapi.py:36-38`. Unifies `SEC-08` (Medium) -> **High**. |
| 38 | `OPS-05` | High | **DOWNGRADED** | **Medium** | Verified Werkzeug `app.run()`, missing `ProxyFix`, missing `SESSION_COOKIE_SECURE`. Downgraded: the High DoS component of Werkzeug is already tracked in `SEC-06`; remaining gaps are `SEC-09` (Medium, 1-line env fix `FLASK_SESSION_COOKIE_SECURE=true`) + cosmetic `:80`/`http://` URLs & `127.0.0.1` access log IP. |
| 39a | `OPS-06` | High | **UPHELD** | **High** | Verified 6× unrotated `FileHandler` with double-writes (`cli/logfmt.py:53-71`), zero byte cap on `gcode_archive/` (500 prints = 10–25 GB), retained raw timelapse JPGs, unpruned `.bed` files, and Mosquitto `log_type all`. On a 16–32 GB Pi SD card, disk exhaustion cascades directly into `OPS-01` DB wipe. |
| 39b | `OPS-07` | High | **UPHELD WITH CAVEAT** | **High** | Verified verbatim: `GET /api/snapshot` (`web/__init__.py:4771`) unconditionally calls `save_manual_snapshot()`, which shares `_max_videos` (10) with archived timelapse folders and calls `shutil.rmtree()` (`timelapse.py:1108-1160`). HA registers `/api/snapshot` as both `url_template` (`homeassistant.py:557,564`) and MJPEG `still_image_url` (`L606,680`). Caveat: requires HA or client polling `/api/snapshot` (and MQTT discovery URL omits `?apikey=`, whereas MJPEG `still_image_url` includes it). |
| 39c | `OPS-10` | High | **UPHELD** | **High** | Verified `cli/model.py:52-94,108-123`: `merge_dict_defaults` gives `default.json` permanent precedence over `TIMELAPSE_*`, `HA_MQTT_*`, and `FILAMENT_*` env vars, silently breaking `/etc/ankerctl.env`, `.env`, and HA Add-on UI option edits after first config save (and enabling `SEC-04` override of `TIMELAPSE_CAPTURES_DIR`). |
| 39d | `OPS-11` | High | **DOWNGRADED** | **Medium** | Verified 18 unprotected `int()`/`float()` env parsers (`cli/model.py`, `web/__init__.py:1135-1148`, `history.py:61-62`) and empty `FLASK_PERMANENT_SESSION_LIFETIME=` HTTP 500 (`web/__init__.py:626`). Downgraded to unify with `QUAL-07` (**Medium**): requires invalid/empty operator env config and fails fast/visibly rather than causing silent corruption or security failure. |

---

## 3. Cross-Viewpoint Contradictions & Severity Conflicts Resolved

| Conflict | Reports Involved | Authoritative Resolution | Exact Code / Evidence Proof |
|---|---|---|---|
| **Status of `H1` timelapse deadlock** | `ARCH-09` ("already fixed") vs `BUG-03` ("still open") | **`BUG-03` is RIGHT; `ARCH-09` is REFUTED.** `H1` is only partially fixed and still deadlocks for 12s. | `web/service/timelapse.py:799-803` removed `with self._lock:` only from `_capture_loop`'s `finally:` block. `_stop_capture_thread()` (`L778-782`) is still invoked inside `with self._lock:` at `L584, 679, 732` while `_capture_loop`/`_take_snapshot` still acquires `self._lock` at `L277` (`is_capture_paused`), `L247` (`_set_recovery_state` via `_await_video_frame`, `L859`, and `_request_video_recovery` at `L869, 877`). |
| **`Wire` implementation in `libflagship/ppppapi.py`** | `VP1 Table 2.2` (`multiprocessing.Pipe`) vs `VP2`/`VP4` (`bytearray` + `Condition`) | **`VP2` and `VP4` are RIGHT; `VP1 Table 2.2` is REFUTED.** | `libflagship/ppppapi.py:118-141`: `class Wire` uses `self.buf = bytearray()` and `self._cond = Condition()` (migrated off `multiprocessing.Pipe` in upstream PR #93 / `c197b8d`). |
| **`ankerctl.py:705` `UnboundLocalError` severity** | `QUAL-01` (High) vs `BUG-24` (Low) | **Unified Severity: `Low`** (`BUG-24` upheld, `QUAL-01` downgraded). | `ankerctl.py:688-706` is CLI-only (`ankerctl config login`, unused by Web UI) and runs solely on an error branch right before `log.critical(...)` -> `SystemExit(127)`. |
| **`FilamentStore._connect()` missing `self._lock`** | `BUG-06` (High) vs `QUAL-04` (High) vs `OPS-18` (Medium) | **Unified Severity: `Medium`** (`OPS-18` upheld, `BUG-06`/`QUAL-04` downgraded). | `web/service/filament.py:332,362,448,457,474,503,522` + repo-wide `git grep "_connect("` confirm 100% of current production callers already hold `self._lock` and zero background threads exist in `FilamentStore`. |
| **Plaintext `?apikey=` / `APPRISE_KEY` / `user_id` log leaks** | `SEC-08` (Medium) vs `OPS-04` (High) | **Unified Severity: `High`** (`OPS-04` upheld). | Defeats Caddy's explicit log-redaction hardening (`docs/operations/caddy-and-slicer-access.md:56-60`) and leaks master `ANKERCTL_API_KEY` into `journald`, `ankerctl.log`, browser-readable `/api/console/logs`, and `ffmpeg` `/proc/<pid>/cmdline`. |
| **Missing `SESSION_COOKIE_SECURE` / `ProxyFix` / dev server** | `SEC-09` (Medium) vs `OPS-05` (High) | **Unified Severity: `Medium`** (with Werkzeug DoS tracked separately in `SEC-06` High). | Separating `SEC-06` avoids double-counting; remaining gaps are `SEC-09` (1-line env fix `FLASK_SESSION_COOKIE_SECURE=true`) + cosmetic reverse-proxy host/scheme formatting. |
| **`_read_bed_leveling_grid` MQTT leak** | `ARCH-02` (High) vs `BUG-17` (Medium) | **Unified Severity: `Medium`** (`BUG-17` upheld, `ARCH-02` downgraded). | Low-frequency user-triggered diagnostic route; socket closes on GC/keepalive. |
| **Unprotected `int()`/`float()` env parsers** | `OPS-11` (High) vs `QUAL-07` (Medium) | **Unified Severity: `Medium`** (`QUAL-07` upheld, `OPS-11` downgraded). | Requires malformed/empty operator env value and fails fast/loudly on startup or login. |

---

## 4. Detailed Refutation, Verification, and Calibration Notes

### 4.1 `SEC-01` — DOWNGRADED (`Critical` -> `High`)
- **All 5 technical defects independently confirmed:**
  - `web/service/filament.py:15,18,466-471`: `filament_diameter` is absent from `_TEXT_FIELDS` and `_TEMP_BOUNDS` (stored verbatim as string in SQLite `REAL` column), injected unescaped into `tr.innerHTML` at `static/ankersrv.js:6767`; `_SANITIZE_RE` caps at `{0,1000}`.
  - `static/ankersrv.js:224-229`: `escapeHtml()` uses `div.appendChild(document.createTextNode(...)); return div.innerHTML`, which never escapes `"` or `'`. Confirmed attribute-breakout sinks at `L6757-6758` (`p.color`), `L3763` (`<img src="${safeUrl}" alt="${safeAlt}" ... onerror="this.remove()">` — first `onerror=` wins in HTML parsing), and `L4461` (`<input ... aria-label="Select ${safeFilename}">` — allows zero-click `autofocus onfocus=`). `web/service/history.py:424-465` stores `filename` verbatim without stripping quotes.
  - `web/__init__.py:4196,4212`: `_proxy_preview_image_response()` returns `Response(data, mimetype=content_type)` with upstream MIME type.
  - `web/__init__.py:5990`: CSP allows `script-src 'self' 'unsafe-inline'`.
  - `web/__init__.py:3517`: `GET /api/settings/camera` embeds plaintext `ANKERCTL_API_KEY` into returned URLs.
- **Why `High` rather than `Critical`:**
  1. `POST/PUT /api/filaments` requires **prior authenticated JSON write access** (immune to simple cross-origin HTML `<form>` CSRF because handler requires JSON body).
  2. Untrusted `.gcode` filename XSS requires a filename containing a literal `"` character (disallowed on Windows NTFS; feasible via Linux/macOS/printer USB/MQTT) AND user navigation to the History/GCode tab.
  3. Proxied thumbnail `Content-Type` (`text/html`, `image/svg+xml`) is **inert** when rendered inside `<img src>` (normal UI); script execution requires the user to navigate directly to `/api/history/<id>/thumbnail` or `/api/files/printer/thumbnail` in a top-level browsing context.
  4. Under standard CVSS v3.1 calibration, Stored XSS with `PR:L` or `UI:R` that escalates to API-key theft + printer control scores **High (~8.0–8.7)**, not Critical (9.0+). It remains the **#1 security remediation priority**.

### 4.2 `SEC-02` — UPHELD (`High`)
- **PSL Evidence (local system Public Suffix List, identical to `publicsuffix.org`):**
  `/usr/share/publicsuffix/public_suffix_list.dat:15934-15937`:
  ```text
  // Tailscale Inc. : https://www.tailscale.com
  // Submitted by David Anderson <<email>>
  ts.net
  *.c.ts.net
  ```
  Because `ts.net` (and `*.c.ts.net`), **not** `*.ts.net`, is on the PSL, the registrable domain (eTLD+1) for `<pi-host>.<tailnet>.ts.net` is `<tailnet>.ts.net`. Every sibling host `https://<other>.<tailnet>.ts.net` is **same-site** and causes browsers to attach the 365-day `SameSite=Strict` session cookie.
- **Code Evidence:** `web/__init__.py:6111-6182` authorizes `POST /api/files/local` (`multipart/form-data`, Caddy `basic_auth`-exempt per `docs/operations/caddy-and-slicer-access.md:31`) solely on `_session_is_authenticated()` with zero `Origin`/`Sec-Fetch-Site` or CSRF validation. All 5 `@sock.route` handlers (`L2406, 2439, 2567, 2726, 2748`) run `_validate_ws_auth(sock)` after HTTP 101 upgrade with zero `Origin` check. **Fully UPHELD.**

### 4.3 `SEC-03` — UPHELD WITH CAVEAT (`High`; `ffmpeg` Local-File-Read Sub-Claim **REFUTED**)
- **Refuted Sub-Claim (`web/camera.py` `ffmpeg` HLS/concat `file://` read):**
  VP3 claimed that omitting `-protocol_whitelist` lets an attacker-controlled HTTP server return an `.m3u8` or `.ffconcat` referencing `file:///etc/passwd` or `file:///home/pi/.config/ankerctl/default.json` to read local files. Empirical offline test against modern `ffmpeg` (`/usr/bin/ffmpeg` n9.1, inheriting upstream CVE-2016-1897 hardening present since ffmpeg 3.x / Debian Bookworm 5.1+):
  ```text
  === /test.m3u8 (file:///.../secret_probe.txt) rc=183 ===
  URL file:///.../secret_probe.txt is not in allowed_segment_extensions
  === /file.m3u8 (file:///.../probe.ts) rc=183 ===
  [file @ ...] Protocol 'file' not on whitelist 'http,https,tls,rtp,tcp,udp,crypto,httpproxy,data'!
  === /test.ffconcat (file:///.../secret_probe.txt) rc=255 ===
  Unsafe file name 'file:///.../secret_probe.txt' ... Operation not permitted
  ```
  Modern `ffmpeg` blocks HTTP-loaded HLS `file://` by default AND blocks `ffconcat` `file://` via default `-safe 1`.
- **Upheld Vectors (keeping `SEC-03` at `High`):**
  1. **HTTP SSRF via `ffmpeg`:** Tested `/ssrf.m3u8` -> `hit_internal: ['/internal_secret.ts']` (both direct `http://127.0.0.1` URLs and `.m3u8` segment redirects hit loopback/private/tailnet HTTP services). Adding `-protocol_whitelist http,https,tcp,tls,rtsp,rtmp,udp,rtp` remains good defense-in-depth against `crypto`/`data` and redirect edge cases.
  2. **MQTT-driven `_fetch_remote_image` SSRF (`web/__init__.py:4184-4202`):** `preview_url` comes from external MQTT messages (no `ankerctl` admin write required), checks only `http(s)://`, follows 302 redirects to loopback/RFC1918/Tailscale/metadata, and calls unbounded `remote.read()`.
  3. **Home Assistant `urllib.request.urlopen` `file://` & `HA_TOKEN` exfiltration (`web/service/homeassistant.py:141-142,609-631` + `web/__init__.py:3643-3679`):** Zero scheme/host validation on `ha_base_url`; `urllib` natively opens `file://` and `ftp://`; if `HA_TOKEN` is in env while `HA_BASE_URL` is unset, authenticated `POST /api/settings/mqtt` redirects `Authorization: Bearer <HA_TOKEN>` to an attacker endpoint.
  4. **Apprise test SSRF & unbounded attachment download (`apprise_client.py:240,257-290`):** Confirmed.

### 4.4 `SEC-04` — UPHELD WITH CAVEAT (`High`)
- **Verified:** `web/timelapse_settings.py:51-53,90-116` stores any `output_dir` path; `web/service/timelapse.py:167-168` applies it live (and `OPS-10` `Config > Env` ensures `TIMELAPSE_CAPTURES_DIR` env var does **not** prevent the override!).
- **Verified `shutil.rmtree` reachability (`web/service/timelapse.py:985-1028,1529`):** For `printer_index == 0`, `_media_name_belongs_to_this_printer(name, meta=None)` returns `True` for **any** directory whose name does not start with `"printer_"` (no `.meta` file required). Thus setting `output_dir` lets an authenticated caller create arbitrary directories (`os.makedirs`), read/delete arbitrary `.mp4` files in `<output_dir>`, read/delete `.jpg` files in `<output_dir>/snapshots/*`, and run `shutil.rmtree()` on any subdirectory under `<output_dir>/snapshots/`.
- **Caveat:** Requires authenticated write (API key / session + Caddy `basic_auth` on Pi), and `rmtree` is constrained to children of a `snapshots/` subdirectory beneath `output_dir`. Still a **High** web-API-to-host-filesystem boundary break.

### 4.5 `SEC-05` — UPHELD WITH CAVEAT (`High`)
- **Verified:** `web/__init__.py:2863-2946`, `web/config.py:47-87`, `static/tabs/setup.html:87,193,697` leak account email, 10-char prefixes of `user_id`/`auth_token`, full printer SN, LAN IP, Wi-Fi MAC, P2P DUID, hosts, and `ankerctl_root` on unauthenticated `GET /`. `web/__init__.py:6001-6037` omits `/api/files/printer` (which triggers live outbound MQTT storage probes!) and `/api/printer/alerts` from `_PROTECTED_GET_PATHS`.
- **Caveat:** On the **live Pi 3B**, Caddy `basic_auth` blocks unauthenticated requests to all three endpoints (reducing live-Pi exposure to Low/defense-in-depth). For **upstream/Docker/LAN deployments** relying on `ANKERCTL_API_KEY` alone, this directly defeats `_PROTECTED_GET_PATHS` -> **High**.

### 4.6 `SEC-06` — UPHELD WITH CAVEAT (`High`)
- **Exact Werkzeug `3.1.9` Source Verified (`werkzeug/serving.py:303,343-368`):**
  Werkzeug sends `HTTP/1.1 401 Unauthorized` + `Connection: close` and flushes `self.wfile`, then unconditionally enters `finally:` with:
  ```python
  while selector.select(timeout=0.01):
      data = self.rfile.read(10_000_000)
      total_size += len(data)
      total_reads += 1
      if not data or total_size >= 10_000_000_000 or total_reads > 1000:
          break
  ```
- **Empirical Loopback Verification (against live Werkzeug `ThreadedWSGIServer`):**
  - Sending `POST /api/files/local` with >8 KB body (exceeding `BufferedReader` buffer so bytes remain in the kernel socket) then stalling: `active_threads` climbed from 2 -> 7 across 5 stalled clients and stayed pinned indefinitely until client close (zero socket timeout in `BufferedReader.read(10_000_000)`!).
  - Streaming 50 MB into a 401 endpoint: Werkzeug drained all 50.0 MB and spiked single-thread `maxrss` by `+19.7 MB`.
- **Crucial Deployment Caveat (Live Pi Behind Caddy):**
  - On **direct/Docker/LAN deployments**, pre-auth thread-pinning and 10 GB draining are 100% directly exploitable.
  - On the **live Pi 3B behind Caddy**, Go's `net/http.Transport` receives Werkzeug's early `401` + `Connection: close`, forwards the 86-byte response into the client's send buffer, and tears down the upstream `127.0.0.1:4470` TCP socket, sending `FIN`/EOF to Werkzeug's `rfile.read()`. That prevents indefinite slowloris thread-pinning against Werkzeug behind Caddy and bounds Werkzeug per-request draining to in-flight TCP window bytes. However, Caddy lacks `request_body { max_size ... }` on exempt `/api/files/local`, concurrent fast bursts still trigger 10 MB loopback drains, and post-auth 512 MB uploads (`6.89×` RAM amplification) still OOM the Pi. **UPHELD WITH CAVEAT (High).**

### 4.7 `SEC-07` — DOWNGRADED (`High` -> `Medium`)
- **Verified:** `web/__init__.py:518-549` emits `echo %ANKERCTL_DIR%` unquoted inside a `|| (...)` block, enabling `cmd.exe` metacharacter injection (`&`, `|`, `>`, `)`).
- **Downgrade Rationale:** Requires authenticated JSON POST (no simple `<form>` CSRF), has zero impact on the Linux Pi 3B host, and requires the operator to download and manually execute the tampered `.bat` on Windows. Textbook **Medium**.

### 4.8 `BUG-06` / `QUAL-04` — DOWNGRADED (`High` -> `Medium`)
- **Verified (`web/service/filament.py` + `git grep "_connect("`):**
  - Every public and internal production caller in `FilamentStore` (`list_all` L448, `get` L457, `create` L474, `update` L503, `delete` L522, `_init_db` L362, `close` L332) **already wraps `_connect()` inside `with self._lock:`**.
  - Unlike `PrintHistory` (which spawns `history-prune` daemon threads), `FilamentStore` spawns **no background threads**.
  - `git grep "_connect("` confirms **zero** production callers outside `FilamentStore` (`tests/test_filament_api.py:644,688` are test-only). `duplicate()` (`L534-539`) performs locked `get()` then locked `create()` — a minor benign TOCTOU, not SQLite transaction corruption.
- **Downgrade Rationale:** VP2's reproduction bypassed the public API by calling private `store._connect()` directly. With zero active production trigger today, this is a **Medium** latent defensive-contract parity bug (matching `OPS-18`).

### 4.9 `ARCH-01`, `ARCH-02`, `ARCH-03`, `ARCH-05`, `QUAL-02`, `QUAL-03` — DOWNGRADED (`High` -> `Medium`)
All six findings are **100% factually confirmed**, but rated `High` using internal discipline-specific scales rather than unified production-impact severity:
- **`ARCH-01` (Medium):** Broken `transwarp` codegen (`specification/pppp.stf:181-182` inline `#` comments, `_Duid.from_string` template drift, missing `mako`/`lxml`) has **zero runtime impact** until a developer edits `.stf` specs and runs `make update`.
- **`ARCH-02` (Medium):** Direct `cli.mqtt.mqtt_open()` in 4 Flask helpers and missing `_disconnect_mqtt_client()` in `_read_bed_leveling_grid` (`web/__init__.py:4014`) affect low-frequency user-triggered diagnostic actions; unified with `BUG-17` (Medium).
- **`ARCH-03` & `QUAL-02` (Medium):** Monolithic files (`web/__init__.py` 6,182 LOC, `ankersrv.js` 7,226 LOC, `mqtt.py` 2,111 LOC, `timelapse.py` 1,581 LOC) and 7 intra-`web` circular imports (with 0 top-level layering violations) represent structural maintainability debt, not active runtime failures.
- **`QUAL-03` (Medium):** `MqttQueue._handle_notification` (`CC=104`, Grade F, 3× duplicated completion blocks) is a complexity/maintainability indicator; actual behavioral bugs inside `mqtt.py` are already tracked separately as High (`BUG-04`, `BUG-05`, `BUG-14`).
- **`ARCH-05` (Medium):** 74% overall coverage (525 passing deterministic tests, 15 skipped security stubs in `tests/test_security_validation.py`, 24% on `mqttapi.py`) is test debt; concrete defects in uncovered paths are tracked individually.

### 4.10 `PERF-04`, `PERF-05`, `PERF-06`, `PERF-07` — DOWNGRADED (`High` -> `Medium` / `Low`)
All four performance measurements are **empirically accurate**, but their Pi 3B operational severity was inflated relative to `PERF-01`/`PERF-02` (OOM/stall) and `PERF-03` (100% core saturation during 720p video):
- **`PERF-04` (`High` -> `Medium`):** `GET /api/printer/runtime-state` taking `~8–12 ms` on Pi 3B every **5 seconds** equals **`~0.2%` of one CPU core**, and the ~2 KB `default.json` sits in Linux page cache (zero physical microSD reads). Worth fixing cleanly (especially ordering `_check_api_key` ahead of `_block_unsupported_device`), but not High.
- **`PERF-05` (`High` -> `Low`):** Dead `user_agents` import (`web/__init__.py:259`) costs a **one-time ~1.2 s boot delay** and **3.2 MiB RSS** (0.3% of 1 GB RAM) on a 24/7 systemd daemon. Trivial 1-line cleanup with high ROI, but **Low** severity.
- **`PERF-06` (`High` -> `Medium`):** `PrintHistory._decorate_entry()`'s 300 `realpath`/`exists` syscalls per 50-row page take `~40–90 ms` on Pi 3B ONLY when a user manually clicks the History tab (unpolled, below 100 ms UX threshold, zero SD writes).
- **`PERF-07` (`High` -> `Medium`):** 50 `record_start`+`record_finish` cycles growing WAL by `1.64 MiB` corresponds to **weeks of 3D printing** (~50–100 KB/day — negligible SD wear compared to GCode archives, unrotated logs, or 10s snapshot churn under `OPS-07`). At default 500-row cap, the unindexed SQL takes `~4–6 ms` on Pi 3B.

### 4.11 `QUAL-01` — DOWNGRADED (`High` -> `Low`)
- **Verified:** `ankerctl.py:688-706` references `E` at line 705 after leaving `except libflagship.httpapi.APIError as E:`, raising `UnboundLocalError` in Python 3.
- **Downgrade Rationale:** Affects ONLY the interactive CLI subcommand `ankerctl config login` (never called by Web UI), and fires solely on a non-CAPTCHA error branch immediately before `log.critical()` -> `SystemExit(127)`. Impact is limited to an ugly traceback instead of the API error string. Unified with `BUG-24` at **Low**.

### 4.12 `OPS-03`, `OPS-05`, `OPS-11` — DOWNGRADED (`Critical`->`High`, `High`->`Medium`, `High`->`Medium`)
- **`OPS-03` (`Critical` -> `High`):** Confirmed zero `SIGTERM` handler (`atexit` skipped on `systemctl stop/restart`) and unclosed DB/MQTT handles in `worker_stop()`. However:
  1. SQLite WAL mode (`PRAGMA journal_mode=WAL`, `synchronous=NORMAL`) is **ACID crash-safe against `SIGTERM`/`SIGKILL`** — uncheckpointed WAL frames replay cleanly on next open (no data loss).
  2. Under `systemd`'s default `KillMode=control-group`, child `ffmpeg` processes in the service cgroup are terminated automatically on stop/restart.
  3. A 1-line unit override (`KillSignal=SIGINT`) immediately mitigates the signal gap.
  4. Real impact (30–60s wedged PPPP slot, delayed HA LWT offline, unclosed camera stream on every restart) is **High**, not Critical.
- **`OPS-05` (`High` -> `Medium`):** The High DoS risk of Werkzeug's dev server is already counted in `SEC-06` (High). The independent parts of `OPS-05` are `SEC-09` (Medium — missing `SESSION_COOKIE_SECURE`, immediately fixable via `FLASK_SESSION_COOKIE_SECURE=true`) and missing `ProxyFix` (cosmetic `:80`/`http://` URLs and `127.0.0.1` access-log IP). Unifying at **Medium** eliminates double-counting.
- **`OPS-11` (`High` -> `Medium`):** All 18 unprotected `int()`/`float()` env parsers and empty `FLASK_PERMANENT_SESSION_LIFETIME=` HTTP 500 are verified verbatim (`cli/model.py:55-92`, `web/__init__.py:626,1135-1148`, `history.py:61-62`). Requires operator misconfiguration (invalid/empty value in `.env`) and fails fast/visibly; unified with `QUAL-07` at **Medium**.

### 4.13 Key Upheld Caveats (`BUG-01`, `BUG-05`, `BUG-11`, `BUG-13`, `ARCH-04`/`OPS-12`, `OPS-01`, `OPS-07`)
- **`BUG-01` (Critical — Upheld with Caveat):** Unquestionably Critical for multi-printer Linux installs (where concurrent streaming/probing/uploads silently steal 100% of UDP `:32108` traffic and cross-talk across printer IPs). On the single-printer live Pi (`PRINTER_INDEX=0`), `reserve_session(0)` and `_maybe_start_pppp_probe` (`L2494`) prevent collisions during normal uploads/probes; only clicking **LAN Search** or running Debug PPPP test while streaming triggers it.
- **`OPS-01` (Critical — Upheld with Caveat):** Only runs in `_init_db()` at startup (not steady-state queries), but because `sqlite3.OperationalError` subclasses `sqlite3.DatabaseError`, a single transient startup fault (disk full from `OPS-06`, readonly remount, 10s lock contention) executes `os.unlink()` on `history.db` / `filament.db` with **zero backup** -> permanent silent data loss warrants Critical.
- **`OPS-07` (High — Upheld with Caveat):** Verified verbatim (`web/__init__.py:4771`, `timelapse.py:1108-1160`, `homeassistant.py:557,564,606,680`). Caveat: requires Home Assistant (or another automated client) polling `GET /api/snapshot`; note MQTT Discovery `url_template` omits `?apikey=` (so auth rejects it unless unkeyed), whereas HA MJPEG integration `still_image_url` (`_ha_web_urls`) DOES include `?apikey=` and will wipe all 10 archived timelapse collections in ~100 seconds of dashboard viewing.
- **`BUG-05`, `BUG-11`, `BUG-13`, `ARCH-04`/`OPS-12` (High — Upheld with Caveat):** All verified verbatim; each carries clear environmental preconditions (init error for `BUG-05`; concurrent `replace_service` / viewer churn for `BUG-11`; `/api/camera/stream` or snapshot timeouts for `BUG-13`; Docker/HA/release workflows rather than bare-metal systemd Pi 3B for `ARCH-04`/`OPS-12`) that matter for remediation sequencing without invalidating their High rating.
