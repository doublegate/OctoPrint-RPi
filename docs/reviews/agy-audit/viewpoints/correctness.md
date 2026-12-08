# Viewpoint 2: Correctness and Bugs Audit (`BUG-`)

**Target:** `doublegate/ankermake-m5-protocol` (`ankerctl`) @ commit `2d176d6f8fd99fe448cf745c53fee084c4bcfaf3`  
**Audit Date:** 2026-11-28  
**Runtime:** CPython 3.11.15, `paho-mqtt==2.1.0`, `flask==3.1.3`, `flask-sock==0.7.0`, Linux x86_64  
**Scope:** Full Python codebase (`web/`, `libflagship/`, `cli/`, `ankerctl.py`), targeted JS (`static/ankersrv.js` for `CODE_REVIEW_REPORT.md` items L1/L2 and timestamp parsing), `CODE_REVIEW_REPORT.md` verification, 5-run pytest flakiness assessment, and local offline reproductions.

---

## 1. Executive Summary

The codebase received a substantial stability pass in upstream PRs `#90`–`#95` and the recent fork fix `1856632` (`PrintHistory._connect()` locking). The unit test suite passes deterministically (`525 passed, 15 skipped, 9 warnings` across 5 consecutive runs, 0% flake rate).

However, line-by-line review and local in-process reproductions reveal **24 confirmed correctness, concurrency, resource-leak, protocol, and thermal-safety bugs** (`2 Critical`, `12 High`, `9 Medium`, `1 Low`), including **several `CODE_REVIEW_REPORT.md` findings that were only partially fixed or skipped** (`H1`, `M2`, `M4`, `M5`, `L4` sister bug, `L7`):

| Severity | Count | Confirmed | Suspected | Highlights |
|---|---:|---:|---:|---|
| **Critical** | 2 | 2 | 0 | Fixed UDP `:32108` `SO_REUSEADDR` silently steals 100% of PPPP packets across printers/probes/uploads (`BUG-01`); $O(N^2)$ `split_chunks()` + 6.5× RAM amplification causes multi-minute stalls & Pi 3B OOM (`BUG-02`) |
| **High** | 12 | 12 | 0 | Residual H1 12s timelapse deadlock (`BUG-03`); 120s sync ffmpeg under `_state_lock` (`BUG-04`); 11 unguarded `self._ha` + 7 `mqtt.timelapse` None crashes (`BUG-05`); `FilamentStore._connect()` missing lock (`BUG-06`); `AnkerPPPPBaseApi.run()` permanent `stop()`/`reserve_session()` hang (`BUG-07`); `HomeAssistantService.stop()` AB/BA deadlock (`BUG-08`); `ExitOnExceptionHandler` breaks corrupt-config recovery (`BUG-09`); `BaseConfigManager.save()` race + re-login wipes user settings including `all_metal_hotend` (`BUG-10`); `Service` start/stop lost wakeups & `ServiceManager` `AssertionError` (`BUG-11`); filament swap leaves nozzle heated on timeout & double-spawns extrude (`BUG-12`); unbounded MJPEG buffer OOM + zombie ffmpeg + temp leaks (`BUG-13`); `mqttapi.fetch()` 90s disconnect blindness (`BUG-14`) |
| **Medium** | 9 | 9 | 0 | `CyclicU16` wraparound packet drop (`BUG-15`); binary parser edge cases (`BUG-16`); PPPP/bed-leveling/log leaks (`BUG-17`); `/api/ankerctl/server/reload` skips `register_services` (`BUG-18`); `..`/UTF-8 `ENAMETOOLONG` filenames & wrong video sort (`BUG-19`); UTC/local timezone & DST/wall-clock bugs (`BUG-20`); L7 uncaught DB recreate + missing `mqtt` guards + dead camera integration URLs + `/ws/ctrl` crash (`BUG-21`); HA forwarding logic bugs (`BUG-22`); `VideoQueue`/`AppriseNotifier`/`FileTransferService` races (`BUG-23`) |
| **Low** | 1 | 1 | 0 | `ankerctl.py` `UnboundLocalError`/`AttributeError` + `paho-mqtt` Callback API v1 deprecation (`BUG-24`) |
| **Total** | **24** | **24** | **0** | All 24 findings verified locally without contacting any real printer or cloud host |

**Deployment risk profile (Raspberry Pi 3B, 1 GB RAM, RTC-less):**
- **Memory/CPU:** A 15 MiB GCode upload peaks at **97.6 MiB** in Python heap (6.5× amplification), and `split_chunks()` takes **2.44s** for 20 MiB on an i9-10850K (`O(N^2)` — minutes to hours on a Pi 3B for 100–512 MiB files). Unbounded MJPEG frame buffering (`BUG-13`) and unrotated log files (`BUG-17`) compound OOM/SD-fill risks.
- **Multi-printer:** Fixed UDP port `32108` with `SO_REUSEADDR` (`BUG-01`) makes simultaneous PPPP video/timelapse/upload/probe across two printers fundamentally broken on Linux (the second socket silently steals 100% of unicast packets).
- **RTC-less NTP/DST clock steps:** `Holdoff`, `PPPPService`, `Channel`, `AnkerMQTTBaseClient`, and `cli.pppp.pppp_open` all use wall-clock `datetime.now()` for durations/deadlines (`BUG-11`, `BUG-20`), which can freeze reconnects for an hour on backward clock steps.

---

## 2. `CODE_REVIEW_REPORT.md` (2026-06-11 @ `64b8b2b`) Status Matrix vs HEAD `2d176d6`

Every finding in `CODE_REVIEW_REPORT.md` was audited line-by-line against `2d176d6` and its fix commits (`3fc61d3`, `0d4d64a`, `66f88ed`, `c197b8d`, `a2ae708`, `54ee458`, `1856632`):

| ID | Original Finding | Fix Commit | Status @ `2d176d6` | Verification & Residual Findings |
|---|---|---|---|---|
| **H1** | Timelapse join-under-lock 12s deadlock | `3fc61d3` (#90) | **PARTIALLY FIXED (STILL OPEN)** | Only removed `with self._lock:` from `_capture_loop`'s `finally` (`timelapse.py:798-803`). `_stop_capture_thread()` STILL calls `join(timeout=12)` inside `with self._lock:` (`timelapse.py:584, 679, 732`), while `_capture_loop` / `_take_snapshot` STILL acquires `self._lock` in `is_capture_paused()`, `_await_video_frame()`, `_set_recovery_state()`, and `_request_video_recovery()`. **Confirmed 12s deadlock -> `BUG-03`.** |
| **H2** | Apprise sync snapshot under `_state_lock` | `0d4d64a` (#91) | **FIXED** (with minor gaps) | Moved dispatch to `_notification_worker` thread + `_notification_queue` (`mqtt.py:121-127, 1682-1703`). Residual: queue is unbounded (`queue.Queue()`), thread has no shutdown sentinel on `worker_stop()`, and `cleanup_attachments()` is not in `finally:` (`BUG-14`). |
| **H3** | `_timelapse.start_capture` missing None-guard | `3fc61d3` (#90) | **FIXED** (same class open elsewhere) | Guarded at `mqtt.py:395, 423`. However, 7 Flask timelapse routes (`web/__init__.py:5465-5653`) dereference `mqtt.timelapse` unguarded, and **all 11** `self._ha.*` calls in `mqtt.py` lack None-guards despite `worker_init()` setting `self._ha = None` on error (`BUG-05`). |
| **M1** | Unbounded `/ws/mqtt` and `/ws/upload` queues | `66f88ed` (#92) | **FIXED** | Bounded via `MQTT_STREAM_QUEUE_MAX = 500` and `UPLOAD_STREAM_QUEUE_MAX = 500` (`web/__init__.py:366-367, 2427, 2737`). |
| **M2** | Sync orphan timelapse assembly on init | `0d4d64a` (#91) | **PARTIALLY FIXED (OPEN IN 2 OTHER PATHS)** | `_scan_in_progress_captures()` now spawns daemon threads (`timelapse.py:1230, 1256`). However, `fail_capture()` (`timelapse.py:756`) and `start_capture()` stale recovery (`timelapse.py:661`) STILL run 120s ffmpeg synchronously on the MQTT worker thread while holding `_state_lock` (`BUG-04`). |
| **M3** | DB recreate leaves `-wal`/`-shm` sidecars | `3fc61d3` (#90) | **FIXED** | Both `history.py:99-103` and `filament.py:355-359` now unlink `-wal` and `-shm` on corruption recreate. |
| **M4** | Upload holds entire GCode multiple times in RAM | `c197b8d` (#93) | **PARTIALLY FIXED (STILL OPEN)** | Lowered `UPLOAD_MAX_MB` default 2048 -> 512 (`web/__init__.py:555`) and used `memoryview` in `Channel.write` (`ppppapi.py:286`). **Missed** `cli/util.py:120-126` `split_chunks()` (`O(N^2)` bytes slicing) and 4× full-file UTF-8 decode + `splitlines()` passes -> **6.5× RAM amplification confirmed (`BUG-02`)**. |
| **M5** | PPPP `Wire` pipe + unsynchronized `Channel` | `c197b8d` (#93) | **PARTIALLY FIXED (RESIDUAL RACES)** | `Wire` replaced with `bytearray` + `Condition` (`ppppapi.py:118-141`); `Channel._tx_lock` added for `backlog`. Residual: `skip_rx_gap()` (`ppppapi.py:232`) and `_resync_xzyh()` (`pppp.py:424, 428`) mutate `rx.buf` without `rx._cond`; `reset_tx()` (`ppppapi.py:322-329`) mutates `txqueue`/`acks`/`tx_ack` under `self.lock` while `poll()`/`rx_ack()` do not hold `self.lock` (`BUG-15`). |
| **M6** | Double channel-1 draining in `PPPPService` | `66f88ed` (#92) | **FIXED** | Unconditional `_drain_xzyh(chan=1)` removed (`web/service/pppp.py:493-536`). |
| **L1** | `AutoWebSocket._message` double `JSON.parse` | `a2ae708` (#94) | **FIXED** | Guarded with `if (!this.is_open && typeof event.data === "string")` (`static/ankersrv.js:1318`). |
| **L2** | Video WS `event.data.slice(0)` extra copy | `a2ae708` (#94) | **FIXED** | Pushes `event.data` directly (`static/ankersrv.js:1843`). |
| **L3** | `send_gcode()` trailing `time.sleep(0.1)` | `a2ae708` (#94) | **FIXED** | Sleeps only between commands (`web/service/mqtt.py:1952-1960`). |
| **L4** | `_connect()` None-check on `self._conn` | `3fc61d3` (#90) + `1856632` | **PARTIALLY FIXED (LOCK MISSING IN `FilamentStore`)** | None-check added to both `history.py:145` and `filament.py:321`. Commit `1856632` added `with self._lock:` to `PrintHistory._connect()`, **but `FilamentStore._connect()` (`filament.py:318-328`) still does NOT hold `self._lock`**, leaving the `_connect()` vs `close()` / concurrent-tx race open (`BUG-06`). |
| **L5** | `web/service/pppp.py` using root logger | `a2ae708` (#94) | **FIXED** (minor gap) | Uses `log = logging.getLogger("pppp")` (`pppp.py:19`). Note `cli/logfmt.py:58-64` does not attach a dedicated `pppp.log` FileHandler (`BUG-17`). |
| **L6** | `Channel.poll()` unsorted retransmits | `a2ae708` (#94) | **FIXED** | Calls `txq.sort()` when `retransmitted` is True (`libflagship/ppppapi.py:265-267`). |
| **L7** | `_init_db()` uncaught second DB error | *(none)* | **STILL OPEN** | Neither `PrintHistory._init_db()` (`history.py:125-129`) nor `FilamentStore._init_db()` (`filament.py:371-379`) catches a second failure after recreation (`BUG-21`). |

---

## 3. Pytest 5-Run Flakiness Assessment & Skipped Tests

Command executed 5 consecutive times in `$WT` with `PYTHONDONTWRITEBYTECODE=1` and cache redirected to `$SCRATCH/vp2/pytest_cache`:
```bash
PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest -rs -o cache_dir="$SCRATCH/vp2/pytest_cache"
```

### 5-Run Results Table

| Run | Exit Code | Passed | Failed | Skipped | Warnings | Wall Time (s) | Pytest Reported (s) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0 | 525 | 0 | 15 | 9 | 22.42 | 21.91 |
| 2 | 0 | 525 | 0 | 15 | 9 | 23.08 | 22.57 |
| 3 | 0 | 525 | 0 | 15 | 9 | 21.48 | 21.17 |
| 4 | 0 | 525 | 0 | 15 | 9 | 22.09 | 21.83 |
| 5 | 0 | 525 | 0 | 15 | 9 | 21.08 | 20.82 |

- **Flakiness:** 0/5 failures (0% flake rate). The former `tests/test_print_history.py` flake fixed in `1856632` did not recur.
- **Warnings (9 per run, identical):** All 9 come from `web/service/homeassistant.py:183` passing `paho_mqtt.CallbackAPIVersion.VERSION1` under `paho-mqtt==2.1.0` (`DeprecationWarning: Callback API version 1 is deprecated, update to latest version`). `libflagship/mqttapi.py:76` emits the exact same deprecation warning when instantiated unmocked (`BUG-24`).

### Complete List of Skipped Tests (15 / 15)

All 15 skips are intentional placeholder stubs calling `_pending_security_coverage(...)` in `tests/test_security_validation.py:22-23`:

| # | Test Method (`tests/test_security_validation.py`) | Line | Skip Reason |
|---:|---|---:|---|
| 1 | `test_timelapse_filename_path_traversal` | 199 | Pending security coverage: timelapse download path traversal |
| 2 | `test_gcode_filename_xss_escaped_in_response` | 219 | Pending security coverage: G-code filename escaping in rendered UI |
| 3 | `test_printer_name_xss_escaped` | 223 | Pending security coverage: printer name escaping in rendered UI |
| 4 | `test_oversized_file_upload_rejected` | 231 | Pending security coverage: oversized G-code upload request |
| 5 | `test_invalid_upload_rate_rejected` | 246 | Pending security coverage: upload rate validation in settings/update routes |
| 6 | `test_excessively_long_filament_name` | 296 | Pending security coverage: maximum filament profile name length |
| 7 | `test_invalid_temperature_values` | 300 | Pending security coverage: filament temperature bounds validation |
| 8 | `test_gcode_command_newline_injection` | 308 | Pending security coverage: multi-command raw G-code policy |
| 9 | `test_printer_name_mqtt_injection` | 312 | Pending security coverage: printer name control-character sanitization |
| 10 | `test_post_without_csrf_token` | 424 | Pending security coverage: CSRF enforcement when that feature exists |
| 11 | `test_excessive_api_requests_rate_limited` | 432 | Pending security coverage: rate limiting when that feature exists |
| 12 | `test_env_var_with_shell_metacharacters` | 440 | Pending security coverage: environment value shell-metacharacter handling |
| 13 | `test_log_directory_creation_safe_permissions` | 448 | Pending security coverage: log directory permissions across platforms |
| 14 | `test_config_file_permissions` | 452 | Pending security coverage: config file permissions across platforms |
| 15 | `test_timelapse_temp_files_cleaned_up` | 456 | Pending security coverage: timelapse temp-file cleanup on failure *(note: we confirmed a real temp-file leak in `_capture_selected_camera_snapshot_temp`, `BUG-13`)* |

---

## 4. Detailed Findings

### BUG-01: Fixed UDP Port 32108 (`SO_REUSEADDR`) Silently Steals 100% of PPPP Traffic Across Printers, Probes, Uploads, and LAN Search

- **Severity:** Critical
- **Status:** `CONFIRMED`
- **Locations:**
  - `libflagship/ppppapi.py:28-60` (`_configure_udp_socket`), `362-367` (`open_lan`), `374-381` (`open_broadcast`), `489` (`recv`)
  - `web/service/pppp.py:61-96` (`reserve_session`), `99-120` (`probe_pppp`)
  - `web/__init__.py:2486-2551` (`_maybe_start_pppp_probe`), `2978-2988` (`POST /api/printers/lan-search`)
  - `cli/pppp.py:45` (`pppp_open`), `108` (`probe_printer_ip`), `138` (`lan_search`)

**Description & Evidence:**  
Commit `52ca7f0` (issue `#77`) changed `open_lan()` and `open_broadcast()` to bind every LAN PPPP UDP socket to `('', 32108)` with `SO_REUSEADDR=1` (for UFW compatibility) and included an `EADDRINUSE` error handler assuming Linux would reject duplicate binds. On Linux, however, **`SO_REUSEADDR=1` allows multiple same-UID UDP sockets to bind `('0.0.0.0', 32108)` simultaneously without error — and the kernel delivers 100% of incoming unicast UDP packets for port 32108 exclusively to the most recently bound socket**, completely starving earlier sockets.

Worse, `AnkerPPPPBaseApi.recv()` (`libflagship/ppppapi.py:489`) executes:
```python
data, self.addr = self.sock.recvfrom(65535)
```
unconditionally overwriting `self.addr` with whatever peer sent the datagram. Thus socket 2 steals Printer 0's packets, overwrites its own `self.addr` to Printer 0's IP, and sends Printer 1's ACKs/commands/`PktClose` back to Printer 0.

Local reproduction (`$SCRATCH/vp2/repro_extra.py`):
```text
[UDP_STEAL] Both bound local_port=35504 with SO_REUSEADDR=1 -> s1 (first/Printer0) received 0/10 pkts, s2 (second/Printer1) stole 10/10 pkts!
```

**Impact:**
- **Multi-printer:** Completely breaks simultaneous PPPP usage across 2+ printers. If Printer 0 is streaming video/timelapse (`PPPPService[0]`), opening Printer 1's `/ws/pppp-state` (which calls `_maybe_start_pppp_probe` -> `probe_printer_ip` -> `open_lan` because it only checks Printer 1's `PPPPService`, not Printer 0's!), starting `PPPPService[1]`, or uploading to Printer 1 (`reserve_session(1)` only stops `PPPPService[1]`, not `PPPPService[0]`) immediately steals 100% of Printer 0's UDP packets and stalls its video/timelapse while cross-talking with Printer 0's IP.
- **Single-printer:** Clicking **LAN Search** (`POST /api/printers/lan-search`) or triggering `/api/debug/services/pppp:0/test` while video or timelapse is running binds a second socket on `:32108` and breaks the active stream.

**Recommendation:**
1. Either **multiplex a single shared UDP socket** on port 32108 (demuxing by remote `(ip, port)` / DUID to each active `AnkerPPPPBaseApi` session), **or** make fixed-port binding opt-in / per-printer (`PPPP_LOCAL_PORT_BASE` e.g. `32108 + printer_index`, or ephemeral port for `probe_printer_ip`/additional printers) and **drop `SO_REUSEADDR`** on exclusive-port sockets (so collisions fail fast instead of silently stealing packets).
2. In `AnkerPPPPBaseApi.recv()`, **filter by expected peer IP** once `self.addr` is known for unicast `open_lan()` sessions instead of overwriting `self.addr` from arbitrary senders:
```python
data, sender = self.sock.recvfrom(65535)
if self._expected_host and sender[0] != self._expected_host:
    continue  # ignore packets from another printer / host
self.addr = sender
```
3. In `reserve_session()` and `_maybe_start_pppp_probe()`, coordinate across all printers if a single fixed local port is shared.

---

### BUG-02: $O(N^2)$ Quadratic `split_chunks()` + 6.5× RAM Amplification on GCode Upload Causes Multi-Minute Stalls & Pi 3B OOM (*M4 Still Open*)

- **Severity:** Critical
- **Status:** `CONFIRMED`
- **Locations:**
  - `cli/util.py:120-126` (`split_chunks`), `217-255` (`patch_gcode_time`), `265-309` (`extract_gcode_thumbnail`), `318-344` (`extract_layer_count`), `353-371` (`extract_filament_info`)
  - `web/service/filetransfer.py:47-105, 140` (`send_file`, `send_bytes`)
  - `web/__init__.py:4967-4987` (`app_api_history_reprint`)
  - `cli/pppp.py:340` (`pppp_send_file`)

**Description & Evidence:**  
Commit `c197b8d` fixed `O(N^2)` slicing in `Channel.write()` (`libflagship/ppppapi.py:286`), but completely missed `cli/util.py:120-126` called by `cli/pppp.py:340`:
```python
def split_chunks(data, chunksize):
    data = data[:]
    res = []
    while data:
        res.append(data[:chunksize])
        data = data[chunksize:]   # O(N) full-tail copy on every 32 KiB chunk -> O(N^2)!
    return res
```
For a 100 MiB file (`3,200` chunks of 32 KiB), `split_chunks()` copies **`160 GiB`** of RAM. At the `UPLOAD_MAX_MB=512` default (`16,384` chunks), it copies **`4.1 TiB`**.

Furthermore, on every upload (`web/service/filetransfer.py:48-105`), the full file is duplicated and fully decoded/line-split **four separate times**:
1. `raw = fd.read()` (Copy #1, kept alive in both `send_file` and `send_bytes`)
2. `extract_layer_count(raw)` decodes the entire file to `str` + `text.splitlines()` (millions of `str` objects)
3. `extract_filament_info(raw)` decodes the entire file to `str` + `text.splitlines()` again
4. `patch_gcode_time(raw)` decodes the entire file to `str` + `text.splitlines(keepends=True)` + `"".join(lines).encode("utf-8")` (Copy #2)
5. `history.archive_upload()` calls `extract_gcode_thumbnail(payload)` -> full decode + `splitlines()` a 4th time
6. `split_chunks(data, 32768)` allocates a full list of slices (Copy #3) while copying $O(N^2)$ tails.

Local benchmark (`$SCRATCH/vp2/repro_all.py` on i9-10850K):
```text
split_chunks timings: {'5MB': '0.030s (160 chunks)', '10MB': '0.680s (320 chunks)', '20MB': '2.442s (640 chunks)'};
15MB GCode (15.0 MiB) -> tracemalloc peak=97.6 MiB (6.5x amplification)
```
Doubling 10 MB -> 20 MB increased runtime **3.59×** (pure quadratic growth).

**Impact:**
- **Raspberry Pi 3B (1 GB RAM):** Even a 120–150 MiB GCode file (common for detailed models) spikes Python heap to ~800–975 MiB (before Flask/Werkzeug overhead), triggering the Linux **OOM killer**. Meanwhile `split_chunks()` stalls at 100% CPU for **minutes** before the first byte is transmitted, causing slicer upload timeouts.

**Recommendation:**
1. Replace `split_chunks()` with an $O(N)$ generator using `memoryview` / index slicing:
```python
def split_chunks(data, chunksize):
    view = memoryview(data)
    return [bytes(view[i:i + chunksize]) for i in range(0, len(view), chunksize)]
```
   (Even better: yield chunks lazily in `pppp_send_file` instead of materializing a list.)
2. Scan only the header/footer windows (or iterate `bytes` line-by-line via `io.BytesIO(raw)`) in `extract_layer_count`, `extract_filament_info`, `extract_gcode_thumbnail`, and `patch_gcode_time` — never call `data.decode(...).splitlines()` on a 100+ MB file. In `patch_gcode_time`, splice the `;TIME:<sec>\n` bytes directly at the byte offset of `G28` without re-encoding the entire file.

---

### BUG-03: Residual H1 Deadlock in `TimelapseService` — `_stop_capture_thread()` Still Joins Under `self._lock` While `_capture_loop` Acquires `self._lock`

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/timelapse.py:247` (`_set_recovery_state`), `277` (`is_capture_paused`), `549-584` (`start_capture`), `678-679` (`finish_capture`), `731-732` (`fail_capture`), `778-803` (`_stop_capture_thread`, `_capture_loop`), `842-880` (`_take_snapshot`)
  - `web/service/mqtt.py:945` (`with self._state_lock: self._handle_notification(obj)`)

**Description & Evidence:**  
Commit `3fc61d3` attempted to fix `CODE_REVIEW_REPORT.md` H1 by removing `with self._lock:` only from `_capture_loop`'s `finally` block (`timelapse.py:798-803`), keeping `_stop_capture_thread()` (which calls `self._capture_thread.join(timeout=_SNAPSHOT_TIMEOUT + 2)` = 12s) **inside `with self._lock:`** in `start_capture()`, `finish_capture()`, and `fail_capture()`.

However, `_capture_loop()` still acquires `self._lock` at **four active points**:
- `is_capture_paused()` (`timelapse.py:788` -> `277`)
- `_await_video_frame()` -> `_set_recovery_state()` (`timelapse.py:380, 384, 389, 400, 438` -> `247`)
- `_take_snapshot()` -> `_set_recovery_state(False)` after ffmpeg returns (`timelapse.py:859` -> `247`)
- `_take_snapshot()` -> `_request_video_recovery()` on error/timeout (`timelapse.py:869, 877` -> `438` -> `247`)

Whenever `finish_capture()` / `fail_capture()` / `start_capture()` fires while `_take_snapshot()` is executing, `_stop_capture_thread()` holds `self._lock` waiting for the thread to exit, while the thread blocks on `self._lock` inside `_set_recovery_state()` -> **guaranteed AB/BA deadlock for the full 12-second join timeout**. Additionally, if `_take_snapshot()` takes >12s (`time.sleep(1.5)` light wait + 10s ffmpeg + `time.sleep(1.0)` restore = 12.5s > 12s!), `finish_capture()` clears `self._current_dir = None` while `_take_snapshot()` is still running, causing `self._write_meta(None, ...)` (`TypeError`) and incrementing `self._frame_count` into the next session.

Local reproduction (`$SCRATCH/vp2/repro_all.py`, `_SNAPSHOT_TIMEOUT=0.5` -> join timeout 2.5s):
```text
RESULT [1_timelapse_h1_deadlock]: CONFIRMED -> finish_capture stalled for 2.50s (full _SNAPSHOT_TIMEOUT+2=2.5s deadlock; 12.0s in production)
```

**Impact:**
- Because `finish_capture(final=True)` and `fail_capture()` are invoked from `MqttQueue._handle_notification()` while holding `MqttQueue._state_lock`, any print completion/cancellation during a snapshot stalls the MQTT worker and every Flask route reading `mqtt.is_printing` / `mqtt.get_state()` for **12 seconds**.

**Recommendation:**  
Detach the thread handle and set `_stop_event` under `self._lock`, then **join outside `self._lock`** (and snapshot `current_dir`/`current_filename` into locals at the start of `_take_snapshot()`):
```python
def _detach_capture_thread_locked(self):
    thread = self._capture_thread
    self._capture_thread = None
    self._stop_event.set()
    return thread

# In finish_capture / fail_capture / start_capture:
with self._lock:
    thread = self._detach_capture_thread_locked()
if thread and thread.is_alive():
    thread.join(timeout=_SNAPSHOT_TIMEOUT + 2)
with self._lock:
    ...  # finalize/move _current_dir only after capture thread has exited
```

---

### BUG-04: Synchronous Up-to-120s `ffmpeg` Assembly in `TimelapseService.fail_capture()` and `start_capture()` Runs Under `MqttQueue._state_lock`

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/timelapse.py:656-661` (`start_capture` stale recovery), `720-722` (`_finalize_now`), `755-761` (`fail_capture`), `1300` (`timeout=120`)
  - `web/service/mqtt.py:290` (`_record_failure`), `396` (`_transition_to_active`), `424` (`_complete_deferred_print_start`), `945` (`with self._state_lock:`)

**Description & Evidence:**  
While `finish_capture(final=True)` (`timelapse.py:709`) and `_scan_in_progress_captures()` (`timelapse.py:1230, 1256`) spawn a background `timelapse-assemble` thread for `_finalize_now`, two sibling paths still execute `ffmpeg` **synchronously on the caller's thread**:
1. `fail_capture()` (`timelapse.py:755-761`): directly calls `self._finalize_capture_dir(..., suffix="_partial")`.
2. `start_capture()` stale-capture recovery (`timelapse.py:656-661`): directly calls `self._finalize_now(...)` — despite `_finalize_now`'s docstring claiming `(runs in dedicated background thread)`!

Both methods are invoked from `MqttQueue._handle_notification()` **while `MqttQueue._state_lock` is held** (`mqtt.py:945`).

Local reproduction (`$SCRATCH/vp2/repro_all.py`):
```text
RESULT [2_timelapse_sync_finalize]: CONFIRMED -> fail_capture ran _finalize_capture_dir synchronously on caller thread (0.30s); start_capture(stale_dir) ran _finalize_now synchronously on caller thread (0.30s)
```

**Impact:**
- On a **Raspberry Pi 3B** (software `libx264` encoding on ARM Cortex-A53), assembling a partial or recovered timelapse routinely takes **30–120 seconds**. Every cancelled/aborted/failed print freezes MQTT message processing (risking the 90s MQTT silence timeout and reconnect storm!) and hangs all web API routes taking `_state_lock`.

**Recommendation:**  
Extract a helper `_spawn_finalize_thread(dir_path, filename, frame_count, suffix="")` and call it from `finish_capture()`, `fail_capture()`, `start_capture()` stale recovery, and `_scan_in_progress_captures()`:
```python
def _spawn_finalize_thread(self, dir_path, filename, frame_count, *, suffix=""):
    threading.Thread(
        target=self._finalize_now,
        args=(dir_path, filename, frame_count),
        kwargs={"suffix": suffix},
        daemon=True,
        name="timelapse-assemble",
    ).start()
```

---

### BUG-05: 11 Unguarded `self._ha.*` Calls in `MqttQueue` (Infinite Stop Loop) and 7 Unguarded `mqtt.timelapse.*` Web Routes

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/mqtt.py:159-161` (`self._ha = None` fallback), `240-241` (`worker_start`), `291` (`_record_failure`), `348` (`_transition_from_paused_to_printing`), `405` (`_transition_to_active`), `952-953` (`worker_stop`), `1347` (`_forward_to_ha`), `1441`, `1460`, `1605`, `1620`
  - `web/lib/service.py:238-243` (`_attempt_stop` infinite retry on exception)
  - `web/__init__.py:5465-5466`, `5477-5478`, `5559-5560`, `5577-5581`, `5602-5603`, `5630`, `5653`

**Description & Evidence:**  
1. `MqttQueue.worker_init()` (`mqtt.py:152-161`) explicitly catches `HomeAssistantService` init failures and sets `self._ha = None` ("HA integration disabled"). Yet **none of the 11 call sites in `MqttQueue`** check `if self._ha:`. Worst of all, `worker_stop()` (`mqtt.py:952-953`) crashes on `self._ha.update_state(...)`, and `Service._attempt_stop()` (`web/lib/service.py:238-243`) catches exceptions and retries forever every 1 second — making `MqttQueue` **impossible to stop or shut down**!
2. Similarly, `MqttQueue.worker_init()` (`mqtt.py:133-137`) sets `self._timelapse = None` when `TimelapseService` init fails, yet all 7 timelapse HTTP routes in `web/__init__.py:5458-5659` call `mqtt.timelapse.*` with no None-check, returning HTTP 500 `AttributeError`.

Local reproduction (`$SCRATCH/vp2/repro_all.py` & `repro_extra`):
```text
RESULT [5_ha_and_timelapse_none]: CONFIRMED -> All 3 crashed with AttributeError when self._ha=None: {'_forward_to_ha': "'NoneType' object has no attribute 'enabled'", '_record_failure': "'NoneType' object has no attribute 'update_state'", 'worker_stop': "'NoneType' object has no attribute 'update_state'"}
[TIMELAPSE_NONE_ROUTE] GET /api/timelapses status: 500 (AttributeError: 'NoneType' object has no attribute 'list_videos')
```

**Impact:**  
If `HomeAssistantService` init raises (e.g. broken config / bad `paho` init), the entire `MqttQueue` enters a permanent start/stop crash loop, taking down all printer telemetry and controls. If `TimelapseService` init fails (e.g. read-only captures mount), the entire Timelapse and Snapshots UI tabs return 500 errors.

**Recommendation:**  
Guard every `self._ha` access in `web/service/mqtt.py` (or provide a small `_ha_update(**kwargs)` helper checking `if self._ha:`), and in `web/__init__.py` check `if not mqtt or not getattr(mqtt, "timelapse", None): return {"error": "Timelapse service unavailable"}, 503` (or empty lists on `GET /api/timelapses` and `/api/timelapse-snapshots`).

---

### BUG-06: `FilamentStore._connect()` Does Not Acquire `self._lock` — Shared-SQLite Transaction Corruption & `close()` Race (Same Bug Class as `1856632`)

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/filament.py:305-339` (`_open_connection`, `_connect`, `close`), `529-539` (`duplicate` non-atomic get+create)
  - `web/service/history.py:232-248, 526` (`_prune` background thread unhandled `RuntimeError` after `close()`; `_init_db` missing `self._lock`)

**Description & Evidence:**  
Commit `1856632` fixed `PrintHistory._connect()` to acquire `self._lock` (`RLock`) around the entire context manager because SQLite is opened with `check_same_thread=False`. **`FilamentStore` (`web/service/filament.py:305-328`) uses the identical `check_same_thread=False` persistent-connection design, but `_connect()` still does NOT acquire `self._lock`:**
```python
@contextlib.contextmanager
def _connect(self):
    conn = self._conn
    if conn is None:
        raise RuntimeError("Filament store: database connection is closed")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
```
Any caller (or future background task/test) calling `_connect()` without externally holding `self._lock` races directly on the shared connection:
- Concurrent `store.close()` closes `self._conn` while another thread is mid-query -> `sqlite3.ProgrammingError: Cannot operate on a closed database`.
- Concurrent `store.create()` calls `conn.commit()`, **permanently committing another thread's uncommitted/failing transaction** even though that thread subsequently calls `conn.rollback()`.
- Also, in `PrintHistory` (`web/service/history.py:232-248, 526`), `record_start()` spawns an untracked daemon thread `history-prune` calling `self._prune()`. `_prune()` has no `try/except RuntimeError` around `with self._connect():`, so calling `history.close()` during shutdown/reload raises an unhandled exception in the background thread. Also `PrintHistory.init_schema()` -> `_init_db()` (`history.py:120-129`) does not acquire `self._lock`.

Local reproduction (`$SCRATCH/vp2/repro_all.py` & `repro_extra.py`):
```text
RESULT [4_filament_store_lock_race]: CONFIRMED -> Case B (_connect vs close)=[('ProgrammingError', 'Cannot operate on a closed database.')]
[FILAMENT_TX_CORRUPT] Aborted thread's row permanently committed by concurrent create(): True (names=['Generic PLA', 'Generic PETG', 'Generic ABS', 'Generic TPU', 'SHOULD_HAVE_ROLLED_BACK', 'Legit PLA'])
C:history_prune_after_close=History: database connection is closed
```

**Impact:**  
Silent database transaction corruption or `ProgrammingError` crashes under concurrent access/teardown; noisy uncaught thread tracebacks from `history-prune` on shutdown.

**Recommendation:**  
Mirror commit `1856632` in `FilamentStore._connect()`:
```python
@contextlib.contextmanager
def _connect(self):
    with self._lock:
        conn = self._conn
        if conn is None:
            raise RuntimeError("Filament store: database connection is closed")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
```
Also wrap `FilamentStore.duplicate()` in a single `with self._lock:`, wrap `PrintHistory._init_db()` in `with self._lock:`, and catch `RuntimeError` cleanly in `PrintHistory._prune()` when closed.

---

### BUG-07: `AnkerPPPPBaseApi.run()` Lacks `try/finally: self.stopped.set()` -> Permanent `api.stop()` & `reserve_session()` Deadlock; `FileTransferService` Leaks `api.sock`

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `libflagship/ppppapi.py:390-412` (`stop`, `run`), `457-462` (`process` unchecked `self.chans[msg.chan]`), `496` (`Message.parse(data)`)
  - `web/service/filetransfer.py:128-188` (`send_bytes` `finally: api.stop()` without `api.sock.close()`)

**Description & Evidence:**  
1. In `AnkerPPPPBaseApi.run()` (`libflagship/ppppapi.py:394-411`):
```python
while self.running:
    try:
        msg = self.recv(timeout=0.05)
        self.process(msg)
    except TimeoutError:
        pass
    except ConnectionResetError:
        break
    ...
self.send(PktClose())   # <-- raises if state==Disconnected or socket error!
self.stopped.set()      # <-- NEVER REACHED on any uncaught exception!
```
If **any** exception other than `TimeoutError`/`ConnectionResetError` occurs — e.g. a single malformed UDP datagram hitting `assert magic == 0xF1` in `Message.parse()` (`pppp.py:316`), a packet with `msg.chan >= 8` hitting `IndexError` (`ppppapi.py:459, 462`), or an `OSError` in `send(PktClose())` — the thread dies **without setting `self.stopped`**.
Then `FileTransferService.send_bytes()` executes `finally: api.stop()` (`filetransfer.py:187`), which calls `self.stopped.wait()` **with no timeout**, hanging **forever** while STILL inside `with reserve_session(effective_printer_index):` (`filetransfer.py:128`). That permanently locks `_session_locks[service_name]` and leaves the Flask upload worker thread deadlocked until the entire `ankerctl` process is killed!
2. Even on clean exit, `FileTransferService.send_bytes()` (`filetransfer.py:186-187`) calls `api.stop()` without closing `api.sock` (unlike `cli/pppp.py:81`). Because `FileTransferService` keeps `api` in traceback frames on upload errors (`filetransfer.py:161-172`), `api.sock` remains bound to UDP port `32108` after `reserve_session()` exits and restarts `PPPPService`.

Local reproduction (`$SCRATCH/vp2/repro_all.py`):
```text
AssertionError (in libflagship/pppp.py:316)
RESULT [8_pppp_api_stop_hang]: CONFIRMED -> Malformed UDP packet killed AnkerPPPPApi thread (alive=False, stopped.is_set()=False) -> api.stop() hung indefinitely!
```

**Impact:**  
A single stray/corrupt LAN UDP packet during a GCode upload permanently deadlocks all future uploads, video, and timelapse for that printer until container/service restart.

**Recommendation:**  
Wrap `AnkerPPPPBaseApi.run()` in `try ... finally: self.stopped.set()`, guard `self.send(PktClose())`, validate `0 <= msg.chan < len(self.chans)` in `process()`, catch `(ValueError, AssertionError, struct.error)` per packet in `run()`, add a timeout to `stop()` + close `self.sock` in `FileTransferService`'s `finally:` block:
```python
def run(self):
    try:
        while self.running:
            try:
                msg = self.recv(timeout=0.05)
                self.process(msg)
            except TimeoutError:
                pass
            except (ValueError, AssertionError, struct.error) as exc:
                log.warning("PPPP: ignoring malformed packet: %s", exc)
            except (ConnectionResetError, OSError):
                break
            for ch in self.chans:
                for pkt in ch.poll():
                    self.send(pkt)
    finally:
        try:
            self.send(PktClose())
        except Exception:
            pass
        self.stopped.set()
```

---

### BUG-08: `HomeAssistantService.stop()` Permanent AB/BA Deadlock with `_handle_light_command()`, 30s Blocking I/O in `_on_connect()`, and Dropped Pre-Connect State

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/homeassistant.py:216-237` (`stop`), `242-278` (`_on_connect`), `296-310` (`_handle_light_command`), `316-336` (`update_state`), `553-559` (`_publish_discovery` camera URL), `603` (`_ha_web_urls` unescaped apikey)

**Description & Evidence:**  
1. **Permanent AB/BA Deadlock:** `stop()` (`homeassistant.py:218-236`) holds `self._lock` while calling `self._client.loop_stop()` (which joins paho's network thread **with no timeout**). Simultaneously, paho's network thread invokes `_on_message()` -> `_handle_light_command()` (`homeassistant.py:303`), which acquires `self._lock`! Additionally, `stop()` calls `_unregister_ha_mjpeg_camera()` (a 10-second blocking HTTP DELETE) while holding `self._lock`.
2. **Pre-connect state silently dropped:** `start()` uses `connect_async()`, so `self._connected` is initially `False`. `MqttQueue.worker_start()` immediately calls `self._ha.update_state(mqtt_connected=True)` (`mqtt.py:241`). `update_state()` (`homeassistant.py:325-326`) returns immediately `if not self._enabled or not self._connected: return` **without updating `self._state`**, and `_on_connect()` never publishes `self._state`. Home Assistant stays stuck showing `mqtt_connected: OFF` and `print_status: idle` until values change again.
3. **30s blocking HTTP inside paho network thread + unlocked shared state:** `_on_connect()` runs on paho's network thread, mutates `self._connected`, `self._availability_thread`, `self._availability_generation`, and `self._stop_event` **without `self._lock`**, and calls `_register_ha_mjpeg_camera()` (up to 3 sequential `urlopen(..., timeout=10)` calls = 30s blocking paho's keepalive loop!).
4. **Multi-printer / auth broken in MQTT Discovery camera:** `_publish_discovery()` (`homeassistant.py:557-564`) hardcodes `http://{flask_host}:{flask_port}/api/snapshot` with **neither `?printer_index=` nor `?apikey=`** (unlike `_ha_web_urls()` at line 581, which also omits `urllib.parse.quote` on `api_key`).

Local reproduction (`$SCRATCH/vp2/repro_all.py`):
```text
RESULT [7_ha_deadlock_and_state_drop]: CONFIRMED -> Pre-connect update_state silently dropped=True; stop() deadlocked with _handle_light_command for full 1.00s join timeout (infinite in real paho)
```

**Impact:**  
Reloading HA settings or shutting down `ankerctl` while a Home Assistant light toggle is in flight permanently deadlocks the process. Home Assistant sensors frequently initialize stale after startup/reconnect.

**Recommendation:**  
1. In `stop()`, swap `client = self._client; self._client = None` and set `_stop_event` under `self._lock`, then call `client.disconnect()`, `client.loop_stop()`, `avail_thread.join()`, and `_unregister_ha_mjpeg_camera()` **outside `self._lock`**.
2. In `update_state()`, always update `self._state` under `self._lock` even while disconnected, and publish `self._publish_state()` inside `_on_connect()`.
3. Offload `_register_ha_mjpeg_camera()` to a daemon thread, and reuse `_ha_web_urls()` (with `urllib.parse.quote(api_key, safe="")`) in `_publish_discovery()`.

---

### BUG-09: `ExitOnExceptionHandler` Aborts Corrupt Config Recovery Before `path.rename()` and Kills Web Requests on `log.critical()`

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `cli/logfmt.py:37-42` (`ExitOnExceptionHandler.emit`)
  - `cli/config.py:84-91` (`BaseConfigManager.load` corrupt-file recovery), `249-254` (`import_config_from_server`)
  - `web/__init__.py:5803` (`webserver` out-of-range `printer_index`)

**Description & Evidence:**  
`cli/logfmt.py:37-42` installs a root logging handler on every CLI invocation (including `ankerctl.py webserver run`):
```python
class ExitOnExceptionHandler(logging.StreamHandler):
    def emit(self, record):
        super().emit(record)
        if record.levelno == logging.CRITICAL:
            raise SystemExit(127)
```
`cli/config.py:84-91` implements corrupt-config auto-recovery by calling `log.critical(...)` **before** renaming the corrupt file:
```python
except (json.JSONDecodeError, UnicodeDecodeError) as err:
    corrupt_path = path.with_name(f"{path.name}.corrupt-{int(datetime.now().timestamp())}")
    log.critical(f"Config file {path} is corrupt ({err}); moving aside to {corrupt_path} and using defaults")
    try:
        path.rename(corrupt_path)   # NEVER REACHED!
```
Because `log.critical()` synchronously raises `SystemExit(127)`, `path.rename(corrupt_path)` **never executes**, and the webserver crashes in a permanent reboot loop instead of recovering. Likewise, uploading an expired `login.json` via the web UI (`POST /api/ankerctl/config/upload`) calls `import_config_from_server()` -> `log.critical(...)` (`cli/config.py:250`) -> raises `SystemExit(127)` inside the Flask request thread instead of returning the `ConfigImportError` flash message (`web/__init__.py:3133`).

Local reproduction (`$SCRATCH/vp2/repro_all.py`):
```text
RESULT [10_exit_on_critical_corrupt]: CONFIRMED -> load() raised SystemExit(127) BEFORE rename; corrupt file still exists=True, moved=0
```

**Impact:**  
Completely defeats the corrupt-config recovery mechanism in production (and can kill the webserver on an expired token upload or stale `PRINTER_INDEX`).

**Recommendation:**  
Do not install `ExitOnExceptionHandler` (or disable exit-on-critical) in `webserver run` mode, and change recoverable error logs in `cli/config.py:86, 250-253` and `web/__init__.py:5803` from `log.critical()` to `log.error()` (performing `path.rename(corrupt_path)` before logging).

---

### BUG-10: `BaseConfigManager.save()` Concurrent Write Race (`default.json.tmp-<pid>`) and `merge_config_preferences()` Wiping Settings on Re-Login

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `cli/config.py:43-49` (`_borrow`), `93-98` (`save`), `288-306` (`merge_config_preferences`)
  - `cli/model.py:226-235` (`Config` fields)

**Description & Evidence:**  
1. **Unlocked shared temp file across threads:** `BaseConfigManager.save()` (`cli/config.py:93-98`) has **no lock** and writes to `f"{path.name}.tmp-{os.getpid()}"`. All Flask request threads and background PPPP discovery threads (`persist_printer_ip`) share the same PID. Concurrent `save()` calls interleave writes into the exact same temp file or race on `os.replace(tmp_path, path)`, raising `FileNotFoundError` or writing truncated JSON into `default.json` (which then triggers `BUG-09`!). Moreover, `modify()` (`load -> yield -> save`) has no lock, causing lost updates.
2. **Data & safety-setting loss on re-login/re-import:** `merge_config_preferences()` (`cli/config.py:288-306`) only preserves `upload_rate_mbps` and `notifications`. Every time a user re-authenticates (`config login`, `config import`, or Web UI Setup login/import — required whenever Anker tokens expire), it **silently wipes**:
   - `timelapse` (including per-printer schedules & output directories)
   - `home_assistant` (broker host, credentials, HA token)
   - `camera` (external RTSP/snapshot URLs)
   - `filament_service` (including per-printer `all_metal_hotend` hotend ceiling & swap parameters!)
   - `active_printer_index`

Local reproduction (`$SCRATCH/vp2/repro_all.py`):
```text
RESULT [11_config_save_race_and_wipe]: CONFIRMED -> Concurrent save() errors (3): [('FileNotFoundError', "...default.json.tmp-3445944' -> '...default.json'"), ...]; merge_config_preferences wiped={'timelapse_enabled': False, 'ha_enabled': False, 'all_metal_hotend': {}, 'camera_per_printer': {}, 'active_printer_index': 0}
```

**Impact:**  
Multi-printer LAN discovery or concurrent settings updates can corrupt `default.json`. Re-importing credentials silently resets all user integrations and hardware hotend settings to defaults.

**Recommendation:**  
1. Add a `threading.RLock()` on `BaseConfigManager` guarding `_borrow()`/`save()`, and write via `tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False)` + `os.fsync()` + `os.chmod(0o600)` + `os.replace()`.
2. Update `merge_config_preferences()` to preserve `timelapse`, `home_assistant`, `filament_service`, `camera`, and clamped `active_printer_index`.

---

### BUG-11: `Service.start()`/`stop()` Lost-Wakeup State Races, `ServiceManager.get()` vs `replace_service()` `AssertionError`, Unlocked `tap()`, and Wall-Clock `Holdoff`

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/lib/service.py:20-32` (`Holdoff`), `96-109` (`start`, `stop`), `116` (`wake`), `291-296` (`run` shutdown), `325-337` (`tap`), `462-526` (`replace_service`), `553-609` (`get`, `put`)

**Description & Evidence:**  
1. **Lost `stop()` / lost `start()` races:**
   - `Service.stop()` (`service.py:103-108`) checks `if (not self.wanted) or self.state in (RunState.Stopping, RunState.Stopped): return`. If `start()` just set `self.wanted = True` while `self.state` is still `RunState.Stopped` (thread has not yet transitioned `Stopped -> Starting`), `stop()` returns early **without clearing `self.wanted = False`** -> the service starts anyway!
   - Symmetrically, `Service.start()` (`service.py:96-101`) checks `if self.wanted or self.state in (RunState.Starting, RunState.Running): return`. If `stop()` set `self.wanted = False` while `self.state` is still `RunState.Running` (or `Starting`), a subsequent `start()` returns early **without setting `self.wanted = True`** -> the service stops anyway and `await_ready()` raises `ServiceStoppedError`!
2. **`ServiceManager.get()` vs `replace_service()` `AssertionError`:** `replace_service()` (`service.py:523-525`) resets `self.refs[name] = 0` after stopping `old`. Meanwhile, another thread blocked in `old.await_ready()` inside `self._ready_event.wait(timeout=0.4)` (`service.py:346`) wakes up up to 400ms later, raises `ServiceStoppedError`, enters `except ServiceError: self.put(name)` (`service.py:590-591`), and hits **`assert self.refs[name]` -> `AssertionError`** (or decrements the *new* service's refcount, stopping it prematurely!).
3. **Unlocked `self.handlers` mutation in `tap()` (`service.py:326, 333`):** `self.handlers.append(handler)` and `self.handlers.remove(handler)` occur outside `self._handlers_lock`, racing with `tuple(self.handlers)` in `notify()` (`service.py:316`).
4. **Wall-clock `Holdoff` (`service.py:25-32, 116`):** Uses `datetime.now()` instead of `time.monotonic()`. On an RTC-less Pi 3B, a backward NTP/DST jump of 1 hour freezes any service in holdoff for 1 hour.
5. **Skipped `worker_stop()` on `Stopping` shutdown (`service.py:291`):** `if self.state == RunState.Running:` skips `worker_stop()` if `self.running` became `False` while `self.state == RunState.Stopping`.

Local reproduction (`$SCRATCH/vp2/repro_all.py` & `repro_extra.py`):
```text
Race A (stop while Stopped+wanted): wanted remained True=True
Race B (start while Running+!wanted): wanted remained False=True
[SVC_REPLACE_RACE] borrower got: [('AssertionError', '')], mgr.refs={'svc': 0}
```

**Impact:**  
Video/PPPP recovery (`VideoQueue._ensure_pppp_ready()` calls `replace_service("pppp:0", ...)` while other threads borrow PPPP) can trigger unhandled `AssertionError` crashes or leave services stuck stopped/running contrary to caller intent. Backward NTP jumps on Pi 3B stall reconnects.

**Recommendation:**  
- In `Service.start()`, only early-return `if self.wanted: return` (always set `self.wanted = True; self._event.set()`). In `Service.stop()`, only early-return `if not self.wanted: return` (always set `self.wanted = False; self._event.set()`), and wake `await_ready()` waiters immediately by using a `Condition` instead of polling `_ready_event.wait(0.4)`.
- In `ServiceManager.get()`, only call `put()` if `self.svcs.get(name) is svc` (identity-checked under `self._lock`).
- Move `self.handlers.append/remove` inside `with self._handlers_lock:`.
- Switch `Holdoff` to `time.monotonic()`.

---

### BUG-12: Filament Swap Wizard Thermal-Safety & Concurrency Bugs (No Cooldown on Failure + Double-Extrude TOCTOU)

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:2136-2159` (`_run_legacy_swap_unload`), `2242-2265` (`_run_legacy_swap_load`), `5343-5415` (`app_api_filament_service_swap_confirm`), `5418-5455` (`app_api_filament_service_swap_cancel`)

**Description & Evidence:**  
1. **Nozzle left heated indefinitely on failure:** In both `_run_legacy_swap_unload()` (`web/__init__.py:2136-2143`) and `_run_legacy_swap_load()` (`web/__init__.py:2242-2249`), the `except (RuntimeError, TimeoutError, ConnectionError)` handler sets `phase="error"` and **returns WITHOUT sending `M104 S0` (cooldown)** — only the fallback `except Exception` block sends cooldown! If heating times out after 4 minutes at 220–300°C (or fails during homing/motion), the hotend stays powered at extrusion temperature indefinitely.
2. **Double-spawn TOCTOU on `/api/filaments/service/swap/confirm`:** `app_api_filament_service_swap_confirm()` (`web/__init__.py:5347-5402`) reads `swap_state` via `_filament_swap_state_get()`, checks `phase in _FILAMENT_SWAP_RUNNING_PHASES` **outside `app.filament_swap_lock`**, then updates `phase="heating_load"` and spawns `_run_legacy_swap_load`. Two concurrent clicks/requests both pass the check and spawn **two simultaneous load/purge worker threads**, extruding double filament (e.g. 240 mm) into the nozzle and overwriting `app.filament_swap_threads[printer_index]` (making the first thread uncancellable).
3. **Cancel race re-heats nozzle:** In `app_api_filament_service_swap_cancel()` (`web/__init__.py:5435-5444`), if `swap_thread.join(timeout=2.0)` times out while the worker is inside `mqtt.send_gcode(...)`, `cancel` sends `M104 S0` and returns `200 OK`, after which the still-alive worker can emit its next `M104 S<temp>` command, re-heating the cancelled nozzle.

Local reproduction (`$SCRATCH/vp2/repro_extra.py`):
```text
[SWAP_NO_COOLDOWN] After TimeoutError during heating: phase=error, sent_gcodes=['M104 S180'], cooldown_M104_S0_sent=False
[SWAP_DOUBLE_CONFIRM] Concurrent confirm status codes=[200, 200], spawned_threads=2 ([('_run_legacy_swap_load', 'tok2', 0), ('_run_legacy_swap_load', 'tok2', 0)])
```

**Impact:**  
**Physical printer/thermal hazard:** An unattended nozzle left at 220–300°C causes heat-creep clogs or thermal degradation; concurrent double-confirm can grind/jam the extruder.

**Recommendation:**  
- Move cooldown (`M104 S0`) into a shared `except Exception:` (or error `finally:` whenever nozzle heating was sent) covering `TimeoutError`, `RuntimeError`, and `ConnectionError`.
- Perform the `phase == "await_manual_swap" -> "heating_load"` transition and thread-alive check **atomically inside `with app.filament_swap_lock:`** (compare-and-swap helper) before spawning `_run_legacy_swap_load`.

---

### BUG-13: `web/camera.py` & Snapshot Route Leaks — Unbounded MJPEG Buffer OOM, Zombie `ffmpeg`, and Orphaned Temp Files

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/camera.py:420-433` (`iter_mjpeg_frames`), `436-447` (`stop_external_mjpeg_stream`)
  - `web/__init__.py:4546-4562` (`_capture_selected_camera_snapshot_temp`), `4702-4721` (`app_api_camera_stream` external), `4748-4787` (`app_api_snapshot`), `3494-3501` (`app_api_notifications_test`)
  - `libflagship/notifications/apprise_client.py:265-275` (`_post_with_attachments`)

**Description & Evidence:**  
1. **Unbounded MJPEG buffer OOM:** In `iter_mjpeg_frames()` (`web/camera.py:421-430`), `if len(buffer) > max_buffer:` is ONLY checked when `start < 0` (no JPEG SOI `\xff\xd8` found). Once `\xff\xd8` appears at index 0, if EOI `\xff\xd9` is missing/corrupt, `end < 0` breaks out **without checking `max_buffer`**, growing `buffer` without bound until OOM.
2. **Zombie `ffmpeg` + open pipe FD leak:** `stop_external_mjpeg_stream()` (`web/camera.py:436-447`) calls `proc.kill()` after `terminate()` times out **without calling `proc.wait()`** (leaving a zombie `<defunct>` process) and **never closes `proc.stdout`** (leaving the pipe FD open and the `external-mjpeg-reader` thread hanging).
3. **Orphaned `ffmpeg` on aborted external stream:** `app_api_camera_stream()` (`web/__init__.py:4702-4721`) spawns `ffmpeg` *before* returning `Response(generate(), ...)`. If the client disconnects before iterating `generate()` (or sends a `HEAD` request), `generate()`'s `finally:` never runs and `ffmpeg` runs forever.
4. **Leaked temp files on error/timeout:**
   - `_capture_selected_camera_snapshot_temp()` (`web/__init__.py:4546-4562`) creates `temp_path` via `create_temp_snapshot_file()` and calls `capture_camera_snapshot_to_file()`. On `subprocess.TimeoutExpired` or `OSError`, neither `_run_ffmpeg_snapshot` nor `_capture_selected_camera_snapshot_temp` deletes `temp_path`, and the caller's `@after_this_request` cleanup is never registered!
   - `app_api_snapshot()` (`web/__init__.py:4748-4787`) also leaks `temp_path` if `borrow_mqtt()` raises before line 4779.
   - `AppriseClient._post_with_attachments()` (`apprise_client.py:266-275`) appends `temp_file.name` to `temp_paths` *after* the `iter_content` loop, leaking the temp file if download fails mid-stream.
   - `app_api_notifications_test()` (`web/__init__.py:3495-3501`) does not wrap `cleanup_attachments()` in `finally:`.

Local reproduction (`$SCRATCH/vp2/repro_all.py`):
```text
RESULT [12_camera_buffer_zombie_temp]: CONFIRMED -> MJPEG buffer bypassed 16KB max_buffer -> grew to 163842B; stop_external_mjpeg_stream left zombie=True, stdout_still_open=True; _capture_selected_camera_snapshot_temp leaked temp file on TimeoutExpired=True
```

**Impact:**  
On a Pi 3B (1 GB RAM, small `/tmp` tmpfs), a flaky external RTSP/MJPEG stream or repeated snapshot timeouts exhausts RAM, `/tmp`, PIDs, or file descriptors.

**Recommendation:**  
1. Enforce `max_buffer` in `iter_mjpeg_frames()` when `end < 0`: `if len(buffer) > max_buffer: buffer.clear(); break`.
2. In `stop_external_mjpeg_stream()`, always `proc.wait(timeout=2)` after `proc.kill()`, and close `proc.stdout` in a `finally:` block.
3. Move `open_external_mjpeg_stream()` inside `generate()` (matching the printer-camera branch).
4. Wrap `capture_camera_snapshot_to_file()` in `try ... except BaseException: os.remove(temp_path); raise`, and append `temp_file.name` to `temp_paths` immediately upon creation in `apprise_client.py`.

---

### BUG-14: `AnkerMQTTBaseClient.fetch()` Silent Disconnect Blindness (90s Busy-Spin), Uncaught `json.loads()`, and `MqttQueue.worker_stop()` Resource Leaks

- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `libflagship/mqttapi.py:51-68` (`_on_message`), `99-103` (`connect`), `159-161` (`fetch`), `173-223` (`await_response`, `await_responses`)
  - `web/service/mqtt.py:901-956` (`worker_run`, `worker_stop`), `1687-1703` (`_send_event`, `_notification_worker`)

**Description & Evidence:**  
1. **90-second disconnect blindness + 100 Hz busy-spin:** `AnkerMQTTBaseClient.fetch()` (`mqttapi.py:159-161`) executes `self._mqtt.loop(timeout=timeout)` and **discards its return code**. When the broker closes the TCP socket (FIN/RST), `paho`'s `loop()` calls `_on_disconnect` (`self._connected = False`) and returns `MQTT_ERR_CONN_LOST` (`7`) / `MQTT_ERR_NO_CONN` (`4`) in **0.000s without raising**. `MqttQueue.worker_run()` sees `[]`, loops at 100 Hz (`_SERVICE_MIN_ITERATION_SEC = 0.010`), silently fails `query()` publishes (paho `publish()` returns `MQTT_ERR_NO_CONN` rather than raising `OSError`), and waits a full **90 seconds** (`MQTT_NO_RESPONSE_TIMEOUT_SEC`) before restarting! Similarly, `connect()` (`mqttapi.py:99-103`) ignores `loop()` error codes and busy-spins for up to 60s.
2. **Uncaught `json.loads()` in `_on_message()` (`mqttapi.py:59`):** `MqttMsg.parse()` is wrapped in `try/except`, but `data = json.loads(pkt.data)` is outside it — a valid AES-encrypted non-JSON payload crashes the MQTT worker loop. Also `await_response()` (`mqttapi.py:183`) and `await_responses()` (`206, 220`) do unguarded `obj["commandType"]` (raises `KeyError`/`TypeError` on non-dict/schemaless JSON).
3. **Leaks in `MqttQueue.worker_stop()` (`web/service/mqtt.py:949-956`) & `_notification_worker()` (`1689-1703`):**
   - `del self.client` never calls `self.client._mqtt.disconnect()`, leaving the TLS socket open until GC.
   - `self._history.close()` is never called on shutdown/replacement, leaking the SQLite connection + WAL/SHM FDs.
   - `self._notification_thread` has no stop sentinel (`while True:`), leaking a daemon thread on every service replacement; `_notification_queue` is unbounded; `cleanup_attachments()` (`mqtt.py:1698-1699`) is not in a `finally:` block.
   - `self._timelapse`'s `_capture_thread` and `_finalize_timer` are not stopped/cancelled in `worker_stop()`.

Local reproduction (`$SCRATCH/vp2/repro_all.py`):
```text
RESULT [13_mqttapi_disconnect_and_json]: CONFIRMED -> After TCP drop: connected=False, fetch(timeout=1.0) returned [] in 0.000s without raising (paho loop() rc=7); _on_message raised uncaught JSONDecodeError: Expecting value: line 1 column 1 (char 0)
```

**Impact:**  
Every transient broker drop causes 90 seconds of stale UI + wasted CPU before recovery, and dropped user commands (GCode/Stop/Pause) silently vanish with HTTP 200 OK during that window.

**Recommendation:**  
- In `AnkerMQTTBaseClient.fetch()` and `connect()`, check `rc = self._mqtt.loop(timeout=timeout)`: if `rc != mqtt.MQTT_ERR_SUCCESS` (or `not self._connected` in `fetch`), raise `ConnectionResetError(f"MQTT loop error rc={rc}")` so `MqttQueue` immediately triggers reconnect backoff.
- Move `json.loads(pkt.data)` inside `_on_message()`'s `try/except`, and use `isinstance(obj, dict) and obj.get("commandType") == msgtype` in `await_response*`.
- In `MqttQueue.worker_stop()`, explicitly call `self.client._mqtt.disconnect()`, stop timelapse capture/timers, and put `cleanup_attachments()` in `finally:`. Close `self._history` and enqueue a shutdown sentinel to `_notification_queue` on `shutdown()` (or override `shutdown()`).

---

### BUG-15: `CyclicU16` Asymmetric Wraparound Window Causes Permanent Packet Drops + Unsynchronized `Channel.rx.buf` & `reset_tx()`

- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `libflagship/cyclic.py:36-40` (`__new__` vs `__init__`), `65-77` (`__lt__`, `__gt__`)
  - `libflagship/ppppapi.py:167-239` (`rx_ack`, `rx_drw`, `skip_rx_gap`), `322-329` (`reset_tx`)
  - `web/service/pppp.py:413-430` (`_resync_xzyh`)

**Description & Evidence:**  
1. **`CyclicU16` wraparound window is only `0x100` (256) instead of standard RFC 1982 half-space `0x8000` (32768):**  
   `CyclicU16(0xFFF0) > CyclicU16(0x0100)` evaluates to **`True`**! If a UDP burst loses >=256 packets (~256 KB, <0.2s of HD video) across a 16-bit sequence rollover (`0xFFFF -> 0x0000`), `Channel.rx_drw()` (`ppppapi.py:183`) treats every subsequent new packet (`0x0100..0x7FFF`) as an "old duplicate" and silently drops them until `0x8000` arrives ~32 MB later! Likewise, calling `Channel.write()` with >256 KB crossing `0xFFFF -> 0x0000` sees `self.tx_ack >= tx_ctr_done == True` immediately and returns before packets are ACKed.
   Also, `CyclicU16.__new__(cls, k)` only accepts 1 argument while `__init__(self, k, wrap=0x100)` takes `wrap=`, so passing `wrap=` raises `TypeError`.
2. **Unsynchronized `Channel` buffers (residual M5):**
   - `Channel.skip_rx_gap()` (`ppppapi.py:232`: `self.rx.buf.clear()`) and `PPPPService._resync_xzyh()` (`pppp.py:424, 428`: `del buf[:pos]`) mutate `Wire.buf` **without holding `Wire._cond`**.
   - `Channel.reset_tx()` (`ppppapi.py:322-329`) clears `txqueue`/`acks`/`tx_ack` under `self.lock`, whereas `poll()` (`245-267`) and `rx_ack()` (`167-180`) on `AnkerPPPPApi`'s background thread mutate `txqueue`/`acks`/`tx_ack` **without holding `self.lock` or `self._tx_lock`**.

Local reproduction (`$SCRATCH/vp2/repro_all.py`):
```text
CyclicU16(0xFFF0)>CyclicU16(0x0100)=True, rx_drw_dropped_new=True, wrap_kw=CyclicU16.__new__() got an unexpected keyword argument 'wrap'
```

**Impact:**  
Video streams stall across 16-bit counter wraparound (~64 MB of video, ~1 minute of HD streaming) whenever packet loss spans >=256 chunks; file-transfer DRW retry (`reset_chan_tx`) can race with `AnkerPPPPApi.run()`'s `poll()`/`rx_ack()`.

**Recommendation:**  
- Replace `CyclicU16.__lt__`/`__gt__` with standard RFC 1982 modular comparison:
```python
def __lt__(self, other):
    diff = (int(other) - int(self)) & 0xFFFF
    return 0 < diff < 0x8000
def __gt__(self, other):
    diff = (int(self) - int(other)) & 0xFFFF
    return 0 < diff < 0x8000
```
- Add locked `Wire.clear()` / `Wire.resync_magic(magic)` methods guarded by `self._cond`, and guard `txqueue`/`acks`/`tx_ack` with `self._tx_lock` consistently across `poll()`, `rx_ack()`, and `reset_tx()`.

---

### BUG-16: Binary Protocol Parsing Edge Cases (`libflagship`) and Blocking `socket.connect()` Without Timeout in `guess_region()`

- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `libflagship/pppp.py:314-322` (`Message.parse`), `439-452` (`Xzyh.parse`)
  - `libflagship/mqtt.py:72-77` (`MqttMsgType.parse`/`pack`), `161-177` (`MqttMsg.parse`)
  - `libflagship/amtypes.py:19-43` (`Zeroes.parse`, `Bytes.parse`, `String.parse`, `String.pack`)
  - `libflagship/megajank.py:35-38` (`mqtt_checksum_remove`), `262-281` (`simple_decrypt`/`simple_encrypt`)
  - `libflagship/httpapi.py:59-68` (`unwrap_api`), `238-248` (`_measure_host_connect_time`)

**Description & Evidence:**  
Local fuzzing/edge-case verification (`$SCRATCH/vp2/repro_all.py`) confirmed:
- `Xzyh.parse()` / `Bytes.parse()` silently accepts truncated payloads (`Xzyh.parse(len=1000, actual=5)` returns `xzyh.len=1000, len(data)=5` without raising).
- `Zeroes.parse(b"", 8)` silently returns `b""` because `set(b"") - {0} == set()` (no length check).
- `String.parse(b"", 4)` raises `IndexError` on `body[-1]`; `String.pack("ééééé", 6)` produces **11 bytes** instead of 6 (slices characters before UTF-8 encoding, corrupting wire framing).
- `Message.parse()` uses `assert magic == 0xF1` (disabled under `python -O`; raises `AssertionError` instead of `ValueError`) and does not check `len(m) >= 4 + size`.
- `MqttMsg.parse()` (`mqtt.py:172-177`) skips the `res[0].size != len(p) + 1` validation for M5C (`m5 == 1`) packets (accepted corrupted `size=65535` on a 41-byte packet).
- `MqttMsgType.pack()` (`mqtt.py:77`) uses `struct.pack("B", self)` despite all enum values being `>= 0x03e8` -> always raises `struct.error`.
- `mqtt_checksum_remove(b"")` returns `b""` instead of raising; `simple_decrypt(seed, b"")` raises `IndexError`.
- `AnkerHTTPApi._measure_host_connect_time()` (`httpapi.py:239-242`) creates a TCP socket **without `s.settimeout(...)`** — if either EU/US cloud host blackholes SYN packets, `guess_region()` hangs for the Linux TCP SYN timeout (~127s). Also `unwrap_api()` (`httpapi.py:60-63`) leaks `JSONDecodeError`/`KeyError` on non-JSON 200 responses.

**Impact:**  
Corrupt UDP/MQTT packets can cause silent data truncation or uncaught crashes (`AssertionError`/`IndexError`) in protocol workers; region auto-detection can stall CLI/web login for >2 minutes on unreachable endpoints.

**Recommendation:**  
Edit `specification/*.stf` / `templates/` (per `AGENTS.md` codegen rules) and `make update` to add length checks in `Bytes.parse`/`Zeroes.parse`/`String.parse`/`Message.parse`, encode-then-truncate in `String.pack`, validate `size` for M5C in `MqttMsg.parse`, and fix `MqttMsgType` width to `u16le`. Add `s.settimeout(5.0)` in `_measure_host_connect_time()`, guard empty inputs in `megajank.py`, and wrap `data.json()` / `jsn.get("code")` in `unwrap_api()`.

---

### BUG-17: Resource Leaks — PPPP Connect Socket Leak, Bed-Leveling MQTT Client Leak, `PacketWriter` FD Leak, Unbounded Log Files

- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/pppp.py:309-367` (`worker_start`)
  - `web/__init__.py:4013-4024` (`_read_bed_leveling_grid`)
  - `libflagship/pktdump.py:15-18` (`PacketWriter`)
  - `cli/logfmt.py:53-70` (`setup_logging`)

**Description & Evidence:**  
1. **`PPPPService.worker_start()` leaks `api.sock` (and `pktwr`) on every failed connect:** `api = AnkerPPPPAsyncApi.open_lan(...)` (`pppp.py:309`) is not assigned to `self._api` until line 375. On timeout (`346`) or `ConnectionResetError` (`364`), `worker_start()` raises `ServiceRestartSignal` **without closing `api.sock`**. Confirmed locally: `[PPPP_SOCK_LEAK] sock.fileno() != -1: True`.
2. **`_read_bed_leveling_grid()` leaks an MQTT TCP/TLS connection on every call:** Opens `client = cli_mqtt.mqtt_open(...)` (`web/__init__.py:4014`) and **never calls `_disconnect_mqtt_client(client)`** (unlike `_probe_printer_storage_files` at line 4161 and `_read_printer_report` at line 4294).
3. **`PacketWriter` has no `close()` method** (`libflagship/pktdump.py:15-18`), leaking file descriptors whenever `--pppp-dump` is used across reconnects.
4. **Unbounded log files on Pi SD card:** `cli/logfmt.py:53-70` uses plain `logging.FileHandler` (no rotation, no maxBytes) for 6 log files (and omits a `"pppp": "pppp.log"` entry despite L5 naming the PPPP logger `"pppp"`).

**Impact:**  
Sustained printer-offline retry loops or repeated bed-leveling checks accumulate open sockets/FDs; long-running Pi 3B deployments with `ANKERCTL_LOG_DIR` set can fill the SD card.

**Recommendation:**  
Wrap `PPPPService.worker_start()` after `open_lan()` in `try ... except BaseException: api.sock.close(); raise`; add `finally: _disconnect_mqtt_client(client)` to `_read_bed_leveling_grid()`; add `close()` to `PacketWriter` and call it in `_force_close_api()`/`api.stop()`; replace `logging.FileHandler` with `logging.handlers.RotatingFileHandler(..., maxBytes=10*1024*1024, backupCount=3)` and add `"pppp": "pppp.log"`.

---

### BUG-18: `/api/ankerctl/server/reload` Skips `register_services(app)` When Services Already Exist

- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:** `web/__init__.py:3231-3246` (`app_api_ankerctl_server_reload`)

**Description & Evidence:**  
```python
printer_index = app.config.get("printer_index", 0)
active_model = cfg.printers[printer_index].model if printer_index < len(cfg.printers) else None
...
if not app.svc.svcs:
    register_services(app)
app.svc.restart_all(await_ready=False)
```
When a user already has services registered and imports/logs into an account with a different set of printers (e.g., adding a 2nd printer or removing a printer), `app.svc.svcs` is non-empty, so `register_services(app)` is **skipped**:
- Newly added printers never get `MqttQueue`, `VideoQueue`, or `PPPPService` registered until process restart.
- Removed printers keep their old services registered and crash-loop with `ValueError: Printer number N out of range`.
- If `printer_index >= len(cfg.printers)`, `app.config["printer_index"]` is never clamped back to `0`.

**Impact:**  
Adding or removing a printer via Setup -> Login/Import requires manually restarting the server/container and can trigger error loops in the meantime.

**Recommendation:**  
Always clamp `printer_index` when out of range and always call `register_services(app)` (which is already idempotent and handles adding/removing printer services) before `app.svc.restart_all(await_ready=False)`.

---

### BUG-19: Filename & Path-Handling Bugs — `..` Makes Timelapses Un-Deletable, Long/UTF-8 Names Crash (`ENAMETOOLONG`), Windows Paths Leak, `list_videos()` Sorts Wrong

- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/timelapse.py:632-637` (`start_capture`), `1083-1086` (`_archive_snapshot_frames`), `1275-1277` (`_assemble_video_from`), `1364-1382` (`list_videos`)
  - `web/service/history.py:257-274` (`_sanitize_archive_filename`, `archive_upload`)
  - `web/__init__.py:5553, 5571, 5593, 5622, 5643` (timelapse download/delete routes)

**Description & Evidence:**  
1. **`..` in GCode filenames creates un-downloadable / un-deletable timelapses:** `timelapse.py:632, 1083, 1275` sanitizes with `c if c.isalnum() or c in "-_." else "_"`, which preserves `".."` (e.g. `part..v2.gcode`). However, every timelapse download/delete route (`web/__init__.py:5553-5643`) rejects `".." in filename` with HTTP 400! Once created, that video or snapshot collection can never be viewed, downloaded, or deleted via the UI/API.
2. **`ENAMETOOLONG` (errno 36) crash on long or non-ASCII filenames:** Neither `timelapse.py` nor `history.py` caps the UTF-8 byte length of the sanitized filename. Because `str.isalnum()` is `True` for CJK/Cyrillic/accented characters (3–4 UTF-8 bytes each), a ~75-character CJK filename exceeds Linux's 255-byte `NAME_MAX` and raises `OSError(36)` inside `os.makedirs(self._current_dir)` — crashing `MqttQueue.worker_run()` on print start!
3. **Windows backslashes on Linux:** `os.path.basename(r"C:\Users\alice\benchy.gcode")` returns the entire Windows path on Linux, leaking host paths into history/timelapse/printer filenames.
4. **Wrong sort order in `TimelapseService.list_videos()` (`timelapse.py:1368`):** Sorts `os.listdir()` lexicographically (`reverse=True`) instead of by `st_mtime`. Because filenames are `printer_<sn>_<modelname>_<ts>.mp4`, `zebra...20260101.mp4` sorts ahead of `apple...20261128.mp4`.

Local reproduction (`$SCRATCH/vp2/repro_all.py` & `repro_extra`):
```text
B:dotdot_in_dir=True,utf8_long_filename=OSError(errno=36)
[TIMELAPSE_SORT] Expected newest first (apple), got: ['printer_index_0_zebra.gcode_20260101_000000.mp4', 'printer_index_0_apple.gcode_20261128_120000.mp4']
```

**Recommendation:**  
Create a shared filename sanitizer that: (a) extracts the basename across both `/` and `\`, (b) collapses repeated dots (`re.sub(r"\.{2,}", ".", ...)`), and (c) truncates the UTF-8 encoded stem to `<= 120` bytes so prefixes + timestamps + suffixes always stay safely under 255 bytes. Sort `list_videos()` by `stat.st_mtime` descending (matching `list_snapshots()`).

---

### BUG-20: Timezone, DST, and Wall-Clock Correctness Bugs Across History, Timelapse, PPPP, and MQTT

- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/history.py:237, 494-565` (naive UTC ISO strings + `fromisoformat` subtraction)
  - `web/service/timelapse.py:631, 1059, 1069, 1084, 1096, 1139, 1274, 1378` (naive local time)
  - `web/service/pppp.py:151, 281, 316, 332, 334, 353, 368, 377` (`datetime.now()` for timeouts/stability)
  - `libflagship/ppppapi.py:256, 291, 303, 309`, `libflagship/mqttapi.py:96-100, 175-217`, `cli/pppp.py:32, 63, 67, 85`, `web/__init__.py:2618, 2636, 2661, 2674` (`time.time()`/`datetime.now()` for elapsed intervals)
  - `static/ankersrv.js:4455, 4801`

**Description & Evidence:**  
1. **Inconsistent naive UTC vs naive local timestamps:**
   - `history.py` stores **naive UTC** strings without `Z`/`+00:00`, relying on `static/ankersrv.js:4455` manually appending `+ "Z"`. Any row containing an explicit offset (e.g. from external tooling or migration) crashes both `history.py:501` (`TypeError: can't subtract offset-naive and offset-aware datetimes`) and the browser (`Invalid Date`).
   - `timelapse.py` uses **naive local** `datetime.now()` and `datetime.fromtimestamp(mtime).isoformat()` with no timezone offset, while `ankersrv.js:4801` parses `new Date(frame.created_at)`. When `ankerctl` runs in Docker (UTC container) and the browser is in a non-UTC timezone, all timelapse/snapshot timestamps display off by the user's UTC offset. During DST fall-back, `timelapse.py`'s local `%Y%m%d_%H%M%S` timestamps repeat and can collide/overwrite an earlier snapshot archive (`shutil.rmtree(archive_dir)` at `timelapse.py:1089`).
2. **Negative `duration_sec` on NTP step:** `history.py:501, 540, 564` computes `int((now - started).total_seconds())` from wall-clock UTC without `max(0, ...)`. On an RTC-less Pi 3B, a backward NTP adjustment yields negative print durations.
3. **Wall-clock deadlines across PPPP/MQTT/probe loops:** `pppp.py`, `ppppapi.py`, `mqttapi.py`, `cli/pppp.py`, and `/ws/pppp-state` compute timeout deadlines and retry intervals using `datetime.now()` / `time.time()` instead of `time.monotonic()`. On Pi 3B boot (where `systemd-timesyncd` routinely steps the clock forward by hours/days or backward by minutes), connect deadlines prematurely abort or hang for hours, and `/ws/pppp-state` probe suppression (`now - last_probe_time`) breaks.

**Impact:**  
Wrong timestamps in Docker/cross-timezone setups, potential timelapse overwrite during DST fall-back, negative print durations, and stalled/broken timeouts after NTP jumps on Pi 3B.

**Recommendation:**  
- Use `time.monotonic()` for **all** deadlines, timeouts, stability windows, and probe/keepalive intervals across `pppp.py`, `ppppapi.py`, `mqttapi.py`, `cli/pppp.py`, `web/lib/service.py`, and `/ws/pppp-state`.
- Standardize stored timestamps on timezone-aware UTC (`datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")`), normalize on parse in `history.py` (`max(0, ...)` for duration), and remove the fragile `+ "Z"` hack in `ankersrv.js:4455` (guarding with `/(Z|[+-]\d\d:\d\d)$/`).

---

### BUG-21: Uncaught Second DB Error in `_init_db()` (*L7 Still Open*), Missing `if not mqtt:` Guards, Dead Camera Integration URLs, and `/ws/ctrl` Crash on Non-Dict JSON

- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/history.py:120-129`, `web/service/filament.py:361-379` (L7)
  - `web/__init__.py:2775-2803` (`/ws/ctrl`), `3283`, `3387`, `3520` (`_enrich_camera_integration`), `3839`, `3857`, `3879`, `3894`, `3917`, `3933`, `3954`, `3972`, `4873`

**Description & Evidence:**  
1. **L7 still open:** If `_open_connection()` fails a second time after `_recreate_db_after_corruption()` (e.g. read-only filesystem or full disk), both `PrintHistory._init_db()` and `FilamentStore._init_db()` raise uncaught `sqlite3.DatabaseError` / `OSError`, crashing `MqttQueue.worker_init()` or `webserver()`. Confirmed locally: `E:L7_second_init_db_uncaught=disk malformed`.
2. **Dead feature in `_enrich_camera_integration()` (`web/__init__.py:3520`):** Checks `camera_config.get("external_configured")`, but `resolve_camera_settings()` (`web/camera.py:155-158`) stores that boolean under `camera_config["external"]["configured"]`, NOT top-level! As a result, `printer_stream_url` and `external_stream_url` are **always `None`**. Confirmed locally: `A:_enrich_camera_integration_dead_urls=True`.
3. **`/ws/ctrl` crashes on JSON primitives (`web/__init__.py:2775-2785`):** `msg = json.loads(data)` does not verify `isinstance(msg, dict)`. Sending JSON `123`, `null`, or `true` executes `if "light" in msg:` outside the `try/except`, raising `TypeError: argument of type 'int' is not iterable` and terminating the WebSocket. Also `isinstance(msg["quality"], int)` (`2798`) accepts `bool` (`True`/`False`).
4. **11 routes omit `if not mqtt:` after `with borrow_mqtt(printer_index) as mqtt:`** (`web/__init__.py:3283, 3387, 3839, 3857, 3879, 3894, 3917, 3933, 3954, 3972, 4873`), risking HTTP 500 `AttributeError` when `borrow_mqtt()` yields `None` (`797`). Also `/api/files/local` (`3275`) accesses `request.files["file"]` without key check, and `_fetch_remote_image()` (`4195`) calls unbounded `remote.read()`.

**Recommendation:**  
- In `history.py`/`filament.py` `_init_db()`, catch a second `sqlite3.DatabaseError`/`OSError` and fall back to `:memory:` (logging an error) so `MqttQueue`/webserver stays degraded-but-alive rather than crash-looping.
- Fix `web/__init__.py:3520` to `(camera_config.get("external") or {}).get("configured")`.
- Validate `if not isinstance(msg, dict): continue` in `/ws/ctrl` and `isinstance(v, int) and not isinstance(v, bool)`.
- Add `if not mqtt: return {"error": "Service unavailable"}, 503` consistently (or have `borrow_mqtt()` raise `ServiceStoppedError` instead of yielding `None`), and cap `_fetch_remote_image()` reads (e.g. `MAX_PREVIEW_BYTES = 10 * 1024 * 1024`).

---

### BUG-22: `MqttQueue._forward_to_ha()` Logic Bugs (Unreachable `complete`, Ignored `total_layer`, Dropped Layer `0`) & Unsynchronized `self.client` Access

- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:** `web/service/mqtt.py:942`, `1310-1345` (`_forward_to_ha`), `1947-2111` (`send_gcode`, `send_home`, `send_print_control`, `start_stored_file`, `get_stored_file_preview_url`)

**Description & Evidence:**  
1. **Unreachable `complete` branch (`mqtt.py:1340-1345`):**
```python
if self._state == PrintState.PAUSED:
    ha_updates["print_status"] = "paused"
elif self._state in (PrintState.PRE_PRINT, PrintState.PRINTING):
    ha_updates["print_status"] = "printing"
elif progress is not None and progress >= 100 and self._state == PrintState.PRINTING:
    ha_updates["print_status"] = "complete"   # DEAD CODE: Printing already matched above!
```
2. **GCode header `total_layer` override ignored by HA (`mqtt.py:942` vs `1312`):** `worker_run()` injects snake_case `total_layer=self._gcode_layer_count` into `obj`, while `_forward_to_ha()` only reads `payload.get("totalLayer") or payload.get("total")` — never `total_layer`.
3. **Layer `0` dropped as falsy (`mqtt.py:1311`):** `layer = payload.get("value") or payload.get("layer") or payload.get("currentLayer")` evaluates `0 or None -> None`.
4. **Unsynchronized `self.client` access:** Flask request threads call `self.client.command(...)` directly while `worker_stop()` executes `del self.client` (`mqtt.py:955`), risking `AttributeError` during reconnects.

Local reproduction (`$SCRATCH/vp2/repro_all.py`):
```text
D:layer0_dropped=True,total_layer_ignored(got='5'),status_at_100='printing'
```

**Recommendation:**  
Check `progress >= 100` *before* the generic `PRINTING` branch; check `key in payload and payload[key] is not None` for `layer` and include `"total_layer"` in `total_layers`; read `client = getattr(self, "client", None)` under a client guard and raise `ConnectionError("MQTT client not connected")` when absent.

---

### BUG-23: `VideoQueue`, `AppriseNotifier`, and `FileTransferService` Cross-Thread State & Timing Bugs

- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/video.py:85-88` (`await_recent_frame`), `113-120` (`set_light_control_enabled`), `632` (`id(pppp._api)`), `792-809` (`set_timelapse_enabled`)
  - `web/notifications.py:352-384` (`_capture_live_snapshot`)
  - `web/service/filetransfer.py:36` (`worker_init`), `128-196` (`send_bytes`, `_notify_apprise_upload`)

**Description & Evidence:**  
1. **`VideoQueue` unlocked mutators & `id()` reuse:** `set_timelapse_enabled()` (`video.py:792-809`) and `set_light_control_enabled()` (`113-120`) mutate flags and call `start()`/`_stop_if_unrequested()` without `self._lock`, racing with `set_video_enabled()` and `viewer_connected/disconnected()` which hold `self._lock`. Also, `id(pppp._api) != self.api_id` (`video.py:632`) is vulnerable to Python object-address reuse after `del self._api`, which can prevent `VideoQueue` from re-registering `_handler` after a PPPP reconnect. Also `await_recent_frame()` (`video.py:85-88`) clears a shared `Event`, allowing concurrent callers to lose wakeups.
2. **`AppriseNotifier._capture_live_snapshot()` turns light on before `VideoQueue` starts & leaks API key in `ffmpeg` argv:** At `notifications.py:352-357`, `vq.api_light_state(True)` + `time.sleep(1.5)` runs **before** `vq.set_video_enabled(True)` (`362`) starts PPPP! When video was off, `vq.pppp` is `None`, so the light command is not actually sent until after the 1.5s sleep (defeating the exposure-settling wait). Additionally, line 381 passes `api_key=...` without `extra_headers`, exposing the API key in `ffmpeg`'s URL/argv (`/proc/<pid>/cmdline`).
3. **`FileTransferService` holds `reserve_session()` during synchronous Apprise HTTP POST & hardcodes printer 0:** `self._notify_apprise_upload()` (`filetransfer.py:185`) runs inside `with reserve_session(effective_printer_index):` (blocking video/timelapse restart for up to `DEFAULT_TIMEOUT=10s` per Apprise call), and `worker_init()` (`36`) creates `AppriseNotifier(app.config["config"])` without `printer_index` (always using printer 0).

**Recommendation:**  
- Protect `set_timelapse_enabled`/`set_light_control_enabled` with `self._lock`, track a monotonic connection counter on `PPPPService` instead of `id(pppp._api)`, and use a monotonic frame counter + `Condition` in `await_recent_frame()`.
- In `AppriseNotifier._capture_live_snapshot()`, start `VideoQueue` and wait for PPPP ready *before* toggling light + sleeping 1.5s, and pass `extra_headers=f"X-Api-Key: {api_key}\r\n"` instead of `?apikey=`.
- Call `self._notify_apprise_upload(...)` *after* exiting `with reserve_session(...):`.

---

### BUG-24: CLI Bugs in `ankerctl.py` (`UnboundLocalError`, `NoneType` Read) and `paho-mqtt` Callback API v1 Deprecation

- **Severity:** Low
- **Status:** `CONFIRMED`
- **Locations:**
  - `ankerctl.py:594-599` (`config_decode`), `620-626` (`config_import`), `688-706` (`config_login`)
  - `libflagship/mqttapi.py:76`, `web/service/homeassistant.py:183`

**Description & Evidence:**  
1. **`ankerctl.py:705` (`config login`) `UnboundLocalError`:** `except libflagship.httpapi.APIError as E:` binds `E` only inside the `except` block; Python 3 deletes `E` when leaving the block, so `log.critical(f"Unknown login error: {E}")` at line 705 crashes with `UnboundLocalError` on any non-captcha login failure!
2. **`ankerctl.py:594-599, 620-626` (`config decode`/`import`) `AttributeError`:** On Linux (or when auto-detection fails on Windows/macOS), `_find_login_file()` returns `None`, and both commands immediately call `fd.read()` -> `AttributeError: 'NoneType' object has no attribute 'read'`.
3. **`paho-mqtt` 2.x deprecation:** `homeassistant.py:183` explicitly requests deprecated `CallbackAPIVersion.VERSION1` (producing all 9 warnings in pytest), and `libflagship/mqttapi.py:76` calls bare `mqtt.Client()` (which emits the same `DeprecationWarning` and will break in `paho-mqtt 3.0`).

Local reproduction (`$SCRATCH/vp2/repro_extra.py`):
```text
[CLI_LOGIN_UNBOUND] exit_code=1, exc=UnboundLocalError: cannot access local variable 'E' where it is not associated with a value
[CLI_DECODE_NONE] exit_code=1, exc=AttributeError: 'NoneType' object has no attribute 'read'
```

**Recommendation:**  
Store `last_err = str(E)` inside the `except` block before line 697; check `if fd is None: raise SystemExit(1)` in `config_decode` and `config_import`; migrate both `mqttapi.py` and `homeassistant.py` callbacks to `paho_mqtt.CallbackAPIVersion.VERSION2`.

---

## 5. Limitations

- **No live hardware or network calls:** Per audit constraints, no real AnkerMake M5/M5C printer, cloud API, MQTT broker, or LAN/Tailscale host was contacted. Every reproduction ran purely locally using mocks, loopback sockets (`127.0.0.1`), and temporary files/databases under `$SCRATCH/vp2/`.
- **Firmware protocol timing:** Edge cases that depend exclusively on proprietary printer firmware state transitions (e.g., exact ordering of `ct=1000`, `ct=1001`, `ct=1044`, and `ct=1057` messages under specific firmware versions) were verified against the state machine code and unit tests rather than live captures.
- **OS scope:** UDP `SO_REUSEADDR` packet-stealing behavior (`BUG-01`) and `/proc/<pid>/stat` zombie verification (`BUG-13`) were reproduced on Linux (the primary Docker/Raspberry Pi target); Windows/macOS kernel UDP socket semantics differ slightly (on macOS/Windows without `SO_REUSEPORT`, duplicate binds may raise `EADDRINUSE` instead, which still breaks multi-printer PPPP).
