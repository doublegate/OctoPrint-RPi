"""Task 3: Flask Endpoint Latency (300+ iters) & pyinstrument CPU Profiling."""

import gc
import io
import json
import logging
import os
import statistics
import sys
import time
from contextlib import contextmanager
from pathlib import Path

SCRATCH_VP4 = Path(__file__).resolve().parent
WT = Path("<scratch>/agy-audit-wt")
PYTOOLS = SCRATCH_VP4.parent / "pytools"
sys.path.insert(0, str(WT))
sys.path.insert(0, str(PYTOOLS))
sys.path.insert(0, str(SCRATCH_VP4))

from pyinstrument import Profiler
from bench_helpers import (
    StubMqttService,
    make_synthetic_config,
    make_synthetic_gcode,
    populate_filaments,
    populate_history_db,
)
import cli.pppp
from libflagship.pppp import FileTransferReply
import web
import web.service.filetransfer as ft_mod
from web.service.filament import FilamentStore
from web.service.filetransfer import FileTransferService
from web.service.history import PrintHistory


def percentile(sorted_vals, pct):
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    if f == c:
        return sorted_vals[f]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def summarize_ms(samples_ms):
    s = sorted(samples_ms)
    return {
        "n": len(s),
        "min_ms": round(s[0], 3),
        "median_ms": round(statistics.median(s), 3),
        "mean_ms": round(statistics.mean(s), 3),
        "p95_ms": round(percentile(s, 95), 3),
        "p99_ms": round(percentile(s, 99), 3),
        "max_ms": round(s[-1], 3),
    }


def setup_app():
    logging.getLogger().setLevel(logging.WARNING)
    cfg_dir = SCRATCH_VP4 / "flask_cfg"
    cfg = make_synthetic_config(cfg_dir, num_printers=2)

    web.app.config["config"] = cfg
    web.app.config["login"] = True
    web.app.config["printer_index"] = 0
    web.app.config["port"] = 4470
    web.app.config["host"] = "127.0.0.1"
    web.app.config["insecure"] = False
    web.app.config["video_supported"] = True
    web.app.config["unsupported_device"] = False
    web.app.config["api_key"] = None
    web.app.config["pppp_dump"] = None

    web.app.filaments = FilamentStore(db_path=str(cfg_dir / "filament.db"))
    populate_filaments(web.app.filaments, total=50)

    history = PrintHistory(db_path=str(cfg_dir / "history.db"), printer_index=0)
    populate_history_db(history, num_rows=500, with_archives=50, printer_count=2)

    mqtt_stub = StubMqttService(history=history, printer_index=0)

    # Create no-thread FileTransferService stubbing only network PPPP open/reserve
    ft = object.__new__(FileTransferService)
    ft._notifier = type("N", (), {"send": lambda *a, **k: (False, "disabled")})()
    ft._handlers_dirty = False
    ft._handlers_snapshot = ()
    ft.handlers = []

    @contextmanager
    def fake_reserve(_idx=None):
        yield

    class FakeApi:
        def send_xzyh(self, *a, **k):
            return (0, 1)

        def recv_xzyh(self, *a, **k):
            return type("R", (), {"data": b"\x00\x00\x00\x00"})()

        def aabb_request(self, data, frametype, pos=0, chan=1, check=True, timeout=None):
            return FileTransferReply.OK

        def stop(self):
            pass

    ft_mod.reserve_session = fake_reserve
    cli.pppp.pppp_open = lambda *a, **k: FakeApi()

    class StaticSvcMgr:
        def __init__(self, svcs):
            self.svcs = svcs
            self.refs = {k: 0 for k in svcs}
            self.shutting_down = False

        @contextmanager
        def borrow(self, name):
            yield self.svcs[name]

        def __contains__(self, name):
            return name in self.svcs

    web.app.svc = StaticSvcMgr({"mqttqueue:0": mqtt_stub, "filetransfer": ft})

    # Populate 2000 console log lines (full buffer capacity) for realistic /api/console/logs
    buf = web._get_console_log_buffer()
    for i in range(2000):
        buf.append(f"[*] 2026-11-28 12:00:{i % 60:02d} mqtt: telemetry tick #{i} nozzle=215 bed=60 progress=42%")

    # Instrument BaseConfigManager.load to count disk reads per request!
    orig_load = cfg.load
    load_counter = {"count": 0}

    def counting_load(name, default):
        load_counter["count"] += 1
        return orig_load(name, default)

    cfg.load = counting_load
    return cfg, history, load_counter


def main():
    cfg, history, load_counter = setup_app()
    client = web.app.test_client()

    # Pre-build 10 MB GCode bytes for POST /api/files/local
    gcode_10mb = make_synthetic_gcode(10.0, footer_metadata=True, include_thumbnail=True)

    # Define GET endpoints to benchmark (300 iters, 15 warmup)
    get_routes = [
        ("GET /", "/", 200),
        ("GET /api/health", "/api/health", 300),
        ("GET /api/version", "/api/version", 300),
        ("GET /api/printers", "/api/printers", 300),
        ("GET /api/history (default active, limit=50)", "/api/history", 300),
        ("GET /api/history?filter=all&limit=500", "/api/history?filter=all&limit=500", 200),
        ("GET /api/filaments (50 rows)", "/api/filaments", 300),
        ("GET /api/printer/runtime-state", "/api/printer/runtime-state", 300),
        ("GET /api/settings/filament-service", "/api/settings/filament-service", 300),
        ("GET /api/console/logs (2000 buf, tail 200)", "/api/console/logs", 300),
        ("GET /api/console/logs?after=1999 (idle poll)", "/api/console/logs?after=1999", 300),
    ]

    results = {}
    for label, path, iters in get_routes:
        # Warmup
        for _ in range(10):
            r = client.get(path)
            assert r.status_code == 200, f"{label} -> {r.status_code}"

        # Count config.load() calls for 1 request
        load_counter["count"] = 0
        r = client.get(path)
        cfg_loads_per_req = load_counter["count"]
        resp_bytes = len(r.get_data())

        samples = []
        for _ in range(iters):
            t0 = time.perf_counter()
            r = client.get(path)
            dt = (time.perf_counter() - t0) * 1000
            assert r.status_code == 200
            samples.append(dt)

        stats = summarize_ms(samples)
        stats["config_disk_loads_per_req"] = cfg_loads_per_req
        stats["response_bytes"] = resp_bytes
        results[label] = stats
        print(f"{label:45s} median={stats['median_ms']:6.3f}ms p95={stats['p95_ms']:6.3f}ms cfg_loads={cfg_loads_per_req} bytes={resp_bytes}", flush=True)

    # POST /api/files/local — unauthenticated 401 path (with API key set)
    web.app.config["api_key"] = "bench_secret_api_key_0123456789"
    for _ in range(10):
        r = client.post("/api/files/local")
        assert r.status_code == 401
    load_counter["count"] = 0
    r = client.post("/api/files/local")
    unauth_cfg_loads = load_counter["count"]
    samples = []
    for _ in range(300):
        t0 = time.perf_counter()
        r = client.post("/api/files/local")
        dt = (time.perf_counter() - t0) * 1000
        assert r.status_code == 401
        samples.append(dt)
    st_401 = summarize_ms(samples)
    st_401["config_disk_loads_per_req"] = unauth_cfg_loads
    st_401["response_bytes"] = len(r.get_data())
    results["POST /api/files/local (unauth 401)"] = st_401
    print(f"{'POST /api/files/local (unauth 401)':45s} median={st_401['median_ms']:6.3f}ms p95={st_401['p95_ms']:6.3f}ms cfg_loads={unauth_cfg_loads}", flush=True)

    # POST /api/files/local — authenticated 10 MB GCode upload (10 iterations)
    headers = {"X-Api-Key": "<redacted>"}
    # Warmup 1
    r = client.post(
        "/api/files/local",
        headers=headers,
        data={"print": "true", "file": (io.BytesIO(gcode_10mb), "bench_10mb.gcode")},
        content_type="multipart/form-data",
    )
    assert r.status_code == 200, f"10MB upload failed: {r.status_code} {r.get_data(as_text=True)}"

    load_counter["count"] = 0
    r = client.post(
        "/api/files/local",
        headers=headers,
        data={"print": "true", "file": (io.BytesIO(gcode_10mb), "bench_10mb.gcode")},
        content_type="multipart/form-data",
    )
    upload_cfg_loads = load_counter["count"]

    samples = []
    for _ in range(10):
        t0 = time.perf_counter()
        r = client.post(
            "/api/files/local",
            headers=headers,
            data={"print": "true", "file": (io.BytesIO(gcode_10mb), "bench_10mb.gcode")},
            content_type="multipart/form-data",
        )
        dt = (time.perf_counter() - t0) * 1000
        assert r.status_code == 200
        samples.append(dt)
    st_up = summarize_ms(samples)
    st_up["config_disk_loads_per_req"] = upload_cfg_loads
    st_up["payload_mib"] = round(len(gcode_10mb) / 1048576, 2)
    results["POST /api/files/local (auth, 10MB GCode)"] = st_up
    print(f"{'POST /api/files/local (auth, 10MB GCode)':45s} median={st_up['median_ms']:6.3f}ms p95={st_up['p95_ms']:6.3f}ms cfg_loads={upload_cfg_loads}", flush=True)

    # Reset api_key=None for clean profiling of GET routes, keep headers for upload
    web.app.config["api_key"] = None

    # Profile slowest routes with pyinstrument!
    profile_targets = [
        ("root_index", lambda: client.get("/"), 150),
        ("api_history_50", lambda: client.get("/api/history"), 200),
        ("api_history_500", lambda: client.get("/api/history?filter=all&limit=500"), 80),
        ("api_printer_runtime_state", lambda: client.get("/api/printer/runtime-state"), 250),
        ("api_settings_filament_service", lambda: client.get("/api/settings/filament-service"), 250),
        ("api_console_logs_idle", lambda: client.get("/api/console/logs?after=1999"), 300),
        ("api_files_local_10mb", lambda: client.post(
            "/api/files/local",
            data={"print": "true", "file": (io.BytesIO(gcode_10mb), "prof_10mb.gcode")},
            content_type="multipart/form-data",
        ), 3),
    ]

    profiles_dir = SCRATCH_VP4 / "profiles"
    profiles_dir.mkdir(exist_ok=True)
    for name, fn, n in profile_targets:
        p = Profiler(interval=0.0005)
        p.start()
        for _ in range(n):
            r = fn()
            assert r.status_code == 200
        p.stop()
        txt = p.output_text(unicode=False, color=False, show_all=False)
        (profiles_dir / f"{name}.txt").write_text(txt)
        print(f"Wrote pyinstrument profile: {profiles_dir / f'{name}.txt'}", flush=True)

    history.close()
    web.app.filaments.close()

    out_path = SCRATCH_VP4 / "flask_results.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"Saved {out_path}")


if __name__ == "__main__":
    main()
