# Viewpoint 4 — Performance and Profiling Audit (`ankerctl` / `doublegate/ankermake-m5-protocol`)

- **Target commit:** `2d176d6` (read-only audit worktree; zero modifications made)
- **Audit scope:** Python import & startup latency, process memory footprint & large-upload peak RSS, Flask endpoint latency & CPU hotspots (`pyinstrument`), `libflagship` protocol & transfer hot paths, SQLite `PrintHistory`/`FilamentStore` latency & query plans, background service loops / WebSocket pumps, and frontend (`static/ankersrv.js`) runtime efficiency.
- **Target deployment hardware:** Raspberry Pi 3B (Broadcom BCM2837, quad-core ARM Cortex-A53 @ 1.2 GHz, `armv7l` 32-bit, **1 GB RAM total**, microSD storage, Raspbian 12 Bookworm, Python 3.11.2, behind Caddy + Tailscale).

---

## 1. Executive Summary

While steady-state idle HTTP endpoints (`GET /api/health`, `/api/version`, `/api/filaments`) are fast on desktop x86_64 (<1.3 ms), live profiling and micro-benchmarking uncovered **two critical Raspberry Pi 3B failure modes** on the GCode upload path and **five high-impact CPU/I/O/memory bottlenecks** affecting live video streaming, startup, history pagination, and idle polling:

| Severity | Count | Finding IDs |
|---|---:|---|
| **CRITICAL** | 2 | `PERF-01`, `PERF-02` |
| **HIGH** | 5 | `PERF-03`, `PERF-04`, `PERF-05`, `PERF-06`, `PERF-07` |
| **MEDIUM** | 5 | `PERF-08`, `PERF-09`, `PERF-10`, `PERF-11`, `PERF-12` |
| **LOW** | 2 | `PERF-13`, `PERF-14` |

### Top 5 Performance Risks for Raspberry Pi 3B

1. **`PERF-01` (CRITICAL) — Quadratic `O(N²)` `cli.util.split_chunks()` copies ~40 GB of RAM for a 50 MB GCode upload:** `data = data[chunksize:]` in `cli/util.py:120-126` (invoked on every upload at `cli/pppp.py:340`) takes **14.33 seconds** on an Intel Core i9-10850K for a 50 MB payload (**514× slower** than an `O(N)` slice comprehension at `27.86 ms`, and **84,310× slower** than `memoryview` at `0.17 ms`). On a Pi 3B (~0.5–1.0 GB/s single-core DRAM copy bandwidth), a 50 MB upload stalls for **~40–80+ seconds** before transmitting a single UDP packet, tripping slicer and Caddy reverse-proxy timeouts.
2. **`PERF-02` (CRITICAL) — `6.89×` peak RAM amplification on GCode uploads causes OOM-kill risk on 1 GB Pi 3B:** A clean (no-`tracemalloc`) 20 MB upload spikes RSS from `56.20 MiB` to **`194.07 MiB`** (`+137.87 MiB`), and a 50 MB upload spikes RSS from `56.27 MiB` to **`400.80 MiB`** (`+344.52 MiB`), because the file is held in RAM while four helpers (`extract_layer_count`, `extract_filament_info`, `patch_gcode_time`, `extract_gcode_thumbnail`) each decode the entire file to UTF-8 and call `.splitlines()` (materializing ~1.5M Python `str` objects for 50 MB). A 100 MB GCode file (well below the default `UPLOAD_MAX_MB=512`) will OOM-kill or swap-thrash a 1 GB Pi 3B running OS + Caddy + Tailscale.
3. **`PERF-03` (HIGH) — Unconditional packet re-parsing & debug f-strings make PPPP `send()` 10.3× slower and `recv()` 2.6× slower:** `AnkerPPPPBaseApi.send()` (`libflagship/ppppapi.py:507-508`) calls `Message.parse(resp)[0]` and formats `f"TX  --> {str(msg)[:128]}"` on **every single outgoing UDP packet even when `DEBUG` logging is disabled**. Combined with per-packet `gettimeout`/`settimeout` + eager `str(msg)` in `recv()` and polling all 8 channels on every `api.poll()`, a simulated 1,500 pkt/s 720p H.264 stream burns **10.56% of an i9-10850K core** (`73.27 µs`/pkt) — projecting to **~85–100%+ of one full Cortex-A53 core** on a Pi 3B just for UDP DRW+ACK handling.
4. **`PERF-04` (HIGH) — Uncached `BaseConfigManager.load()` + eager throwaway `Config()` defaults trigger 1–4 full disk reads & JSON parses per HTTP request:** Polled every 5 s by every open browser tab, `GET /api/printer/runtime-state` reads and deserializes `default.json` **3 times** and constructs **6 `Config` objects** (3 throwaway defaults via `AnkerConfigManager.open()` invoking `PlatformDirs` + ~25 `os.getenv` calls), consuming **66.3%** of total endpoint CPU. Even unauthenticated `401` rejections on `POST /api/files/local` read `default.json` from disk first.
5. **`PERF-05` / `PERF-06` / `PERF-07` (HIGH) — Dead `user_agents` import (`112.91 ms` / 30% of `import web`), `os.path.realpath()` syscall storm in `/api/history` (55–89% of endpoint time), and SQLite temp B-tree sorts + >100× WAL write amplification:** `web/__init__.py:259` imports `user_agents` (`ua_parser_builtins.regexes`, 97–118 ms self-time, +3.2 MiB RSS) with **zero callers** in the repository; `PrintHistory._decorate_entry()` runs 4× `os.path.realpath()` + 2× `os.path.exists()` per history row (300 syscalls per 50-row page); and default `get_history(printer_index=0)` performs a `TEMP B-TREE` sort while `record_start()` spawns a background prune thread on every print start, producing **1.6–2.1 MiB** of WAL growth for 50 start/finish pairs (~15 KiB logical data).

---

## 2. Measurement Environment & Raspberry Pi 3B Scaling Model

### Benchmark Host Environment

| Component | Measured Value |
|---|---|
| Host OS / Kernel | Linux `7.3.6-3-cachyos` `x86_64` |
| Host CPU | Intel Core i9-10850K @ 3.60 GHz (10 cores / 20 threads, max turbo 5.20 GHz, 20 MiB L3) |
| Host RAM | 62 GiB DDR4 (`39 GiB` available during runs) |
| Python Interpreter | CPython `3.11.15` (isolated venv at `$SCRATCH/venv/bin/python`) |
| Profilers / Bench Tools | `pyinstrument 5.1.4`, `hyperfine 2.0.0`, `tracemalloc`, `/proc/self/status` (`VmRSS`/`VmHWM`) |
| Execution Isolation | `PYTHONDONTWRITEBYTECODE=1`, synthetic configs/DBs under `$SCRATCH/vp4/`, zero network I/O, sequential runs (no concurrent CPU contention) |

### Raspberry Pi 3B Scaling Model

All raw numbers below are measured on the x86_64 i9-10850K host. Projections to the deployment target (Raspberry Pi 3B: quad-core in-order ARM Cortex-A53 @ 1.2 GHz, 32-bit `armv7l`, 512 KiB L2, 1 GB LPDDR2 @ 900 MHz, UHS-I microSD) use the following empirically calibrated factors:

- **Single-core Python CPU latency (`8×–15×` slower, midpoint `~10×`):** Cortex-A53 @ 1.2 GHz is an in-order 2-wide core vs. Skylake-derivative 4-wide out-of-order @ 4.8–5.2 GHz (~4× clock ratio × ~2.5–3.5× IPC ratio on branch-heavy CPython bytecode evaluation and regexes).
- **Large memory-copy bandwidth (`~25×–50×` slower beyond L2):** i9-10850K sustains ~25–35 GB/s single-core memcpy (and >60 GB/s inside 20 MiB L3); Pi 3B LPDDR2 sustains ~0.5–1.0 GB/s single-core memcpy beyond its 512 KiB L2 cache.
- **RAM ceiling (`1,024 MiB` total):** After GPU firmware split (~64–128 MiB), Raspbian kernel + systemd (~120 MiB), Tailscale (~40–60 MiB), and Caddy (~30–50 MiB), `ankerctl` plus any spawned `ffmpeg` processes share roughly **~600–700 MiB** of safe RAM before swapping to microSD or triggering the Linux OOM killer. On 32-bit `armv7l`, Python `list`/`str`/object pointer overhead is ~30–40% smaller than on 64-bit `x86_64`, which partially reduces (but does not eliminate) `splitlines()` RAM amplification.
- **microSD random write / metadata I/O (`5×–20×` higher latency + finite flash endurance):** Uncached `stat`/`realpath` bursts and unbatched SQLite WAL writes/checkpoints hurt both tail latency and SD card lifespan.

---

## 3. Raw Benchmark Tables

All benchmark scripts and raw JSON/text artifacts are stored in:
`$SCRATCH/vp4/` (`../evidence/performance/`).

### 3.1 Python Import Time Profiling & Cold CLI Startup

**Reproducible commands:**
```bash
cd "$WT"
PYTHONDONTWRITEBYTECODE=1 "$PY" -X importtime -c "import ankerctl" 2> "$SCRATCH/vp4/importtime_ankerctl.log"
PYTHONDONTWRITEBYTECODE=1 "$PY" -X importtime -c "import web" 2> "$SCRATCH/vp4/importtime_web.log"
PYTHONDONTWRITEBYTECODE=1 "$PY" -X importtime -c "import ankerctl; import web" 2> "$SCRATCH/vp4/importtime_both.log"

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$WT" /usr/bin/hyperfine --warmup 2 --runs 15 \
  --export-json "$SCRATCH/vp4/hyperfine_startup.json" \
  "$PY $WT/ankerctl.py --help" \
  "$PY -c 'import web'" \
  "$PY -c 'import ankerctl; import web'" \
  "$PY -c pass"
```

#### Cold Startup (`hyperfine`, 15 runs, 2 warmup, `PYTHONDONTWRITEBYTECODE=1`)

| Command | Mean (ms) | Median (ms) | Min (ms) | Max (ms) | Stddev (ms) | Peak RSS Mean (MiB) | Est. Pi 3B Cold Wall |
|---|---:|---:|---:|---:|---:|---:|---:|
| `python -c pass` (baseline) | 10.81 | 10.71 | 8.33 | 13.54 | 1.90 | 12.92 | ~0.10 s |
| `python ankerctl.py --help` | 393.72 | 397.01 | 268.65 | 547.49 | 73.92 | 43.73 | ~3.5–5.0 s |
| `python -c 'import web'` | 670.40 | 639.78 | 490.99 | 904.30 | 122.52 | 51.27 | ~5.5–8.0 s |
| `python -c 'import ankerctl; import web'` | 509.86 | 499.76 | 438.10 | 594.83 | 51.17 | 56.79 | ~4.5–6.5 s |

*(Note: `PYTHONDONTWRITEBYTECODE=1` forces source compilation of `$WT/*.py` on every run while venv site-packages retain precompiled `.pyc` files; on a Pi 3B with `.pyc` enabled, steady restarts save the `.py` parse overhead but STILL pay the full runtime execution cost of `ua_parser_builtins.regexes`, `Cryptodome`, `flask`, etc.)*

#### `-X importtime` Totals & Top 15 Heaviest Imports

- `import ankerctl`: **474** modules, sum(self) = **`200.77 ms`** (`ankerctl` cumulative = `196.95 ms`)
- `import web`: **560** modules, sum(self) = **`421.06 ms`** (`web` cumulative = `417.17 ms`)
- `import ankerctl; import web`: **570** modules, sum(self) = **`437.39 ms`**

| Rank | `import web` Top 15 Cumulative (ms) | `import web` Top 15 Self (ms) | `import ankerctl` Top 15 Cumulative (ms) |
|---:|---|---|---|
| 1 | `web` — **417.17** (self 49.24) | `ua_parser_builtins.regexes` — **97.32** | `ankerctl` — **196.95** (self 5.06) |
| 2 | `user_agents` — **103.82** *(DEAD)* | `web` — **49.24** (6,182 LOC) | `cli.config` — **64.66** (self 1.80) |
| 3 | `user_agents.parsers` — **103.70** | `web.service.timelapse` — **25.56** | `cli.mqtt` — **52.62** (self 0.69) |
| 4 | `ua_parser.user_agent_parser` — **97.67** | `libflagship.pppp` — **13.99** | `cli.util` — **43.26** (imports `flask`!) |
| 5 | `ua_parser_builtins.regexes` — **97.41** | `Cryptodome.Util._cpu_features` — **12.86** | `flask` — **40.93** (via `cli/util.py:9`) |
| 6 | `flask` — **63.40** | `web.service.mqtt` — **11.56** | `libflagship.httpapi` — **34.29** |
| 7 | `libflagship.httpapi` — **51.41** | `urllib3.util.url` — **4.76** | `requests` — **32.92** |
| 8 | `web.service.mqtt` — **45.49** | `wsproto.events` — **4.24** | `cli.pppp` — **26.97** |
| 9 | `flask.json` — **32.35** | `urllib.request` — **4.22** | `flask.app` — **23.25** |
| 10 | `requests` — **32.30** | `libflagship.ppppapi` — **3.57** | `libflagship.megajank` — **22.02** |
| 11 | `flask.globals` — **29.95** | `web.service.video` — **3.24** | `urllib3` — **17.83** |
| 12 | `werkzeug.local` — **29.75** | `web.service.history` — **3.21** | `Cryptodome.Cipher.AES` — **17.23** |
| 13 | `werkzeug` — **29.36** | `ua_parser.core` — **3.14** | `flask.json` — **17.04** |
| 14 | `flask.app` — **28.80** | `wsproto.frame_protocol` — **2.79** | `tqdm` — **16.33** |
| 15 | `web.service.timelapse` — **25.56** | `web.service.homeassistant` — **2.78** | `flask.globals` — **16.32** |

*(In `importtime_both.log`, `ua_parser_builtins.regexes` measured `117.92 ms` self / `118.01 ms` cum.)*

---

### 3.2 Application Startup, Memory Footprint & Large GCode Upload Peak RSS

**Reproducible commands:**
```bash
# Clean zero-tracemalloc production RSS & pure CPU/disk timing (isolated subprocess per stage)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$WT:$SCRATCH/pytools:$SCRATCH/vp4" "$PY" "$SCRATCH/vp4/bench_memory_clean.py"

# Instrumented tracemalloc allocation attribution (top alloc sites & Python-heap peak)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$WT:$SCRATCH/pytools:$SCRATCH/vp4" "$PY" "$SCRATCH/vp4/bench_memory.py"
```

#### Startup & Steady-State RSS (Zero-`tracemalloc` Clean Subprocesses vs. `tracemalloc` Heap)

| Stage | Clean Wall (ms) | Clean `VmRSS` (MiB) | Clean `VmHWM` (MiB) | Delta vs Bare (MiB) | `tracemalloc` Cur / Peak (MiB) |
|---|---:|---:|---:|---:|---:|
| (a) Bare Python 3.11 | — | 18.24 | 18.24 | 0.00 | 0.00 / 0.00 |
| `import user_agents` alone *(dead import)* | **112.91** | 21.46 | 21.46 | **+3.22** | 3.09 / 3.25 |
| `import flask` alone *(eager in `cli/util.py`)* | **66.12** | 32.72 | 32.72 | **+14.48** | 11.70 / 11.73 |
| `import ankerctl` | 154.70 | 44.36 | 44.36 | +26.12 | 19.55 / 20.54 |
| (b) `import web` | 373.58 | 53.25 | 53.25 | +35.01 | 24.97 / 28.77 |
| (c) App init + `PrintHistory`(500) + `FilamentStore`(50) + config | 383.59 | 54.57 | 54.57 | +36.33 | 25.09 / 28.77 |
| (d) After 100 mixed API `GET` requests | — | **55.41** | **55.41** | +37.17 | 26.31 / 28.77 |

**Top `tracemalloc` allocations after `import web`:**
1. `<frozen importlib._bootstrap_external>:729` (loaded module code/bytecode objects): `12,164.5 KiB` (`96,925` objects)
2. `<frozen importlib._bootstrap>:241`: `2,844.2 KiB` (`22,665` objects)
3. `re/_compiler.py:761` (compiled regexes — **`763.7 KiB` / 90.1% comes solely from dead `user_agents`!**): `847.4 KiB` (`1,437` objects)
4. `<frozen abc>:106`: `339.7 KiB`
5. `dataclasses.py:433`: `241.6 KiB`
6. `jinja2/environment.py:709` (after rendering `GET /`): `336.3 KiB`

#### (e) Large GCode Upload + Archive (`POST /api/files/local`, `print=true`, synthetic OrcaSlicer GCode with footer metadata & thumbnail, PPPP network mocked, `RateLimiter` bypassed for pure CPU/disk timing)

| Payload Size | Clean Baseline `VmRSS` (MiB) | Clean Peak `VmHWM` (MiB) | Clean Peak RSS Delta (MiB) | **RAM Multiplier (`ΔHWM / Payload`)** | Clean Post-Upload `VmRSS` (MiB) | Clean Pure CPU+Disk Wall (ms) | `tracemalloc` Peak (MiB) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **20.0 MiB** | 56.20 | **194.07** | **+137.87** | **6.89×** | 124.66 (+68.5) | **1,867.74** | 132.66 (`6.63×`) |
| **50.0 MiB** | 56.27 | **400.80** | **+344.52** | **6.89×** | 73.89 (+17.6) | **18,192.76** | 330.62 (`6.61×`) |

*(Under `tracemalloc`, `VmHWM` reached `254.41 MiB` for 20 MB and `541.02 MiB` for 50 MB due to `tracemalloc`'s per-object allocation table on ~1.5M strings; the **clean zero-tracemalloc `6.89×` multiplier (`194.07 MiB` / `400.80 MiB`)** is the authoritative production figure.)*

#### Stage-by-Stage Pure CPU Breakdown Inside `FileTransferService.send_bytes()` (Zero-`tracemalloc`)

| Stage (`file:line`) | 20 MiB Time (ms) | 50 MiB Time (ms) | 50 MiB `tracemalloc` Peak (MiB) | Scaling |
|---|---:|---:|---:|---|
| `extract_layer_count` (`cli/util.py:318`) | 58.91 | 146.08 | 229.49 | `O(N)` full decode + `splitlines()` |
| `extract_filament_info` (`cli/util.py:353`) | 252.51 | 654.53 | 229.49 | `O(N)` full decode + 2 regexes/line to footer |
| `patch_gcode_time` (`cli/util.py:217`) | 212.45 | 622.08 | **330.88** | `O(N)` full decode + `splitlines()` + join + encode |
| `extract_gcode_thumbnail` (`cli/util.py:265`) | 121.73 | 344.10 | 279.52 | `O(N)` full decode + scans every line past header! |
| `FileUploadInfo.from_data` (`libflagship/ppppapi.py:100`) | 21.36 | 56.68 | 101.17 | `O(N)` C MD5 (~935 MiB/s) |
| **`cli.util.split_chunks(raw, 32768)` (`cli/util.py:120`)** | **1,164.38** | **14,332.72** | 201.13 | **`O(N²)` — 40 GB copied for 50 MiB!** |

---

### 3.3 Flask Endpoint Latency & Config Disk-Read Amplification

**Reproducible command:**
```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$WT:$SCRATCH/pytools:$SCRATCH/vp4" "$PY" "$SCRATCH/vp4/bench_flask.py"
```
Isolated config in `$SCRATCH/vp4/flask_cfg` (2 printers, 500-row `PrintHistory` DB with 50 archived entries, 50 `FilamentStore` rows, 2,000 lines in `_ConsoleLogBuffer`, zero network).

| Endpoint | Iters | Min (ms) | Median (ms) | Mean (ms) | p95 (ms) | p99 (ms) | Resp Bytes | `config.load()` Disk Reads / Req | Est. Pi 3B Median |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `GET /` (Jinja render) | 200 | 1.595 | **1.979** | 2.613 | 6.259 | 8.963 | 200,792 | **1** | ~20–30 ms |
| `GET /api/health` | 300 | 0.207 | **0.215** | 0.226 | 0.258 | 0.537 | 16 | 0 | ~2 ms |
| `GET /api/version` | 300 | 0.206 | **0.221** | 0.263 | 0.395 | 0.627 | 56 | 0 | ~2 ms |
| `GET /api/printers` | 300 | 0.414 | **0.556** | 0.705 | 1.468 | 2.620 | 261 | **1** | ~6–8 ms |
| `GET /api/history` (active, limit=50, 500-row DB) | 300 | 2.819 | **3.943** | 4.566 | **8.772** | 10.823 | 22,980 | **2** | **~40–90 ms** |
| `GET /api/history?filter=all&limit=500` | 200 | 8.141 | **9.227** | 9.778 | **13.419** | 16.379 | 216,662 | **2** | **~90–180 ms** |
| `GET /api/filaments` (50 rows) | 300 | 1.253 | **1.276** | 1.304 | 1.478 | 1.668 | 40,070 | **1** *(via `before_request`!)* | ~13–18 ms |
| `GET /api/printer/runtime-state` *(polled q5s)* | 300 | 0.781 | **0.794** | 0.803 | 0.854 | 0.924 | 1,383 | **3** *(6 `Config` inits!)* | ~8–12 ms |
| `GET /api/settings/filament-service` | 300 | 0.659 | **0.671** | 0.685 | 0.724 | 0.825 | 262 | **2** *(+1 adv JSON)* | ~7–10 ms |
| `GET /api/console/logs` (2000 buf, tail 200) | 300 | 0.368 | **0.376** | 0.381 | 0.403 | 0.470 | 20,695 | 0 | ~4 ms |
| `GET /api/console/logs?after=1999` *(idle poll q2s)* | 300 | 0.276 | **0.303** | 0.325 | 0.404 | 0.641 | 198 | 0 | ~3 ms |
| `POST /api/files/local` (unauth `401`) | 300 | 0.432 | **0.451** | 0.465 | 0.554 | 0.667 | 86 | **1** *(before auth!)* | ~5 ms |
| `POST /api/files/local` (auth, 10 MiB, 10 Mbps limiter) | 10 | 8,810.8 | **8,928.0** | 8,977.7 | 9,222.9 | 9,239.8 | 74 | **4** | ~20 s (`1.19 s` x86 CPU + `8.39 s` rate-limit sleep) |

---

### 3.4 Protocol Encode/Decode & Transfer Hot Paths (`libflagship` & `cli.util`)

**Reproducible commands:**
```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$WT:$SCRATCH/pytools:$SCRATCH/vp4" "$PY" "$SCRATCH/vp4/bench_protocol.py"
# Plus zero-tracemalloc 25MB GCode + recv() + fast split_chunks verification (stored in $SCRATCH/vp4/extras_results.json)
```

#### PPPP Packet & Transport Micro-Benchmarks

| Operation (`file:line`) | Iters | Total (ms) | µs / op | ops / sec | Notes |
|---|---:|---:|---:|---:|---|
| `PktDrw` (1 KB) `.pack()` (`libflagship/pppp.py:560`) | 20,000 | 14.57 | **0.729** | 1,372,452 | Pure struct/bytes pack |
| `PktDrw` (1 KB) `Message.parse()` (`libflagship/pppp.py:314`) | 20,000 | 47.21 | **2.360** | 423,651 | Dataclass + `IntType` wrappers |
| `PktDrwAck` `.pack()` (`libflagship/pppp.py:587`) | 20,000 | 20.05 | **1.002** | 997,755 | 1 ACK entry |
| `PktDrwAck` `Message.parse()` | 20,000 | 48.56 | **2.428** | 411,831 | `Array.parse` loop |
| `PktAlive` `.pack()` / `parse()` | 20,000 | 5.19 / 13.85 | **0.260 / 0.693** | 3.85M / 1.44M | 4-byte packet |
| `Xzyh` (1 KB) `.pack()` / `parse()` (`libflagship/pppp.py:439`) | 20,000 | 24.54 / 85.55 | **1.227 / 4.277** | 815k / 234k | 16-byte header + payload |
| **`AnkerPPPPBaseApi.send(PktDrw 1KB)` (current, WARNING lvl)** | 10,000 | 85.09 | **8.508** | 117,530 | **10.3× slower!** Re-parses + formats `str(msg)` |
| `AnkerPPPPBaseApi.send(PktDrw 1KB)` (without re-parse/f-string) | 10,000 | 8.24 | **0.824** | 1,213,777 | Target baseline |
| **`AnkerPPPPBaseApi.send(PktDrwAck)` (current, WARNING lvl)** | 10,000 | 65.20 | **6.520** | 153,370 | **6.5× slower** on every video ACK |
| **`AnkerPPPPBaseApi.recv(1KB DRW)` (current, WARNING lvl)** | 10,000 | 64.16 | **6.416** | 155,860 | **2.6× slower!** `get/settimeout`×2 + `str(msg)` |
| `AnkerPPPPBaseApi.recv(1KB DRW)` (no f-string / `settimeout`) | 10,000 | 24.56 | **2.456** | 407,166 | Target baseline |
| **`Aabb` (32 KB) `pack_with_crc` / `parse_with_crc`** | 1,000 | 228.38 / 233.97 | **228.38 / 233.97** | 4,379 / 4,274 | 98% spent in `ppcs_crc16` |
| **`ppcs_crc16(32 KB)` current (`libflagship/util.py:22`)** | 1,000 | 223.83 | **223.83** | 4,468 | Calls `crcmod.mkCrcFun()` every call! |
| `ppcs_crc16(32 KB)` precompiled once at module load | 1,000 | 63.96 | **63.96** | 15,635 | **3.50× faster** (`160 µs`/call saved) |

#### `Wire` (`bytearray` + `Condition`) vs `multiprocessing.Pipe` (10,000 × 1 KB chunks)

| Benchmark | Wall (ms) | CPU (ms) | µs / chunk | Chunks / s | Throughput (MiB/s) |
|---|---:|---:|---:|---:|---:|
| `Wire` (`bytearray` + `Condition`, 2 threads concurrent) | **34.76** | **34.87** | 3.48 | 287,651 | 280.9 |
| `Wire` (10 MiB backlog drained 1 KB at a time) | **21.77** | — | 2.18 | 459,348 | 448.6 |
| `multiprocessing.Pipe` (2 threads concurrent, comparison) | 44.43 | 60.39 | 4.44 | 225,090 | 219.8 |
| `Wire` real-time 1,500 chunks/s (3,000 chunks over 2.00 s) | 2,000 | **40.61** | — | 1,500 | **2.03% CPU (x86)** / ~20% (Pi 3B) |

*(Important verification: `Wire` using `bytearray` is **22% faster wall-time and 42% lower CPU** than `multiprocessing.Pipe`, and CPython's `bytearray` amortized head-offset optimization makes `del self.buf[:1024]` fast even on a 10 MiB backlog.)*

#### Large Payload Transfer Components (10 MiB vs 50 MiB)

| Component | 10 MiB Time (ms) | 10 MiB Traced Peak (MiB) | 50 MiB Time (ms) | 50 MiB Traced Peak (MiB) | 50 MiB / 10 MiB Time Ratio |
|---|---:|---:|---:|---:|---:|
| `FileUploadInfo.from_data` (MD5) | 10.71 | 0.01 | 53.38 | 0.01 | `4.98×` (linear, ~935 MiB/s) |
| **`cli.util.split_chunks(data, 32768)`** *(current)* | **93.87** | **19.97** | **15,687.34** *(14,332.7 clean)* | **99.97** | **`167.1×` (super-quadratic O(N²)+L3 spill!)** |
| `[data[i:i+32768] for i in range(...)]` *(O(N) fix)* | — | — | **27.86** | ~50.0 | **514× faster** than current |
| `[memoryview(data)[i:i+32768] ...]` *(zero-copy)* | — | — | **0.17** | ~0.1 | **84,310× faster** than current |
| `Channel.write(payload, block=False)` (1 KB chunks) | 46.81 | 13.37 | 278.20 | 66.88 | `5.94×` |
| **`Channel.poll()` draining full `backlog` (`pop(0)`)** | **436.48** (`42.6 µs/pkt`) | — | **3,271.18** (`63.9 µs/pkt`) | — | **`7.49×` (`O(N²)` `list.pop(0)`)** |

#### MQTT `MqttMsg` (207-byte JSON telemetry -> 273-byte encrypted frame, 1,000 iters)

| Operation | Total (ms) | µs / op | ops / sec | Share of `parse`/`pack` |
|---|---:|---:|---:|---:|
| `MqttMsg.pack(key)` | 15.222 | **15.222** | 65,695 | 100% |
| `MqttMsg.parse(raw, key)` | 22.148 | **22.148** | 45,151 | 100% |
| `mqtt_aes_encrypt` (`AES-256-CBC` + PKCS7) | 7.007 | **7.007** | 142,716 | 46% of `pack` |
| `mqtt_aes_decrypt` (`AES-256-CBC` + unpad) | 7.275 | **7.275** | 137,448 | 33% of `parse` |
| `xor_bytes` (pure Python byte loop, 273 B) | 3.925 | **3.925** | 254,772 | 18% of `parse` / 26% of `pack` |

#### 25 MiB GCode Processing (`cli/util.py`, 730,229 lines)

| Function (`cli/util.py`) | Orca Footer Clean (ms) | Prusa No-Header Clean (ms) | `tracemalloc` Peak (MiB) | Est. Pi 3B Time (ms) |
|---|---:|---:|---:|---:|
| `patch_gcode_time` (`:217`) | **312.05** | 265.55 | **139.79** (`5.59×`) | ~3,100 ms |
| `extract_filament_info` (`:353`) | **302.60** | 294.98 | 89.09 (`3.56×`) | ~3,000 ms |
| `extract_gcode_thumbnail` (`:265`) | **139.40** | 161.01 | 89.12 (`3.56×`) | ~1,400 ms |
| `extract_layer_count` (`:318`) | **79.69** | 71.89 | 89.09 (`3.56×`) | ~800 ms |
| **Combined 4 passes on 1 upload** | **833.74 ms** | **793.43 ms** | **139.79 MiB** | **~8.3 seconds** |

---

### 3.5 SQLite `PrintHistory` (500 & 5,000 Rows) & `FilamentStore` (50 Profiles)

**Reproducible command:**
```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$WT:$SCRATCH/pytools:$SCRATCH/vp4" "$PY" "$SCRATCH/vp4/bench_sqlite.py"
```

#### Latency Scaling (On-Disk SQLite in `$SCRATCH/vp4/sqlite_bench_*`)

| Operation | 500 Rows Median (ms) | 500 Rows p95 (ms) | 5,000 Rows Median (ms) | 5,000 Rows p95 (ms) | 5k / 500 Ratio |
|---|---:|---:|---:|---:|---:|
| `list_entries(limit=50)` (50 archived rows -> `realpath`×4) | **3.5122** | 3.6468 | **3.6103** | 3.7343 | `1.03×` (I/O-bound) |
| `get_history(limit=50, printer_index=0)` (default API) | **1.7124** | 1.7573 | **2.1861** | 2.3081 | `1.28×` |
| `get_history(offset=100, limit=50, printer_index=0)` *(no archives -> isolates SQL)* | **0.4003** | 0.4453 | **1.4478** | 1.5341 | **`3.62×`** *(temp B-tree sort)* |
| `get_history(limit=500, printer_index=None)` | 5.1630 | 5.6883 | 5.3764 | 5.6984 | `1.04×` |
| `get_count(printer_index=0)` (default API) | **0.0189** | 0.0229 | **0.1668** | 0.2056 | **`8.83×`** |
| `get_count(printer_index=None)` | 0.0036 | 0.0037 | 0.0045 | 0.0048 | `1.25×` |
| `get_entry(id)` | 0.0139 | 0.0172 | 0.0151 | 0.0182 | `1.09×` |
| `record_start()` (50× sequential, spawns `history-prune` thread!) | 0.1266 | 0.1819 | 0.1375 | 0.1729 | `1.09×` |
| `record_finish()` (50× sequential, contends w/ prune thread) | **0.3241** | 0.3485 | **0.9697** | 1.0212 | **`2.99×`** |
| `_prune()` (no-op retention/count check + `listdir`) | **0.2516** | 0.4446 | **1.2157** | 1.2658 | **`4.83×`** *(full scans)* |
| `_prune()` (trim 50 excess rows, single run) | 0.3263 | — | 0.9219 | — | `2.83×` |
| **WAL growth after 50 `start`+`finish` pairs (~15 KiB logical)** | **+1,641.6 KiB** | — | **+2,116.3 KiB** | — | **>100× write amp!** |
| `FilamentStore.list_all()` (50 profiles) | 0.5075 | 0.5123 | — | — | `O(N)` (`SCAN filaments`) |
| `FilamentStore.get(id)` / `create()` / `delete()` | 0.0171 / 0.0416 / 0.0113 | 0.0176 / 0.0466 / 0.0136 | — | — | PK lookup |

#### Live Connection PRAGMAs & Schema Indexes

- **Live PRAGMAs** (both `PrintHistory` and `FilamentStore`): `journal_mode=wal`, `synchronous=1` (`NORMAL`), `page_size=4096`, `cache_size=-2000` (2 MiB), `wal_autocheckpoint=1000` (4 MiB), `busy_timeout=10000`, `foreign_keys=1`. (`history.db` `user_version=2`; `filament.db` `user_version=1`.)
- **Existing `print_history` indexes:** `idx_task_id(task_id)` *(REDUNDANT!)*, `idx_print_history_printer_status(printer_index, status)`, `idx_print_history_task_printer(task_id, printer_index)`.
- **Existing `filaments` indexes:** None beyond `INTEGER PRIMARY KEY`.

#### `EXPLAIN QUERY PLAN` Audit (All Queries in `history.py` & `filament.py`)

| Query (`web/service/history.py` / `filament.py`) | SQLite Query Plan | Assessment |
|---|---|---|
| `get_history(printer_index=0, limit=50)` **[DEFAULT API]** | `MULTI-INDEX OR` -> `SEARCH idx_print_history_printer_status` (×2) -> **`USE TEMP B-TREE FOR ORDER BY`** | **Hot-path temp sort** of all rows for printer |
| `get_history(printer_index=None, limit=50)` | `SCAN print_history` (reverse rowid PK scan with `LIMIT 50`) | Fast (`LIMIT` early-stops on rowid B-tree) |
| `get_count(printer_index=0)` **[DEFAULT API]** | `MULTI-INDEX OR` -> `COVERING INDEX idx_print_history_printer_status` (×2) | Counts every row for printer (`O(N)` index scan) |
| `_select_existing_task_row(printer_index=0)` | `SEARCH idx_task_id (task_id=?)` -> `USE TEMP B-TREE FOR ORDER BY` | Fast (small cardinality per `task_id`) |
| `_batch_archive_fallbacks(10 task_ids)` | `SEARCH idx_task_id (task_id=?)` -> `USE TEMP B-TREE FOR ORDER BY` | Good batching (K-5 fix works) |
| `_prune`: `DELETE WHERE started_at < ? AND status != 'started'` | **`SCAN print_history`** | **Full table scan** (no index on `started_at`) |
| `_prune`: `DELETE ... id NOT IN (SELECT id ... LIMIT ?)` | **`SCAN print_history` + LIST SUBQUERY `SCAN print_history` + BLOOM FILTER** | **Double full table scan** |
| `_delete_unreferenced_archives`: `SELECT DISTINCT archive_relpath` | **`SCAN print_history` + `USE TEMP B-TREE FOR DISTINCT`** | **Full table scan** on every prune & delete |
| `record_start` orphans (`printer_index=0`) | `SEARCH idx_print_history_printer_status (printer_index=? AND status=?)` | Indexed |
| `record_start` orphans / `_find_active` (`printer_index=None`) | **`SCAN print_history`** | **Full table scan** (index leads with `printer_index`) |
| `_find_active` by `task_id`+`printer_index` | `SEARCH idx_print_history_task_printer` | Indexed |
| `get_entry(id)` / `FilamentStore.get(id)` / `delete(id)` | `SEARCH ... USING INTEGER PRIMARY KEY (rowid=?)` | Optimal `O(log N)` |
| `FilamentStore.list_all()` | `SCAN filaments` | Fine for ~50 rows |

---

### 3.6 Background Service Loops, Idle Wakeups & Loopback Video-Rate CPU

**Reproducible command:**
```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$WT:$SCRATCH/pytools:$SCRATCH/vp4" "$PY" "$SCRATCH/vp4/bench_loops.py"
```

| Measurement | Raw Result (x86_64) | Est. Pi 3B Impact |
|---|---|---|
| 4 stopped `Service` threads (`web/lib/service.py:286` `idle(timeout=0.1)`) | **38.0 wakeups/s** (19 wakeups/svc in 2.0 s), `2.64 ms` CPU | ~38–76 unnecessary thread wakeups/s (1–2 printers) |
| `PPPPService._attempt_run()` idle on blocking UDP socket (`_min_iteration_sec=0.0`) | **10 iter/s**, `1.77 ms` CPU (`0.18%` core) | **Not a busy-wait** when socket blocks (`recv(timeout=0.1)`), ~1.8% core |
| `PPPPService._attempt_run()` at **1,500 × 1 KB DRW/s + ACKs** over loopback (2.08 s, 3,000 pkts) | **`219.82 ms` CPU = `10.56%` of 1 i9 core** (`73.27 µs` CPU/pkt) | **~85–100%+ of 1 Cortex-A53 core** JUST for PPPP UDP RX + DRW ACK! |
| `for ch in api.chans: ch.poll()` (all 8 channels, 10,000 calls) | **`80.06 ms`** (`8.01 µs` per `api.poll()` call) | ~80 µs/pkt -> **12% of 1 Pi 3B core** at 1,500 pkt/s for 7 empty channels |

---

## 4. `pyinstrument` CPU Hotspots

Saved full call-tree profiles under `$SCRATCH/vp4/profiles/*.txt` (`interval=0.0005s`):

### 4.1 `GET /api/printer/runtime-state` (250 iters, `0.396s` total — polled every 5 s)
```text
0.3963 FlaskClient.get
├─ 0.1829 Flask.dispatch_request -> app_api_printer_runtime_state
│  ├─ 0.0938 _build_runtime_state_payload -> _resolve_camera_settings
│  │  ├─ 0.0593 AnkerConfigManager.load -> json.load -> Config.from_dict  [DISK READ #3]
│  │  └─ 0.0215 AnkerConfigManager.open -> Config.__init__ -> PlatformDirs [THROWAWAY DEFAULT #3]
│  └─ 0.0831 _requested_printer_index
│     ├─ 0.0596 AnkerConfigManager.load -> json.load -> Config.from_dict  [DISK READ #2]
│     └─ 0.0190 AnkerConfigManager.open -> Config.__init__ -> PlatformDirs [THROWAWAY DEFAULT #2]
└─ 0.0917 Flask.preprocess_request -> _block_unsupported_device
   └─ 0.0857 _requested_printer_index
      ├─ 0.0597 AnkerConfigManager.load -> json.load -> Config.from_dict  [DISK READ #1]
      └─ 0.0225 AnkerConfigManager.open -> Config.__init__ -> PlatformDirs [THROWAWAY DEFAULT #1]
```
**Key takeaway:** **66.3% (`0.263s / 0.396s`)** of `/api/printer/runtime-state` is wasted reading `default.json` 3 times and constructing 3 throwaway default `Config` instances!

### 4.2 `GET /api/history` (200 iters, 500-row DB, limit=50, `1.133s` total)
```text
1.1324 FlaskClient.get
└─ 0.9955 app_api_history (web/__init__.py:4789)
   ├─ 0.7124 PrintHistory.get_history (web/service/history.py:651)
   │  ├─ 0.6241 PrintHistory._decorate_entry (web/service/history.py:354)   [55.1% OF TOTAL REQUEST!]
   │  │  ├─ 0.2924 _archive_abspath -> os.path.realpath (×2 per row)
   │  │  ├─ 0.2827 _thumbnail_abspath -> os.path.realpath (×2 per row)
   │  │  └─ 0.0190 os.path.exists -> stat
   │  ├─ 0.0367 Connection.execute (SQLite query)                           [ONLY 3.2%!]
   │  └─ 0.0363 _batch_archive_fallbacks
   ├─ 0.0970 flask.url_for (50 calls/req)                                   [8.6%]
   ├─ 0.0811 _requested_printer_index -> config.open() [DISK READ #1]       [7.2%]
   └─ 0.0767 config.open() for printer_names           [DISK READ #2]       [6.8%]
```
**Key takeaway:** `os.path.realpath` inside `_decorate_entry` takes **11.5× more CPU** than SQLite itself.

### 4.3 `GET /` (150 iters, `0.558s` total)
- `0.3561s` (**63.8%**): `render_template("index.html")` (Jinja2 rendering 196 KiB HTML across `base.html`, `index.html`, `macro.html`, and 7 tabs)
- `0.0455s` (**8.2%**): `config.open()` (`0.0250s` wasted on throwaway `Config()` default + `0.0205s` JSON load)
- `0.0283s` (**5.1%**): `json.dumps(cli.countrycodes.country_codes)` re-serializing a static dict on every request
- `0.0280s` (**5.0%**): `_ffmpeg_available()` -> `shutil.which("ffmpeg")` walking `$PATH` on every request

### 4.4 `GET /api/settings/filament-service` (250 iters, `0.338s` total)
- `0.1712s` (**50.7%**): Two `config.open()` disk reads + throwaway `Config()` defaults (`_requested_printer_index` + handler body)
- `0.0271s` (**8.0%**): `_load_filament_swap_commands()` calling `json.loads(json.dumps(FILAMENT_SWAP_ADVANCED_CONFIG_DEFAULT))` + reading `filament_swap_commands.json`

### 4.5 `GET /api/console/logs?after=1999` (300 iters, idle 2 s poll, `0.177s` total)
- `0.0351s` (**73.0%** of handler CPU): `_ConsoleLogBuffer.snapshot()` copying all 2,000 deque items and filtering `[entry for entry in entries if entry["id"] > after_id]` only to return `[]`.

### 4.6 `POST /api/files/local` (3 iters, 10 MiB GCode, `28.595s` wall / `3.566s` CPU)
- `25.164s` wall: `RateLimiter.throttle()` sleep (intentional 10 Mbps default limit = `8.39s`/10 MiB)
- `3.566s` pure CPU (`1.189s` per 10 MiB upload): `extract_filament_info` (`1.325s`, 37.2%), `patch_gcode_time` (`0.897s`, 25.1%), `extract_gcode_thumbnail` (`0.494s`, 13.9%), `cli.util.split_chunks` (`0.459s`, 12.9% at 10 MiB — dominates at 78.8% by 50 MiB due to `O(N²)`!).

---

## 5. Detailed Performance Findings

### `PERF-01` — Quadratic `O(N²)` `cli.util.split_chunks()` Copies ~40 GB of RAM for a 50 MB Upload
- **Severity:** `CRITICAL` | **Confidence:** `CONFIRMED`
- **Location:** `cli/util.py:120-126`, called on every file upload by `cli/pppp.py:340` (`pppp_send_file`)
- **Root Cause:**
  ```python
  def split_chunks(data, chunksize):
      data = data[:]
      res = []
      while data:
          res.append(data[:chunksize])
          data = data[chunksize:]  # O(N) copy of shrinking bytes tail on every iteration!
      return res
  ```
  For a 50 MiB payload (`N = 52,428,800`, `chunksize = 32,768`, `1,600` iterations), `data = data[chunksize:]` copies `1,600 × 1,599 / 2 × 32 KiB ≈ 40.0 GiB` of memory and materializes all 1,600 chunks simultaneously alongside `data`.
- **Measured Evidence:**
  - Command: `bench_protocol.py` and `bench_memory_clean.py`
  - `10 MiB`: **`93.87 ms`** (`+19.97 MiB` traced peak)
  - `20 MiB`: **`1,164.38 ms`** (clean)
  - `50 MiB`: **`14,332.72 ms`** clean / **`15,687.34 ms`** under `tracemalloc` (`+99.97 MiB` traced peak, `+57.98 MiB` RSS delta) — a **167× slowdown** for a 5× size increase due to spilling out of the i9's 20 MiB L3 cache into DRAM.
  - Measured `O(N)` replacement `[data[i:i+32768] for i in range(0, len(data), 32768)]`: **`27.86 ms`** (**514× faster**). Zero-copy `memoryview`: **`0.17 ms`** (**84,310× faster**).
- **Pi 3B Impact:** At ~0.5–1.0 GB/s single-core LPDDR2 copy speed, 40 GiB of copies freezes the upload thread at 100% CPU for **~40–80+ seconds** on a 50 MiB GCode file (and **~160–320 s** on 100 MiB) *before the first PPPP data block is sent*, reliably tripping slicer HTTP timeouts (30–60 s) and Caddy proxy timeouts.
- **Recommendation:** Replace `split_chunks` with indexed slicing `return [data[i:i + chunksize] for i in range(0, len(data), chunksize)]` (for backwards compatibility with `tests/test_cli_util.py`), and in `cli/pppp.py:340` iterate lazily via `memoryview` slices (`for pos in range(0, total, blocksize): chunk = bytes(mv[pos:pos + blocksize])`) or stream directly from a file handle so zero full-file copies are allocated.

---

### `PERF-02` — `6.89×` Peak RAM Amplification on GCode Uploads Risks OOM-Kill on 1 GB Pi 3B
- **Severity:** `CRITICAL` | **Confidence:** `CONFIRMED`
- **Location:** `web/__init__.py:555` (`UPLOAD_MAX_MB=512`), `web/service/filetransfer.py:48,68-70,97,105`, `web/service/history.py:262-275`, `cli/util.py:217-371`
- **Root Cause:**
  1. `FileTransferService.send_file()` reads the entire upload into RAM (`raw = fd.read()`, line 48).
  2. `extract_layer_count(raw)` (`cli/util.py:327-331`), `extract_filament_info(raw)` (`:356-361`), `patch_gcode_time(raw)` (`:227-231`), and `extract_gcode_thumbnail(payload)` (inside `history.archive_upload`, `:268-277`) **each independently decode the entire `bytes` buffer to a Python `str` and call `.splitlines()`**, creating a list of ~730k (25 MiB) to ~1.5M (50 MiB) Python `str` objects in memory!
  3. Because OrcaSlicer/PrusaSlicer write `; estimated printing time` and `; filament_type` / `; filament_vendor` in the trailing slicer config block at the **end** of the file, `patch_gcode_time` and `extract_filament_info` iterate across all 730k–1.5M lines; `extract_gcode_thumbnail` has no early exit after header comments and **always scans every single line to EOF**.
  4. `patch_gcode_time` keeps `raw` (caller), `text`, `lines` (1.5M `str` objects), `"".join(lines)` (new `str`), and `.encode("utf-8")` (new `bytes` `data`) alive simultaneously, followed by `history.archive_upload` and `cli.util.split_chunks` allocating another 2× copy.
- **Measured Evidence:**
  - Command: `bench_memory_clean.py` (ZERO `tracemalloc`) & `bench_protocol.py`
  - **20 MiB upload:** Peak `VmHWM` = **`194.07 MiB`** (`+137.87 MiB` = **`6.89×`** payload; retained RSS `124.66 MiB`).
  - **50 MiB upload:** Peak `VmHWM` = **`400.80 MiB`** (`+344.52 MiB` = **`6.89×`** payload; `tracemalloc` peak `330.88 MiB` in `patch_gcode_time`).
  - **25 MiB GCode (730,229 lines) clean CPU:** `patch_gcode_time` `312.05 ms` + `extract_filament_info` `302.60 ms` + `extract_gcode_thumbnail` `139.40 ms` + `extract_layer_count` `79.69 ms` = **`833.74 ms`** pure CPU on i9 (~**8.3 seconds** on Pi 3B, before archiving or chunking).
- **Pi 3B Impact:** Even with 32-bit `armv7l` pointers shrinking Python `str`/list headers by ~35% (~`4.5–5.5×` multiplier -> ~`280–310 MiB` on a 50 MiB file), a **100 MiB GCode file** (only 20% of the configured `512 MiB` `UPLOAD_MAX_MB` limit) pushes total Pi 3B memory usage past 900 MiB (OS + Caddy + Tailscale + `ankerctl`), triggering **OOM-kill or severe microSD swap thrashing**.
- **Recommendation:**
  1. Never call `.decode().splitlines()` on the whole file: inspect only the **first 256 KiB** (header comments + thumbnail + `G28`) and **last 128 KiB** (slicer footer comments: `; estimated printing time`, `filament_type`, `filament_vendor`) using binary `bytes` regex/scanning (falling back to streaming line-by-line iteration over `fd.stream` only if PrusaSlicer `;LAYER_CHANGE` count is needed).
  2. Insert `;TIME:<seconds>\n` by byte-slicing (`data[:g28_offset] + marker + data[g28_offset:]`) or streaming into the archive file on disk, computing MD5 incrementally (`hashlib.md5()` chunks) while writing the archive, and reading 32 KiB chunks directly from the archived file during PPPP transmission.
  3. Lower the Pi-safe default `UPLOAD_MAX_MB` recommendation or document streaming limits. Expected gain: peak upload RAM drops from **`~345 MiB` (50 MiB file) to `< 2 MiB` constant**; GCode metadata CPU drops from **`~1.77 s` (50 MiB) to `< 15 ms`** (>100× faster).

---

### `PERF-03` — Unconditional Packet Re-Parsing, Eager Debug Formatting, and 8-Channel Polling in PPPP Hot Path
- **Severity:** `HIGH` | **Confidence:** `CONFIRMED`
- **Location:** `libflagship/ppppapi.py:486-498` (`recv`), `libflagship/ppppapi.py:500-509` (`send`), `libflagship/ppppapi.py:596-608` (`AnkerPPPPAsyncApi.poll`), `web/service/pppp.py:471-476`
- **Root Cause:**
  1. `AnkerPPPPBaseApi.send()` (`libflagship/ppppapi.py:507-508`):
     ```python
     resp = pkt.pack()
     ...
     msg = Message.parse(resp)[0]
     log.debug(f"TX  --> {str(msg)[:128]}")
     self.sock.sendto(resp, addr or self.addr)
     ```
     **Every single outgoing UDP packet** is packed to bytes, immediately **unpacked back into a brand-new dataclass via `Message.parse(resp)`**, converted to `str(msg)` (which formats `repr(bytes)` on `PktDrw`!), and discarded when logging is at `INFO`/`WARNING`.
  2. `AnkerPPPPBaseApi.recv()` (`libflagship/ppppapi.py:486-498`) invokes `gettimeout()` + `settimeout(timeout)` + `settimeout(prev_timeout)` (3 extra socket calls per packet) AND eagerly formats `f"RX <--  {str(msg)[:128]}"` even when `DEBUG` is off.
  3. `AnkerPPPPAsyncApi.poll()` (`:604-606`) loops over **all 8 channels** calling `ch.poll()` (which calls `ch.event.set()`, acquires `ch._tx_lock`, and calls `datetime.now()` 8 times!) on **every single iteration of the 4,096-packet non-blocking drain loop** in `PPPPService.worker_run()` (`web/service/pppp.py:473`), even though 7 of 8 channels have empty TX queues.
- **Measured Evidence:**
  - Command: `bench_protocol.py`, `bench_loops.py`, `extras_results.json`
  - `send(PktDrw 1KB)` at `WARNING` level: **`8.508 µs/op`** vs **`0.824 µs/op`** without re-parse/f-string (**10.3× slower**).
  - `send(PktDrwAck)` at `WARNING` level: **`6.520 µs/op`** vs `1.002 µs/op` (`pack()` alone) (**6.5× slower**).
  - `recv(1KB DRW)` at `WARNING` level: **`6.416 µs/op`** vs **`2.456 µs/op`** without eager f-string/`settimeout` (**2.61× slower**).
  - 8× `ch.poll()` per `api.poll()`: **`8.01 µs/call`** (`80.06 ms` / 10,000 calls).
  - Full loopback `PPPPService._attempt_run()` at 720p H.264 rate (**1,500 × 1 KB DRW/s + ACKs**): **`10.56%` of an i9-10850K single core** (`73.27 µs` CPU/packet).
- **Pi 3B Impact:** At `~10×` single-core Python slowdown on Cortex-A53, `10.56%` on an i9 projects to **~85–100%+ of one full Pi 3B CPU core** consumed exclusively by UDP DRW receive + ACK processing during 720p video streaming — leaving almost no headroom before XZYH parsing, WebSocket framing, and `ffmpeg` transcoding, directly contributing to video stalls/freezes.
- **Recommendation:**
  1. In `send()`, guard with `if log.isEnabledFor(log.DEBUG): log.debug("TX  --> %.128s", pkt)` — never call `Message.parse(resp)` on an object we already hold!
  2. In `recv()`, guard with `if log.isEnabledFor(log.DEBUG): log.debug("RX <--  %.128s", msg)`, and track `_sock_timeout` on the instance so `sock.settimeout()` is only called when `timeout` actually changes.
  3. In `Channel.poll()`, fast-return `[]` before `datetime.now()` if `not self.txqueue and not self.backlog` (skipping `event.set()` when no waiters exist or throttling channel TX polls to once per `worker_run` drain batch instead of once per RX packet). Expected gain: **~3–4× reduction in PPPP video-streaming CPU** (~25–35% of one Pi 3B core instead of ~100%).

---

### `PERF-04` — Uncached `BaseConfigManager.load()` & Eager Throwaway `Config()` Default Cause 1–4 Disk Reads/JSON Parses Per HTTP Request
- **Severity:** `HIGH` | **Confidence:** `CONFIRMED`
- **Location:** `cli/config.py:76-91,106-107`, `cli/model.py:52-95,238-273`, `web/__init__.py:408-418,426-447,6064-6087`
- **Root Cause:**
  1. `BaseConfigManager.load()` reads `default.json` from disk and parses it via `json.load(..., object_hook=...)` on **every call** with no mtime-based in-memory cache.
  2. `AnkerConfigManager.open()` (`cli/config.py:107`) passes `default=Config(account=None, printers=[])` **eagerly** as a function argument. Every call instantiates a throwaway `Config` object, executing all 5 `default_factory` functions (`default_timelapse_config()` -> `PlatformDirs("ankerctl").user_config_path` + ~25 `os.getenv` calls) *before* checking if `default.json` exists — then discards it immediately!
  3. `@app.before_request _block_unsupported_device()` (`web/__init__.py:6064-6087`) runs **before** `_check_api_key()` and calls `_requested_printer_index()`, which opens `default.json` from disk for every request matching `/api/printer/*`, `/api/files/*`, or `/api/filaments*` — even for endpoints that do not use config (`/api/filaments`) or unauthenticated `401` rejections!
  4. Route handlers then call `_requested_printer_index()` and `config.open()` again inside the handler body.
- **Measured Evidence:**
  - Command: `bench_flask.py` + `pyinstrument` (`profiles/api_printer_runtime_state.txt`, `profiles/api_settings_filament_service.txt`, `profiles/api_history_50.txt`)
  - `GET /api/printer/runtime-state` (polled q5s): **3 disk reads + 6 `Config` constructions** per request = **66.3%** of request CPU (`0.263s / 0.396s` over 250 reqs).
  - `GET /api/history`: **2 disk reads** (`13.9%` of request CPU).
  - `GET /api/settings/filament-service`: **2 disk reads** of `default.json` (`50.7%` of request CPU) + **1 disk read** of `filament_swap_commands.json` + `json.loads(json.dumps(...))` deepcopy (`8.0%`).
  - `GET /api/filaments` and unauth `401 POST /api/files/local`: **1 disk read** each via `before_request`.
  - `POST /api/files/local` (auth): **4 disk reads** per upload.
- **Pi 3B Impact:** With 2 browser tabs open, `/api/printer/runtime-state` alone triggers **72 disk reads + JSON parses + `PlatformDirs` lookups per minute** continuously in the background; unauthenticated `401` bursts on `/api/files/*` force repeated disk JSON deserialization.
- **Recommendation:**
  1. Change `BaseConfigManager._borrow` / `load` to accept a lazy `default_factory` (only invoked when file is missing/corrupt).
  2. Cache deserialized `default.json` in `AnkerConfigManager` keyed on `(stat.st_mtime_ns, stat.st_size)` (returning a shallow copy or read-only snapshot for `open()`, and invalidating on `save()`).
  3. Memoize `_requested_printer_index()` on `flask.g` per request, and order `_check_api_key` before `_block_unsupported_device` (or check a cached in-memory `app.config["printer_models"]` tuple).
  4. Replace `json.loads(json.dumps(FILAMENT_SWAP_ADVANCED_CONFIG_DEFAULT))` with `copy.deepcopy` + mtime caching of `filament_swap_commands.json`. Expected gain: **~60–70% latency reduction** on `/api/printer/runtime-state` and `/api/settings/filament-service`, and **zero disk reads** on steady-state requests.

---

### `PERF-05` — Dead `user_agents` Import (`30%` of `import web`) and Eager `flask` Import in `cli/util.py`
- **Severity:** `HIGH` | **Confidence:** `CONFIRMED`
- **Location:** `web/__init__.py:259` (`from user_agents import parse as user_agent_parse`), `requirements.txt:15`, `cli/util.py:9` (`from flask import make_response, abort`), `libflagship/cyclic.py:1` (`import unittest`), `ankerctl.py:16-36`
- **Root Cause:**
  1. `user_agent_parse` is imported at `web/__init__.py:259` and **referenced zero times** anywhere in the repository (`grep -rn "user_agent"` returns only `web/__init__.py:259` and `packaging/pyinstaller/ankerctl.spec:22`). Importing it executes `ua_parser_builtins.regexes`, compiling hundreds of browser/device regexes at startup.
  2. `cli/util.py:9` imports `flask` at top level exclusively for the 4-line helper `http_abort()` (`cli/util.py:138-141`), forcing every CLI invocation (`ankerctl.py --help`, `config show`, `mqtt`, `pppp`) to import all of Flask, Werkzeug, Jinja2, MarkupSafe, and ItsDangerous.
  3. `libflagship/cyclic.py:1` imports `unittest` unconditionally for an embedded `TestCyclic` class.
- **Measured Evidence:**
  - Commands: `-X importtime`, `hyperfine`, `bench_memory_clean.py`, `bench_memory.py`
  - `import user_agents` alone: **`112.91 ms`** clean wall (**`97.32–117.92 ms`** self-time in `ua_parser_builtins.regexes`), **`+3.22 MiB` RSS**, `763.7 KiB` in `re._compiler` — **30.2% of `import web` (`373.58 ms`)** wasted permanently!
  - `import flask` alone: **`66.12 ms`** clean wall (`40.93 ms` in `-X importtime`), **`+14.48 MiB` RSS** — **26–43%** of `ankerctl` CLI startup (`hyperfine` median `397.01 ms`, `43.73 MiB` RSS).
- **Pi 3B Impact:** Wastes **~1.1–1.5 seconds** on every `ankerctl webserver run` startup and permanently pins **~3.2 MiB** of unused regex tables in 1 GB RAM; slows every CLI command by **~0.7–1.0 s** and +14.5 MiB RSS.
- **Recommendation:** Delete `from user_agents import parse as user_agent_parse` (`web/__init__.py:259`) and drop `user-agents` from `requirements.txt` and `packaging/pyinstaller/ankerctl.spec`. Move `http_abort` to `web/util.py` (or lazy-import `flask` inside `http_abort`). Move `TestCyclic` out of `libflagship/cyclic.py` into `tests/`. Expected gain: **~30% faster web startup** (`-3.2 MiB` RSS) and **~35–40% faster CLI startup** (`-14.5 MiB` RSS).

---

### `PERF-06` — `PrintHistory._decorate_entry()` Issues 4× `os.path.realpath()` + 2× `os.path.exists()` Per Row (55–89% of `/api/history` Latency)
- **Severity:** `HIGH` | **Confidence:** `CONFIRMED`
- **Location:** `web/service/history.py:286-303` (`_archive_abspath`, `_thumbnail_abspath`), `web/service/history.py:354-375` (`_decorate_entry`), `web/service/history.py:651-673` (`get_history`)
- **Root Cause:** For every row returned by `get_history()`, `_decorate_entry()` calls `_archive_abspath()` (which calls `os.path.realpath(self._archive_dir)` AND `os.path.realpath(archive_path)`) and `_thumbnail_abspath()` (which calls `_archive_abspath()` again — two more `os.path.realpath()` calls!) plus `os.path.exists()` twice = **6 filesystem resolution/stat operations per row** (**300 syscalls** per 50-row page, **3,000 syscalls** for `limit=500`).
- **Measured Evidence:**
  - Command: `bench_flask.py` + `pyinstrument` (`profiles/api_history_50.txt`) + `bench_sqlite.py`
  - `GET /api/history` (500-row DB, limit=50): median **`3.943 ms`**, p95 **`8.772 ms`**.
  - `pyinstrument`: `_decorate_entry()` consumed **`62.4%`** of `app_api_history` (`0.624s / 1.000s`), with `os.path.realpath()` alone taking **`0.549s` (55.3%)** — **11.5× more CPU than SQLite query execution (`0.050s`)**.
  - Direct SQLite isolation: `list_entries(limit=50)` (50 rows with archives) = **`3.512 ms`** vs `get_history(offset=100, limit=50)` (0 archives) = **`0.400 ms`** -> **88.6% (`3.11 ms`) is filesystem `realpath`/`stat` overhead**.
- **Pi 3B Impact:** On a microSD ext4 filesystem (especially under concurrent timelapse/SQLite I/O or cold dentry cache), 300–3,000 `lstat` calls per `/api/history` request add **~30–100+ ms** latency.
- **Recommendation:** Resolve `self._archive_dir_real = os.path.realpath(self._archive_dir)` once at init, and inside `get_history()` take a single `existing_files = set(os.listdir(self._archive_dir))` snapshot (1 `getdents` syscall!) to check `archive_available` and `thumbnail_available` in `O(1)` dict/set lookups for all 50–500 rows (validating `os.path.basename(rel) == rel` without `realpath` unless symlinks are expected). Expected gain: **`~5–8×` faster `/api/history`** (`3.94 ms` -> `~0.6 ms` on x86).

---

### `PERF-07` — SQLite Missing Composite Index, Temp B-Tree Sorts, Redundant Index & >100× WAL Write Amplification
- **Severity:** `HIGH` | **Confidence:** `CONFIRMED`
- **Location:** `web/service/history.py:192-203` (indexes), `232-249` (`_prune`), `424-527` (`record_start`), `651-673` (`get_history`), `728-743` (`get_count`), `web/service/filament.py:318-328`
- **Root Cause:**
  1. Default `get_history(printer_index=0)` runs `WHERE printer_index=? OR printer_index IS NULL ORDER BY CASE WHEN printer_index IS NULL THEN 1 ELSE 0 END, id DESC LIMIT 50`. SQLite's `EXPLAIN QUERY PLAN` confirms `MULTI-INDEX OR` + **`USE TEMP B-TREE FOR ORDER BY`**, forcing SQLite to read and sort **every matching row** in the table on every paginated request.
  2. `_prune()` runs **three full table scans** (`SCAN print_history` on `started_at < ?`, double `SCAN print_history` on `id NOT IN (SELECT id ... LIMIT ?)`, and `SCAN print_history` + `TEMP B-TREE FOR DISTINCT` on `archive_relpath`).
  3. `record_start()` spawns a new `threading.Thread(target=self._prune)` OS thread on **every single print start**, causing lock contention with subsequent `record_finish()` calls and heavy WAL churn.
  4. `idx_task_id(task_id)` is redundant with `idx_print_history_task_printer(task_id, printer_index)` (same leading column).
  5. Unscoped `status='started'` lookups (`printer_index=None`) perform full table scans because `idx_print_history_printer_status` leads with `printer_index`.
  6. Note: `FilamentStore._connect()` (`web/service/filament.py:318-328`) does not acquire `self._lock` internally (unlike `PrintHistory._connect()`), though current public methods wrap calls with `self._lock`. Both classes also execute `conn.commit()` on every read-only `SELECT`.
- **Measured Evidence:**
  - Command: `bench_sqlite.py` (500 vs 5,000 rows on disk)
  - `get_history(offset=100, limit=50, printer_index=0)` (isolating SQL): `0.400 ms` (500 rows) -> **`1.448 ms`** (5,000 rows) (**`3.62×` slowdown**).
  - `get_count(printer_index=0)`: `0.0189 ms` -> **`0.1668 ms`** (**`8.83×` slowdown**).
  - `_prune()` no-op: `0.252 ms` -> **`1.216 ms`** (**`4.83×` slowdown**).
  - `record_finish()` (contending with spawned `history-prune` thread): `0.324 ms` -> **`0.970 ms`** (**`2.99×` slowdown**).
  - **WAL file growth** after 50 `record_start` + `record_finish` cycles (~15 KiB logical row data): **`+1,641.6 KiB`** (500 rows) and **`+2,116.3 KiB`** (5,000 rows) — **>100× write amplification!**
- **Pi 3B Impact:** Unnecessary random flash writes accelerate microSD card wear on a 24/7 Pi 3B print server; at thousands of prints (if `PRINT_HISTORY_MAX_ENTRIES` is raised), history pagination and pruning degrade linearly.
- **Recommendation:**
  1. Add `CREATE INDEX idx_print_history_printer_id ON print_history(printer_index, id DESC)` and rewrite scoped `get_history` as two index-ordered `LIMIT` slices (first `printer_index=? ORDER BY id DESC`, then `printer_index IS NULL ORDER BY id DESC` only if needed) — eliminating `TEMP B-TREE FOR ORDER BY` completely.
  2. Drop redundant `idx_task_id`; add `idx_print_history_started_at ON print_history(started_at)` and partial index `CREATE INDEX idx_print_history_active ON print_history(printer_index, id DESC) WHERE status = 'started'`.
  3. Replace `_prune()`'s `id NOT IN (SELECT id ...)` with an `O(log N)` cutoff seek: `DELETE FROM print_history WHERE status != 'started' AND id < (SELECT id FROM print_history ORDER BY id DESC LIMIT 1 OFFSET ?)`.
  4. Throttle `_prune()` (e.g., run at most once per hour or every 10 starts) instead of spawning a thread on every print start, and skip `conn.commit()` on read-only queries (`_connect(write=False)`).

---

### `PERF-08` — `ppcs_crc16()` Recompiles `crcmod.mkCrcFun` Lookup Table on Every 32 KB Block
- **Severity:** `MEDIUM` | **Confidence:** `CONFIRMED`
- **Location:** `libflagship/util.py:22-24`, called by `Aabb.parse_with_crc` (`libflagship/pppp.py:355`) and `Aabb.pack_with_crc` (`:362`)
- **Root Cause:** `ppcs_crc16()` invokes `crcmod.mkCrcFun(0x11021, rev=False, initCrc=0x0000, xorOut=0x0000)` *inside the function body* on every call, dynamically regenerating a 256-entry CRC table and compiling a Python function via `exec()` on every single 32 KB file-transfer frame and reply.
- **Measured Evidence:**
  - Command: `bench_protocol.py` (1,000 iterations on 32 KB payload)
  - Current `ppcs_crc16(32KB)`: **`223.83 µs/op`** (`4,468 ops/s`); `Aabb_32KB_pack_with_crc`: `228.38 µs/op` (98% CRC).
  - Precompiled module-level `_PPCS_CRC16`: **`63.96 µs/op`** (`15,635 ops/s`) — **3.50× faster** (`160 µs` wasted per call).
- **Pi 3B Impact:** Over a 50 MB upload (1,600 data blocks + 1,600 replies = 3,200 calls), wastes ~`512 ms` CPU on i9 -> **~5–7 seconds** of pure wasted CPU on Pi 3B.
- **Recommendation:** Move `_CRC16_FN = crcmod.mkCrcFun(0x11021, rev=False, initCrc=0x0000, xorOut=0x0000)` to module scope in `libflagship/util.py` (1-line change).

---

### `PERF-09` — `Channel.poll()` Uses `O(N)` `list.pop(0)` on `backlog` and `txqueue` & Linear List Membership on `acks`
- **Severity:** `MEDIUM` | **Confidence:** `CONFIRMED`
- **Location:** `libflagship/ppppapi.py:149-150,169,249-267,293-299`
- **Root Cause:** `Channel.backlog` and `Channel.txqueue` are Python `list`s drained via `self.backlog.pop(0)` (line 250) and `txq.pop(0)` (line 260), shifting all remaining elements on every pop (`O(N²)` for large backlogs). `Channel.rx_ack()` (line 169) filters `txqueue` with `tx[1] not in acks` where `acks` is a `list`, and `poll()` calls `txq.sort()` on every refill/retransmit.
- **Measured Evidence:**
  - Command: `bench_protocol.py`
  - `10 MiB` (`10,240` × 1 KB pkts): `Channel.write` `46.81 ms` (`13.37 MiB` traced), `Channel.poll` drain **`436.48 ms`** (`42.63 µs/pkt`).
  - `50 MiB` (`51,200` × 1 KB pkts): `Channel.write` `278.20 ms` (`66.88 MiB` traced), `Channel.poll` drain **`3,271.18 ms`** (`63.89 µs/pkt` — **7.49× slower** for 5× size).
  - *Nuance:* `cli.pppp.pppp_send_file()` currently sends 32 KB AABB frames one at a time (`≤33` packets in `backlog`), so standard web/CLI uploads do not trigger the 51,200-element cliff; direct multi-MB callers of `Channel.write()` do.
- **Pi 3B Impact:** Direct large `Channel.write()` calls incur ~30+ seconds of `pop(0)` overhead on Pi 3B; `txq.sort()` and list `acks` membership add steady overhead during video/file retransmissions.
- **Recommendation:** Use `collections.deque()` for `self.backlog`, `heapq` for `self.txqueue` deadlines, and `acks_set = set(acks)` in `rx_ack()`.

---

### `PERF-10` — Idle Service Thread Wakeups, Polling Loops, and Per-Tab Multi-WebSocket Thread Fan-Out
- **Severity:** `MEDIUM` | **Confidence:** `CONFIRMED`
- **Location:** `web/lib/service.py:253-287,631-644`, `web/service/pppp.py:128`, `web/__init__.py:2406-2811,5836`, `libflagship/ppppapi.py:394-408`, `cli/pppp.py:66-69`, `web/service/timelapse.py:387-404`, `web/notifications.py:259-263`
- **Root Cause:**
  1. `Service.run()` (`web/lib/service.py:286`) calls `self.idle(timeout=0.1)` in `RunState.Stopped` instead of waiting indefinitely (`timeout=None`), waking every stopped service thread **10 times/second** even though `start()` and `shutdown()` already call `self._event.set()`.
  2. `PPPPService` sets `_min_iteration_sec = 0.0` (`web/service/pppp.py:128`). **Confirmed NOT a busy-wait in normal idle operation** because `api.poll(timeout=0.1)` blocks inside `sock.recvfrom()` with a 0.1 s socket timeout (`10 iter/s`, `0.18%` CPU on x86). However, because the base-class 10 ms safety floor is completely removed, any edge case where `sock` is non-blocking or raises `BlockingIOError` immediately would spin at 100% CPU with zero backoff.
  3. Each open browser tab holds **4–5 persistent WebSocket connections** (`/ws/mqtt`, `/ws/ctrl`, `/ws/pppp-state`, `/ws/upload`, + `/ws/video` when active). On Werkzeug's threaded dev server (`web/__init__.py:5836`), each WS connection permanently occupies an OS thread (~8 MiB virtual stack, ~30–100 KiB RSS + Python thread state), with `/ws/pppp-state` waking at `1 Hz` (`time.sleep(1.0)`) and every `ServiceManager.stream()` waking at `1 Hz` (`q.get(timeout=1.0)`).
  4. Multiple helper loops still poll with `time.sleep(0.1)` (`cli/pppp.py:69`, `timelapse.py:391,403`, `notifications.py:263`) instead of waiting on `threading.Event` (`VideoQueue._frame_event` already exists!).
- **Measured Evidence:**
  - Command: `bench_loops.py`
  - 4 stopped services (1-printer idle server): **`38.0 wakeups/sec`** (`19` wakeups/svc in 2.0 s).
  - Idle `PPPPService`: **`10.0 iter/sec`**, `0.18%` CPU on x86.
- **Pi 3B Impact:** With 3 open browser clients (e.g., desktop + phone + tablet behind Caddy/Tailscale) and 2 configured printers, the process maintains ~25–30 live Python threads waking dozens of times per second plus ~2.85 HTTP polling req/s even while the printer is completely idle.
- **Recommendation:** Change `RunState.Stopped` in `web/lib/service.py:286` to `self.idle(timeout=None)`. Replace `time.sleep(0.1)` loops in `timelapse.py` and `notifications.py` with `vq.await_recent_frame()`. Add a minimal `1 ms` sleep in `PPPPService._attempt_run()` only if `api.poll()` returns `None` in `< 1 ms` (preventing accidental spin-loops without throttling active RX). Long term, multiplex `/ws/mqtt`, `/ws/ctrl`, `/ws/pppp-state`, and `/ws/upload` over a single WebSocket and push `runtime-state`/alerts/logs over it.

---

### `PERF-11` — Redundant Per-Request Work on `GET /` and Idle `GET /api/console/logs` Polls
- **Severity:** `MEDIUM` | **Confidence:** `CONFIRMED`
- **Location:** `web/__init__.py:92-124` (`_ConsoleLogBuffer.snapshot`), `web/__init__.py:220-252` (`_PrinterAlertBuffer.snapshot`), `web/__init__.py:336-355` (`_ffmpeg_path`), `web/__init__.py:2925,2932` (`app_root`)
- **Root Cause:**
  1. `_ConsoleLogBuffer.snapshot()` copies the entire 2,000-entry `deque` (`entries = list(self._entries)`) and scans all 2,000 items (`[entry for entry in entries if entry["id"] > after_id]`) on **every 2-second poll**, even when `after_id >= last_id` (zero new log lines). Same pattern in `_PrinterAlertBuffer.snapshot()`.
  2. `_ffmpeg_path()` (`web/__init__.py:336-355`) caches only the Windows WinGet walk, calling `shutil.which("ffmpeg")` (scanning every directory in `$PATH`) uncached on Linux on every `GET /`, `/api/settings/camera`, `/api/camera/*`, `/api/snapshot`, and every timelapse snapshot.
  3. `app_root()` (`web/__init__.py:2925`) calls `json.dumps(cli.countrycodes.country_codes)` on every `GET /` request for a static dictionary, and serves `200,792 bytes` of uncompressed HTML.
- **Measured Evidence:**
  - Command: `bench_flask.py` + `pyinstrument` (`profiles/root_index.txt`, `profiles/api_console_logs_idle.txt`)
  - `GET /`: median `1.979 ms`, p95 `6.259 ms` (`200,792` bytes). `json.dumps(country_codes)` = **`5.1%`**; `shutil.which("ffmpeg")` = **`5.0%`**.
  - `GET /api/console/logs?after=1999`: median `0.303 ms`; `_ConsoleLogBuffer.snapshot()` linear scan = **`73.0%`** of handler CPU.
- **Pi 3B Impact:** Adds ~10% unnecessary latency to every `GET /` load (~20–30 ms on Pi 3B) and unnecessary O(2000) list copies every 2 s per open tab.
- **Recommendation:** Add an `O(1)` fast-path inside `_ConsoleLogBuffer.snapshot()` and `_PrinterAlertBuffer.snapshot()` (`if after_id is not None and entries_last_id <= after_id: return ...` before `list(self._entries)`). Cache `_ffmpeg_path()` result (with optional TTL or `functools.lru_cache`). Pre-serialize `_COUNTRY_CODES_JSON = json.dumps(cli.countrycodes.country_codes)` once at module load.

---

### `PERF-12` — Frontend (`static/ankersrv.js`) Hot-Path Inefficiencies & Unthrottled Background Polling
- **Severity:** `MEDIUM` | **Confidence:** `CONFIRMED`
- **Location:** `static/ankersrv.js:224-229,233-235,358-391,456,1120,1216,1318-1326,1791-1830,4219,4302-4312`
- **Root Cause (Static Inspection of `ankersrv.js`, 298 KiB unminified):**
  1. **Zero `document.hidden` / `visibilitychange` throttling** across all 13 `setInterval` timers: every backgrounded browser tab continues hitting `/api/console/logs` (q2s), `/api/printer/alerts` (q4s), and `/api/printer/runtime-state` (q5s) — **0.95 HTTP req/s per tab indefinitely** (~57 req/min -> hits Pi 3B Flask + Caddy + Tailscale nonstop).
  2. **DOM-allocating `escapeHtml()` (`:224-229`) + full `innerHTML` console rebuild (`:381-384`):** `escapeHtml()` allocates a new `document.createElement("div")` and `createTextNode` on *every call*. Whenever new console lines arrive, `renderHomeConsoleEntries()` runs `escapeHtml()` on up to **400 lines** (800 DOM node allocations), replaces the entire `content.innerHTML`, and reads `pre.scrollHeight` (forced synchronous layout reflow).
  3. **Unconditional Chart.js rebuild every 2 s (`:4302-4312`):** Re-filters up to `3,600` points (`TEMP_BUFFER_MAX`), maps 5 brand-new arrays (calling `Date.toLocaleTimeString()` up to 3,600 times!), and invokes `tempChart.update()` every 2 s even when **no new temperature sample arrived** or when the Home tab / browser tab is hidden.
  4. **62.5 Hz `videoPump` (`setInterval(..., 16)`, `:1791-1830`):** Runs continuously whenever video WS is open, using `this.videoQueue.shift()` (`O(N)` array shift) instead of a head index. (Note: `ankersrv.js:1842` already avoids `ArrayBuffer.slice(0)` — good! And `AutoWebSocket._message` at `:1318-1326` double-calls `JSON.parse` only on the very first message while `!this.is_open`, not on steady-state messages.)
  5. **Large uncompressed asset payload:** `ankersrv.js` (298 KiB) + `chart.umd.min.js` (201 KiB) + `bootstrap.bundle.min.js` (79 KiB) + `jmuxer.min.js` (34 KiB) + `cash.min.js` (17 KiB) + `GET /` HTML (196 KiB) = **~825 KiB** raw on cold load.
- **Pi 3B Impact:** Unthrottled background HTTP polling from forgotten mobile/desktop browser tabs creates permanent server/Tailscale/Caddy load; on mobile/tablet browsers or low-power clients, Chart.js 2 s redraws and 400-line DOM escaping drain battery and cause UI jank.
- **Recommendation:** Pause/backoff `setInterval` polls when `document.hidden` is true; replace DOM `escapeHtml` with a 5-char regex replacement; incrementally append console lines via `textContent` nodes instead of rewriting `innerHTML`; guard `tempChartRefresh` with a `tempDataDirty` boolean + `document.hidden` check + `tempChart.update("none")` and store preformatted time labels on push; replace `videoQueue.shift()` with a ring-buffer index and wake the pump on incoming frames or `requestAnimationFrame`. Ensure Caddy enables `encode zstd gzip` for `/static/*` and `/`.

---

### `PERF-13` — Unshared Per-Client `ffmpeg` Subprocess Transcoding & Aggressive Timelapse Encoding/Stat Loops on Pi 3B
- **Severity:** `LOW` *(HIGH if MJPEG streaming or timelapse assembly is actively used on Pi 3B)* | **Confidence:** `CONFIRMED` (code structure) / `SUSPECTED` (exact Pi 3B libx264 fps/timeout)
- **Location:** `web/camera.py:252-278,341-367`, `web/__init__.py:4626-4728`, `web/service/timelapse.py:848-861,937-953,1030-1074,1289-1301,1384-1436`
- **Root Cause:**
  1. `GET /api/camera/stream` spawns an **independent `ffmpeg` H.264->MJPEG software transcode subprocess per HTTP client** (`scale=1280:720`, `-vcodec mjpeg`, `5 fps` default). Two viewers (e.g., Home Assistant + browser) spawn two full `ffmpeg` decoders/encoders simultaneously.
  2. Timelapse MP4 assembly (`web/service/timelapse.py:1289-1301`) runs `ffmpeg ... -c:v libx264 -pix_fmt yuv420p` with default `-preset medium`, **no `-threads` limit**, and a hard `timeout=120` s. On a quad-core Cortex-A53 @ 1.2 GHz, 720p `libx264 -preset medium` software encoding typically runs at ~2–5 fps — a 480-frame (4-hour print @ 30 s) timelapse can exceed `timeout=120` s and fail while saturating all 4 cores.
  3. `_write_meta()` (`timelapse.py:937-953`) reads and rewrites `.meta` JSON to the SD card on **every single snapshot frame**, and `list_snapshots()` (`timelapse.py:1030-1074,1384-1436`, polled every 15 s while the Snapshots tab is open) calls `os.stat()` on **every individual `.jpg` frame in every archived collection** (potentially thousands of `stat` calls on SD card).
- **Recommendation:** Add `-preset veryfast -threads 2` (or configurable `TIMELAPSE_FFMPEG_PRESET`/`THREADS`) and raise assembly timeout (e.g. 600 s) for SBCs; share a single fan-out MJPEG transcoder per printer across `/api/camera/stream` clients; cache per-collection frame listings for immutable archived snapshot folders instead of `os.stat()`-ing every `.jpg` every 15 s.

---

### `PERF-14` — Minor Protocol/Crypto Micro-Inefficiencies (`xor_bytes`, Per-Packet `AES.new`, `Aabb` CRC Concat Copy)
- **Severity:** `LOW` | **Confidence:** `CONFIRMED`
- **Location:** `libflagship/megajank.py:11-31,45-49`, `libflagship/pppp.py:355,362`
- **Measured Evidence:**
  - `xor_bytes()` pure-Python loop on a 273-byte MQTT frame takes `3.925 µs` (18% of `MqttMsg.parse` `22.15 µs`, 26% of `MqttMsg.pack` `15.22 µs`).
  - `aes_cbc_encrypt`/`decrypt` construct a fresh `AES.new()` per message (`7.01–7.28 µs`).
  - `Aabb.pack_with_crc` (`header[2:] + data`) allocates a temporary 32 KB bytes copy before hashing.
- **Pi 3B Impact:** Negligible at real MQTT telemetry rates (~2–10 msg/s = `<0.05%` CPU even on Pi 3B). Low priority compared to `PERF-01`–`PERF-07`.
- **Recommendation:** Only touch opportunistically (e.g., `functools.reduce(operator.xor, data, 0)` or C-extension/incremental CRC update in `Aabb`).

---

## 6. Prioritized Remediation Roadmap

| Priority | Finding(s) | Effort | Quantified Expected Impact (x86 -> Pi 3B) |
|---:|---|---|---|
| **1** | `PERF-01` (`split_chunks` O(N²)) | Trivial (~3 lines) | 50 MiB chunking: **`14.33 s` -> `0.17 ms`** (Pi 3B: **`~60 s` -> `<2 ms`**); `-100 MiB` peak RAM |
| **2** | `PERF-02` (Streaming GCode upload/metadata) | Medium (~80 lines) | 50 MiB upload peak RSS: **`400.8 MiB` (`6.89×`) -> `~60 MiB` (`<2 MiB` delta)**; eliminates Pi 3B OOM risk; metadata CPU `-99%` |
| **3** | `PERF-03` (PPPP `send`/`recv` debug guard + channel poll) | Small (~20 lines) | PPPP `send()` **`10.3×` faster**, `recv()` **`2.6×` faster**; 720p video CPU on Pi 3B: **`~100%` -> `~25–35%`** of 1 core |
| **4** | `PERF-05` (Remove dead `user_agents` + lazy `flask` in `cli/util.py`) | Trivial (~5 lines) | `import web` **`-30%`** (`-1.2 s` Pi 3B, `-3.2 MiB` RSS); CLI **`-35%`** (`-14.5 MiB` RSS) |
| **5** | `PERF-04` (mtime config cache + lazy default + `g` memoize) | Small (~40 lines) | `/api/printer/runtime-state` CPU **`-66%`**, **0 disk reads** on steady-state polls, fixes unauth 401 disk-read amplification |
| **6** | `PERF-06` & `PERF-07` (`history.py` `listdir` + indexes + prune throttle) | Medium (~50 lines) | `/api/history` **`~6×` faster** (`3.94 ms` -> `~0.6 ms`); eliminates temp B-tree sort and >100× WAL SD-card write amplification |
| **7** | `PERF-08`, `PERF-09`, `PERF-10`, `PERF-11`, `PERF-12` | Small–Medium | `ppcs_crc16` **`3.5×` faster**; zero idle stopped-service wakeups; O(1) idle console polls; pause hidden-tab polling |

---

## 7. Limitations & Methodology Notes

1. **No live printer, cloud, or `ffmpeg` runtime capture:** Per audit constraints, zero real LAN/WAN hosts, printers, or external MQTT brokers were contacted. PPPP 1,500 pkt/s video rates were measured over `127.0.0.1` loopback UDP; `POST /api/files/local` exercised the real Flask/Werkzeug multipart stack, `FileTransferService.send_file/send_bytes`, `PrintHistory.archive_upload`, `cli.util` GCode parsers, and `cli.pppp.pppp_send_file` (`split_chunks`), mocking only `reserve_session` and `cli.pppp.pppp_open`. Consequently, Pi 3B `libx264` timelapse encoding FPS (`PERF-13`) is marked `SUSPECTED`.
2. **Bytecode caching (`PYTHONDONTWRITEBYTECODE=1`):** Required to keep the audit worktree strictly read-only. In production with `.pyc` files on disk, first-party module parse times (`web`, `cli.*`, `libflagship.*`) are lower than `-X importtime` cold source-compile numbers, whereas third-party site-packages (`ua_parser_builtins.regexes`, `flask`, `Cryptodome`, `requests`) already had `.pyc` caches in the venv and reflect true runtime import costs.
3. **Separation of `tracemalloc` overhead:** Because `tracemalloc` hooks every Python allocation and significantly inflates both RSS and `splitlines()` latency on million-line files, all headline RSS (`VmHWM`/`VmRSS`) and wall-clock timings were collected in a separate **zero-`tracemalloc` clean run** (`bench_memory_clean.py`), while `tracemalloc` (`bench_memory.py` / `bench_protocol.py`) was used solely for per-line allocation attribution.
4. **Worktree integrity verified:** `git -C "$WT" status --short` and `git -C "$WT" diff --stat` returned empty after all benchmarks completed.
