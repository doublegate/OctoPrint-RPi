"""Clean ZERO-tracemalloc RSS (VmRSS/VmHWM) and wall-clock benchmark for startup, imports,
and 20MB / 50MB GCode upload pipeline (eliminating tracemalloc overhead from production figures)."""

import gc
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

SCRATCH_VP4 = Path(__file__).resolve().parent
WT = Path("<scratch>/agy-audit-wt")


def run_sub(stage: str, extra=None):
    cmd = [sys.executable, str(Path(__file__).resolve()), "--stage", stage]
    if extra:
        cmd.extend(extra)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = f"{WT}:{SCRATCH_VP4}"
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, check=True)
    for line in reversed(res.stdout.splitlines()):
        if line.strip().startswith("{"):
            return json.loads(line.strip())
    raise RuntimeError(res.stdout + res.stderr)


def stage_bare():
    from bench_helpers import read_proc_status_kb
    st = read_proc_status_kb()
    print(json.dumps({"stage": "bare", "rss_mib": round(st["VmRSS"] / 1024, 2), "hwm_mib": round(st["VmHWM"] / 1024, 2)}))


def stage_import(mod):
    from bench_helpers import read_proc_status_kb
    t0 = time.perf_counter()
    __import__(mod)
    dt = (time.perf_counter() - t0) * 1000
    st = read_proc_status_kb()
    print(json.dumps({"stage": f"import_{mod}", "import_ms": round(dt, 2), "rss_mib": round(st["VmRSS"] / 1024, 2), "hwm_mib": round(st["VmHWM"] / 1024, 2)}))


def stage_app_and_reqs():
    from bench_memory import _setup_flask_app
    from bench_helpers import read_proc_status_kb
    t0 = time.perf_counter()
    web, cfg, history, _ = _setup_flask_app(SCRATCH_VP4 / "mem_clean_app")
    dt = (time.perf_counter() - t0) * 1000
    st1 = read_proc_status_kb()
    client = web.app.test_client()
    eps = ["/", "/api/health", "/api/version", "/api/printers", "/api/history",
           "/api/filaments", "/api/printer/runtime-state", "/api/settings/filament-service", "/api/console/logs"]
    for i in range(100):
        r = client.get(eps[i % len(eps)])
        assert r.status_code == 200
    st2 = read_proc_status_kb()
    history.close()
    web.app.filaments.close()
    print(json.dumps({
        "stage": "app_init_and_100_reqs",
        "init_ms": round(dt, 2),
        "after_init_rss_mib": round(st1["VmRSS"] / 1024, 2),
        "after_init_hwm_mib": round(st1["VmHWM"] / 1024, 2),
        "after_100_reqs_rss_mib": round(st2["VmRSS"] / 1024, 2),
        "after_100_reqs_hwm_mib": round(st2["VmHWM"] / 1024, 2),
    }))


def stage_upload_clean(size_mb: float):
    from bench_memory import _setup_flask_app
    from bench_helpers import read_proc_status_kb, make_synthetic_gcode
    import cli.pppp
    import cli.util
    from libflagship.pppp import FileTransferReply
    import web.service.filetransfer as ft_mod
    from web.service.filetransfer import FileTransferService

    web, cfg, history, _ = _setup_flask_app(SCRATCH_VP4 / f"mem_clean_up_{int(size_mb)}mb")
    gcode_path = SCRATCH_VP4 / f"synthetic_{int(size_mb)}mb.gcode"
    if not gcode_path.exists():
        gcode_path.write_bytes(make_synthetic_gcode(size_mb, footer_metadata=True, include_thumbnail=True))
    actual_bytes = gcode_path.stat().st_size

    # Disable RateLimiter sleep so we measure PURE CPU + RAM of upload pipeline!
    ft = object.__new__(FileTransferService)
    ft._notifier = type("N", (), {"send": lambda *a, **k: (False, "disabled")})()
    ft._handlers_dirty = False
    ft._handlers_snapshot = ()
    ft.handlers = []
    web.app.svc.svcs["filetransfer"] = ft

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
    # Patch RateLimiter.throttle to no-op so wall time = pure CPU/disk time (not sleep)
    cli.util.RateLimiter.throttle = lambda self, chunk_size: None

    gc.collect()
    st0 = read_proc_status_kb()
    t0 = time.perf_counter()
    with open(gcode_path, "rb") as fh:
        resp = web.app.test_client().post(
            "/api/files/local",
            data={"print": "true", "file": (fh, f"clean_{int(size_mb)}mb.gcode")},
            content_type="multipart/form-data",
        )
    upload_ms = (time.perf_counter() - t0) * 1000
    assert resp.status_code == 200
    st1 = read_proc_status_kb()

    # Stage-by-stage pure CPU timing (NO tracemalloc!)
    raw = gcode_path.read_bytes()
    stages = {}
    for label, fn in [
        ("extract_layer_count", lambda: cli.util.extract_layer_count(raw)),
        ("extract_filament_info", lambda: cli.util.extract_filament_info(raw)),
        ("patch_gcode_time", lambda: cli.util.patch_gcode_time(raw)),
        ("extract_gcode_thumbnail", lambda: cli.util.extract_gcode_thumbnail(raw)),
        ("FileUploadInfo.from_data", lambda: ft_mod.FileUploadInfo.from_data(raw, "a.gcode", "u", "id", "m")),
        ("cli.util.split_chunks_32k", lambda: cli.util.split_chunks(raw, 32768)),
    ]:
        gc.collect()
        s0 = time.perf_counter()
        out = fn()
        stages[label] = round((time.perf_counter() - s0) * 1000, 2)
        del out

    history.close()
    web.app.filaments.close()

    rss0 = st0["VmRSS"] / 1024
    hwm1 = st1["VmHWM"] / 1024
    rss1 = st1["VmRSS"] / 1024
    delta = hwm1 - rss0
    payload_mib = actual_bytes / 1048576

    print(json.dumps({
        "stage": f"upload_clean_{int(size_mb)}mb",
        "payload_mib": round(payload_mib, 2),
        "pure_cpu_disk_upload_ms": round(upload_ms, 2),
        "rss_before_mib": round(rss0, 2),
        "rss_after_mib": round(rss1, 2),
        "hwm_peak_mib": round(hwm1, 2),
        "peak_rss_delta_mib": round(delta, 2),
        "ram_multiplier_hwm_delta": round(delta / payload_mib, 2),
        "stage_ms_no_tracemalloc": stages,
    }))


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--stage":
        s = sys.argv[2]
        if s == "bare":
            stage_bare()
        elif s.startswith("import:"):
            stage_import(s.split(":", 1)[1])
        elif s == "app_and_reqs":
            stage_app_and_reqs()
        elif s == "upload":
            stage_upload_clean(float(sys.argv[3]))
        return

    out = {}
    for label, s, extra in [
        ("bare", "bare", None),
        ("import_user_agents", "import:user_agents", None),
        ("import_flask", "import:flask", None),
        ("import_ankerctl", "import:ankerctl", None),
        ("import_web", "import:web", None),
        ("app_and_reqs", "app_and_reqs", None),
        ("upload_20mb_clean", "upload", ["20"]),
        ("upload_50mb_clean", "upload", ["50"]),
    ]:
        print(f"Clean stage: {label}...", flush=True)
        out[label] = run_sub(s, extra)

    p = SCRATCH_VP4 / "memory_clean_results.json"
    p.write_text(json.dumps(out, indent=2))
    print(f"Saved {p}")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
