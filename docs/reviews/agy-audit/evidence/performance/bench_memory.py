"""Task 2: Application Startup & Memory Footprint + Large GCode Upload Peak RSS.

Run in isolated subprocesses per stage to obtain clean VmRSS/VmHWM/tracemalloc readings.
"""

import gc
import io
import json
import os
import subprocess
import sys
import time
import tracemalloc
from contextlib import contextmanager
from pathlib import Path

SCRATCH_VP4 = Path(__file__).resolve().parent
WT = Path("<scratch>/agy-audit-wt")


def run_stage_subprocess(mode: str, extra_args=None):
    cmd = [sys.executable, str(Path(__file__).resolve()), "--stage", mode]
    if extra_args:
        cmd.extend(extra_args)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = f"{WT}:{SCRATCH_VP4}"
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, check=True)
    # Last non-empty line is JSON payload
    for line in reversed(res.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise RuntimeError(f"No JSON output from stage {mode}: stdout={res.stdout!r} stderr={res.stderr!r}")


def top_tracemalloc(snapshot, limit=10):
    stats = snapshot.statistics("lineno")[:limit]
    return [
        {
            "file": f"{s.traceback[0].filename}:{s.traceback[0].lineno}",
            "size_kib": round(s.size / 1024, 1),
            "count": s.count,
        }
        for s in stats
    ]


def stage_bare():
    from bench_helpers import read_proc_status_kb
    tracemalloc.start()
    cur, peak = tracemalloc.get_traced_memory()
    st = read_proc_status_kb()
    print(json.dumps({
        "stage": "bare_python",
        "rss_mib": round(st["VmRSS"] / 1024, 2),
        "hwm_mib": round(st["VmHWM"] / 1024, 2),
        "traced_cur_mib": round(cur / 1048576, 2),
        "traced_peak_mib": round(peak / 1048576, 2),
    }))


def stage_import_only(mod_name: str):
    from bench_helpers import read_proc_status_kb
    tracemalloc.start()
    t0 = time.perf_counter()
    __import__(mod_name)
    dt_ms = (time.perf_counter() - t0) * 1000
    snap = tracemalloc.take_snapshot()
    cur, peak = tracemalloc.get_traced_memory()
    st = read_proc_status_kb()
    print(json.dumps({
        "stage": f"import_{mod_name}",
        "import_ms": round(dt_ms, 2),
        "rss_mib": round(st["VmRSS"] / 1024, 2),
        "hwm_mib": round(st["VmHWM"] / 1024, 2),
        "traced_cur_mib": round(cur / 1048576, 2),
        "traced_peak_mib": round(peak / 1048576, 2),
        "top_allocs": top_tracemalloc(snap, 10),
    }))


def _setup_flask_app(cfg_dir: Path):
    import web
    from web.service.filament import FilamentStore
    from web.service.history import PrintHistory
    from bench_helpers import (
        StubMqttService,
        make_synthetic_config,
        populate_filaments,
        populate_history_db,
    )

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

    web.app.svc = StaticSvcMgr({"mqttqueue:0": mqtt_stub})
    return web, cfg, history, mqtt_stub


def stage_app_and_requests():
    from bench_helpers import read_proc_status_kb
    tracemalloc.start()
    cfg_dir = SCRATCH_VP4 / "mem_cfg_app"
    t0 = time.perf_counter()
    web, cfg, history, mqtt_stub = _setup_flask_app(cfg_dir)
    init_ms = (time.perf_counter() - t0) * 1000
    st_init = read_proc_status_kb()
    cur_init, peak_init = tracemalloc.get_traced_memory()
    snap_init = tracemalloc.take_snapshot()

    client = web.app.test_client()
    endpoints = [
        "/",
        "/api/health",
        "/api/version",
        "/api/printers",
        "/api/history",
        "/api/filaments",
        "/api/printer/runtime-state",
        "/api/settings/filament-service",
        "/api/console/logs",
    ]
    for i in range(100):
        resp = client.get(endpoints[i % len(endpoints)])
        assert resp.status_code == 200, f"{endpoints[i % len(endpoints)]} -> {resp.status_code}"

    st_req = read_proc_status_kb()
    cur_req, peak_req = tracemalloc.get_traced_memory()
    snap_req = tracemalloc.take_snapshot()

    history.close()
    web.app.filaments.close()

    print(json.dumps({
        "stage": "app_init_and_100_reqs",
        "init_ms": round(init_ms, 2),
        "after_init": {
            "rss_mib": round(st_init["VmRSS"] / 1024, 2),
            "hwm_mib": round(st_init["VmHWM"] / 1024, 2),
            "traced_cur_mib": round(cur_init / 1048576, 2),
            "traced_peak_mib": round(peak_init / 1048576, 2),
            "top_allocs": top_tracemalloc(snap_init, 8),
        },
        "after_100_reqs": {
            "rss_mib": round(st_req["VmRSS"] / 1024, 2),
            "hwm_mib": round(st_req["VmHWM"] / 1024, 2),
            "traced_cur_mib": round(cur_req / 1048576, 2),
            "traced_peak_mib": round(peak_req / 1048576, 2),
            "top_allocs": top_tracemalloc(snap_req, 8),
        },
    }))


def stage_upload_size(size_mb: float):
    """Measure RSS & tracemalloc peak during realistic POST /api/files/local upload + archive + split_chunks."""
    from bench_helpers import read_proc_status_kb, make_synthetic_gcode
    import cli.pppp
    import cli.util
    from libflagship.pppp import FileTransferReply
    from web.service.filetransfer import FileTransferService

    cfg_dir = SCRATCH_VP4 / f"mem_cfg_upload_{int(size_mb)}mb"
    web, cfg, history, mqtt_stub = _setup_flask_app(cfg_dir)

    # Pre-generate GCode payload on disk so its generation doesn't pollute upload peak RSS
    gcode_path = SCRATCH_VP4 / f"synthetic_{int(size_mb)}mb.gcode"
    if not gcode_path.exists():
        gcode_path.write_bytes(make_synthetic_gcode(size_mb, footer_metadata=True, include_thumbnail=True))
    actual_bytes = gcode_path.stat().st_size

    # Create a no-thread FileTransferService instance (skip Thread.__init__/start by using object.__new__)
    ft = object.__new__(FileTransferService)
    ft._notifier = type("N", (), {"send": lambda *a, **k: (False, "disabled")})()
    ft._handlers_dirty = False
    ft._handlers_snapshot = ()
    ft.handlers = []
    web.app.svc.svcs["filetransfer"] = ft

    # Stub reserve_session and pppp_open so ZERO network calls happen, while REAL
    # cli.pppp.pppp_send_file() runs (including cli.util.split_chunks()!)
    @contextmanager
    def fake_reserve(_idx=None):
        yield

    class FakeApi:
        def __init__(self):
            self.chunks_sent = 0
            self.bytes_sent = 0

        def send_xzyh(self, *a, **k):
            return (0, 1)

        def recv_xzyh(self, *a, **k):
            return type("R", (), {"data": b"\x00\x00\x00\x00"})()

        def aabb_request(self, data, frametype, pos=0, chan=1, check=True, timeout=None):
            self.chunks_sent += 1
            self.bytes_sent += len(data)
            return FileTransferReply.OK

        def stop(self):
            pass

    import web.service.filetransfer as ft_mod
    ft_mod.reserve_session = fake_reserve
    cli.pppp.pppp_open = lambda *a, **k: FakeApi()

    gc.collect()
    st_before = read_proc_status_kb()
    tracemalloc.start()
    tracemalloc.reset_peak()

    # Read file from disk and POST via Flask test_client (mirrors real HTTP upload)
    t0 = time.perf_counter()
    with open(gcode_path, "rb") as fh:
        resp = web.app.test_client().post(
            "/api/files/local",
            data={"print": "true", "file": (fh, f"bench_{int(size_mb)}mb.gcode")},
            content_type="multipart/form-data",
        )
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert resp.status_code == 200, f"Upload failed: {resp.status_code} {resp.get_data(as_text=True)}"

    cur_after, peak_traced = tracemalloc.get_traced_memory()
    snap = tracemalloc.take_snapshot()
    st_after = read_proc_status_kb()

    # Also measure breakdown of individual steps inside send_bytes on same payload
    gc.collect()
    raw = gcode_path.read_bytes()
    breakdown = {}

    def measure_fn(label, fn):
        gc.collect()
        tracemalloc.reset_peak()
        b_rss = read_proc_status_kb()["VmRSS"]
        s0 = time.perf_counter()
        out = fn()
        dt = (time.perf_counter() - s0) * 1000
        _, pk = tracemalloc.get_traced_memory()
        a_rss = read_proc_status_kb()["VmRSS"]
        breakdown[label] = {
            "ms": round(dt, 2),
            "traced_peak_mib": round(pk / 1048576, 2),
            "rss_delta_mib": round((a_rss - b_rss) / 1024, 2),
        }
        return out

    measure_fn("extract_layer_count", lambda: cli.util.extract_layer_count(raw))
    measure_fn("extract_filament_info", lambda: cli.util.extract_filament_info(raw))
    patched = measure_fn("patch_gcode_time", lambda: cli.util.patch_gcode_time(raw))
    measure_fn("extract_gcode_thumbnail", lambda: cli.util.extract_gcode_thumbnail(patched))
    measure_fn("FileUploadInfo.from_data", lambda: ft_mod.FileUploadInfo.from_data(patched, "a.gcode", "u", "id", "m"))
    chunks = measure_fn("cli.util.split_chunks_32k", lambda: cli.util.split_chunks(patched, 32768))
    del chunks, patched, raw
    gc.collect()

    history.close()
    web.app.filaments.close()

    rss_before_mib = st_before["VmRSS"] / 1024
    hwm_after_mib = st_after["VmHWM"] / 1024
    rss_after_mib = st_after["VmRSS"] / 1024
    peak_delta_mib = hwm_after_mib - rss_before_mib
    payload_mib = actual_bytes / 1048576

    print(json.dumps({
        "stage": f"upload_{int(size_mb)}mb",
        "payload_mib": round(payload_mib, 2),
        "upload_elapsed_ms": round(elapsed_ms, 2),
        "rss_before_mib": round(rss_before_mib, 2),
        "rss_after_mib": round(rss_after_mib, 2),
        "hwm_peak_mib": round(hwm_after_mib, 2),
        "peak_rss_delta_mib": round(peak_delta_mib, 2),
        "ram_multiplier_hwm_delta": round(peak_delta_mib / payload_mib, 2),
        "traced_peak_mib": round(peak_traced / 1048576, 2),
        "traced_multiplier": round((peak_traced / 1048576) / payload_mib, 2),
        "stage_breakdown": breakdown,
        "top_retained_allocs": top_tracemalloc(snap, 6),
    }))


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--stage":
        mode = sys.argv[2]
        if mode == "bare":
            stage_bare()
        elif mode.startswith("import:"):
            stage_import_only(mode.split(":", 1)[1])
        elif mode == "app_and_reqs":
            stage_app_and_requests()
        elif mode == "upload":
            stage_upload_size(float(sys.argv[3]))
        return

    results = {}
    for label, mode, extra in [
        ("bare", "bare", None),
        ("import_user_agents", "import:user_agents", None),
        ("import_flask", "import:flask", None),
        ("import_ankerctl", "import:ankerctl", None),
        ("import_web", "import:web", None),
        ("app_and_reqs", "app_and_reqs", None),
        ("upload_20mb", "upload", ["20"]),
        ("upload_50mb", "upload", ["50"]),
    ]:
        print(f"Running stage: {label} ...", flush=True)
        results[label] = run_stage_subprocess(mode, extra)

    out_path = SCRATCH_VP4 / "memory_results.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"\nSaved {out_path}")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
