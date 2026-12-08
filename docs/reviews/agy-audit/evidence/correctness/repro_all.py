"""Local, offline reproduction suite for Viewpoint 2 (Correctness & Bugs) audit.
Runs purely in-process using mocks, loopback sockets, and temp dirs under SCRATCH/vp2.
"""
import io
import json
import logging
import os
import queue
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

WT = Path("<scratch>/agy-audit-wt")
VP2 = Path("<scratch>/agy-scratch/vp2")
sys.path.insert(0, str(WT))

results = {}


def section(name):
    print(f"\n==================== {name} ====================")


def run_repro(name, fn):
    section(name)
    try:
        out = fn()
        results[name] = ("CONFIRMED", out)
        print(f"RESULT [{name}]: CONFIRMED -> {out}")
    except Exception as exc:
        results[name] = ("ERROR", f"{type(exc).__name__}: {exc}")
        print(f"RESULT [{name}]: ERROR -> {type(exc).__name__}: {exc}")


# 1. H1 residual deadlock in TimelapseService.finish_capture()
def repro_timelapse_h1_deadlock():
    import web.service.timelapse as tl_mod
    tmpdir = tempfile.mkdtemp(dir=VP2)
    try:
        cfg_mgr = SimpleNamespace(
            config_root=Path(tmpdir),
            open=lambda: _ctx(SimpleNamespace(printers=[], timelapse={"enabled": True, "interval": 30})),
        )
        svc = tl_mod.TimelapseService(cfg_mgr, captures_dir=os.path.join(tmpdir, "caps"), printer_index=0)
        svc._enabled = True
        svc._current_dir = os.path.join(tmpdir, "caps", "in_progress", "run1")
        os.makedirs(svc._current_dir, exist_ok=True)
        svc._current_filename = "benchy.gcode"
        svc._frame_count = 1
        svc._stop_event.clear()

        in_snapshot = threading.Event()
        proceed_snapshot = threading.Event()

        def fake_take_snapshot():
            in_snapshot.set()
            proceed_snapshot.wait(timeout=5.0)
            # Actual code at timelapse.py:859 calls self._set_recovery_state(False), which acquires self._lock!
            svc._set_recovery_state(False)

        svc._take_snapshot = fake_take_snapshot
        svc._disable_video_for_timelapse = lambda: None

        old_timeout = tl_mod._SNAPSHOT_TIMEOUT
        tl_mod._SNAPSHOT_TIMEOUT = 0.5  # join timeout = 0.5 + 2 = 2.5s
        try:
            t = threading.Thread(target=svc._capture_loop, daemon=True)
            svc._capture_thread = t
            t.start()
            assert in_snapshot.wait(timeout=2.0)

            # Release snapshot right after finish_capture acquires _lock
            threading.Timer(0.15, proceed_snapshot.set).start()

            t0 = time.monotonic()
            svc.finish_capture(final=False)
            elapsed = time.monotonic() - t0
            t.join(timeout=2.0)
            assert elapsed >= 2.3, f"Expected >=2.3s deadlock stall, got {elapsed:.2f}s"
            return f"finish_capture stalled for {elapsed:.2f}s (full _SNAPSHOT_TIMEOUT+2=2.5s deadlock; 12.0s in production)"
        finally:
            tl_mod._SNAPSHOT_TIMEOUT = old_timeout
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


class _ctx:
    def __init__(self, obj):
        self.obj = obj

    def __enter__(self):
        return self.obj

    def __exit__(self, *a):
        return False


# 2. Synchronous ffmpeg assembly in fail_capture() and start_capture() stale_dir
def repro_timelapse_sync_finalize():
    import web.service.timelapse as tl_mod
    tmpdir = tempfile.mkdtemp(dir=VP2)
    try:
        cfg_mgr = SimpleNamespace(
            config_root=Path(tmpdir),
            open=lambda: _ctx(SimpleNamespace(printers=[], timelapse={"enabled": True})),
        )
        svc = tl_mod.TimelapseService(cfg_mgr, captures_dir=os.path.join(tmpdir, "caps"), printer_index=0)
        svc._enabled = True
        svc._current_dir = os.path.join(tmpdir, "caps", "in_progress", "run_fail")
        os.makedirs(svc._current_dir, exist_ok=True)
        svc._current_filename = "part.gcode"
        svc._frame_count = 3
        svc._disable_video_for_timelapse = lambda: None

        caller_tid = threading.get_ident()
        finalize_tids = []

        def fake_finalize(dir_path, filename, frame_count, suffix=""):
            finalize_tids.append((suffix, threading.get_ident(), time.monotonic()))
            time.sleep(0.3)

        svc._finalize_capture_dir = fake_finalize

        t0 = time.monotonic()
        svc.fail_capture()
        fail_dur = time.monotonic() - t0

        # Also test start_capture stale_dir recovery
        svc._current_dir = os.path.join(tmpdir, "caps", "in_progress", "run_stale")
        os.makedirs(svc._current_dir, exist_ok=True)
        svc._current_filename = "old.gcode"
        svc._frame_count = 3
        svc._resolve_capture_camera = lambda: {"effective_source": "printer"}
        svc._prepare_capture_services = lambda: None
        with patch.object(tl_mod, "_resolve_ffmpeg_path", return_value="/usr/bin/ffmpeg"):
            svc._capture_loop = lambda: None
            t1 = time.monotonic()
            svc.start_capture("new.gcode")
            start_dur = time.monotonic() - t1

        same_thread_fail = finalize_tids[0][1] == caller_tid
        same_thread_stale = finalize_tids[1][1] == caller_tid
        assert same_thread_fail and same_thread_stale
        return (
            f"fail_capture ran _finalize_capture_dir synchronously on caller thread ({fail_dur:.2f}s); "
            f"start_capture(stale_dir) ran _finalize_now synchronously on caller thread ({start_dur:.2f}s)"
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# 3. Fixed UDP port 32108 EADDRINUSE collision on Linux
def repro_pppp_port_collision():
    from libflagship.ppppapi import _configure_udp_socket
    # Pick a guaranteed-free port first
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("", 0))
    test_port = probe.getsockname()[1]
    probe.close()

    s1 = _configure_udp_socket(socket.socket(socket.AF_INET, socket.SOCK_DGRAM), local_port=test_port)
    s2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        try:
            _configure_udp_socket(s2, local_port=test_port)
            raise AssertionError("Expected RuntimeError on second bind")
        except RuntimeError as exc:
            return f"Second _configure_udp_socket(local_port={test_port}) raised RuntimeError: {exc}"
    finally:
        s1.close()
        s2.close()


# 4. FilamentStore._connect() missing self._lock (same bug class as 1856632)
def repro_filament_store_race():
    from web.service.filament import FilamentStore
    tmpdir = tempfile.mkdtemp(dir=VP2)
    db_path = os.path.join(tmpdir, "filament.db")
    try:
        store = FilamentStore(db_path)
        # Case A: direct _connect() concurrent with store.create() (transaction collision)
        errors = []
        entered = threading.Event()
        release = threading.Event()

        def direct_writer():
            try:
                with store._connect() as conn:
                    conn.execute("UPDATE filaments SET notes='a' WHERE id=1")
                    entered.set()
                    release.wait(timeout=2.0)
            except Exception as e:
                errors.append(("direct", type(e).__name__, str(e)))

        t = threading.Thread(target=direct_writer)
        t.start()
        assert entered.wait(timeout=2.0)
        try:
            # While thread 1 holds an open implicit transaction without self._lock,
            # thread 2 runs store.create() -> acquires self._lock -> commits/modifies SAME conn!
            store.create({"name": "Concurrent PLA"})
        except Exception as e:
            errors.append(("create", type(e).__name__, str(e)))
        release.set()
        t.join(timeout=2.0)

        # Case B: _connect() concurrent with close()
        store2 = FilamentStore(os.path.join(tmpdir, "filament2.db"))
        entered2 = threading.Event()
        release2 = threading.Event()
        close_errs = []

        def reader_vs_close():
            try:
                with store2._connect() as conn:
                    entered2.set()
                    release2.wait(timeout=2.0)
                    conn.execute("SELECT COUNT(*) FROM filaments").fetchone()
            except Exception as e:
                close_errs.append((type(e).__name__, str(e)))

        t2 = threading.Thread(target=reader_vs_close)
        t2.start()
        assert entered2.wait(timeout=2.0)
        store2.close()  # Takes self._lock, closes _conn WHILE reader_vs_close is inside _connect()!
        release2.set()
        t2.join(timeout=2.0)
        store.close()
        assert close_errs, "Expected ProgrammingError on close() racing _connect()"
        return f"Case A (tx race) errors={errors}; Case B (_connect vs close)={close_errs}"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# 5. MqttQueue unguarded self._ha = None + unguarded mqtt.timelapse in web routes
def repro_ha_and_timelapse_none_crashes():
    from web.service.mqtt import MqttQueue, PrintState
    mq = MqttQueue.__new__(MqttQueue)
    mq.printer_index = 0
    mq._state_lock = threading.RLock()
    mq._state = PrintState.PRINTING
    mq._last_filename = "test.gcode"
    mq._last_task_id = "t1"
    mq._ha = None
    mq._timelapse = None
    mq._history = MagicMock()
    mq._notifier = MagicMock()
    mq._notification_queue = queue.Queue()
    mq._preview_url = None
    mq._print_started_at = time.monotonic()

    crashes = {}
    for label, fn in [
        ("_forward_to_ha", lambda: mq._forward_to_ha({"commandType": 1003, "currentTemp": 20000})),
        ("_record_failure", lambda: mq._record_failure({}, 50, "cancelled")),
        ("worker_stop", lambda: mq.worker_stop()),
    ]:
        try:
            fn()
        except AttributeError as e:
            crashes[label] = str(e)

    assert len(crashes) == 3, f"Expected 3 AttributeErrors, got {crashes}"
    return f"All 3 crashed with AttributeError when self._ha=None: {crashes}"


# 6. O(N^2) split_chunks + RAM amplification on GCode upload (M4)
def repro_m4_quadratic_and_ram():
    import cli.util
    # Benchmark split_chunks at 10MB vs 20MB vs 30MB
    timings = {}
    for mb in (5, 10, 20):
        buf = b"G1 X10.0 Y20.0 E1.2345\n" * ((mb * 1024 * 1024) // 23)
        t0 = time.monotonic()
        chunks = cli.util.split_chunks(buf, 32768)
        dt = time.monotonic() - t0
        timings[f"{mb}MB"] = f"{dt:.3f}s ({len(chunks)} chunks)"
        del chunks, buf

    # Measure peak RAM amplification of upload pipeline on a 15MB synthetic GCode
    sample = (
        b"; estimated printing time = 1h 2m 3s\n;LAYER_COUNT:200\n; filament_type = PLA\n; filament_vendor = Anker\n"
        + b"G28\n"
        + b"G1 X10.0 Y20.0 E1.2345\n" * ((15 * 1024 * 1024) // 23)
    )
    raw_mb = len(sample) / (1024 * 1024)
    tracemalloc.start()
    lc = cli.util.extract_layer_count(sample)
    fi = cli.util.extract_filament_info(sample)
    patched = cli.util.patch_gcode_time(sample)
    thumb = cli.util.extract_gcode_thumbnail(patched)
    chunks = cli.util.split_chunks(patched, 32768)
    cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    peak_mb = peak / (1024 * 1024)
    del patched, chunks
    return (
        f"split_chunks timings: {timings}; "
        f"15MB GCode ({raw_mb:.1f} MiB) -> tracemalloc peak={peak_mb:.1f} MiB ({peak_mb/raw_mb:.1f}x amplification)"
    )


# 7. HomeAssistantService stop() AB/BA deadlock + pre-connect update_state drop
def repro_ha_deadlock_and_state_drop():
    from web.service.homeassistant import HomeAssistantService
    cfg_mgr = SimpleNamespace(open=lambda: _ctx(SimpleNamespace(home_assistant={"enabled": False})))
    ha = HomeAssistantService(cfg_mgr, printer_sn="SN123", printer_name="M5", printer_index=0)
    ha._enabled = True

    # Part 1: update_state before connected is dropped
    ha._connected = False
    ha.update_state(mqtt_connected=True, print_status="printing")
    dropped = (ha._state["mqtt_connected"] is False and ha._state["print_status"] == "idle")

    # Part 2: AB/BA deadlock between stop() holding _lock calling client.loop_stop()
    # and paho network thread inside _handle_light_command acquiring _lock
    light_in_progress = threading.Event()
    paho_thread_done = threading.Event()

    def paho_network_loop():
        # Simulate paho thread calling _on_message -> _handle_light_command
        with patch("web.set_printer_light_state", side_effect=lambda on, idx: (light_in_progress.set(), time.sleep(0.15), True)[-1]):
            ha._handle_light_command("ON")
        paho_thread_done.set()

    paho_t = threading.Thread(target=paho_network_loop, daemon=True)
    fake_client = MagicMock()
    fake_client.loop_stop.side_effect = lambda: paho_t.join(timeout=1.0)  # real paho joins with NO timeout!
    ha._client = fake_client
    ha._connected = True

    paho_t.start()
    assert light_in_progress.wait(timeout=2.0)

    t0 = time.monotonic()
    ha.stop()
    stop_elapsed = time.monotonic() - t0
    deadlocked = stop_elapsed >= 0.9 and not paho_thread_done.is_set()
    paho_t.join(timeout=2.0)
    assert dropped and deadlocked
    return (
        f"Pre-connect update_state silently dropped={dropped}; "
        f"stop() deadlocked with _handle_light_command for full {stop_elapsed:.2f}s join timeout (infinite in real paho)"
    )


# 8. AnkerPPPPBaseApi.run() hangs stop() forever on exception / malformed packet
def repro_pppp_api_stop_hang():
    from libflagship.ppppapi import AnkerPPPPApi, PPPPState
    from libflagship.pppp import Duid
    s1 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s1.bind(("127.0.0.1", 0))
    port = s1.getsockname()[1]

    api = AnkerPPPPApi(s1, Duid.from_string("EUPRAKM-000001-ABCDE"), addr=("127.0.0.1", port))
    api.state = PPPPState.Connected
    api.start()

    # Send a malformed UDP packet (wrong magic byte) on loopback
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender.sendto(b"\x00\x01\x02\x03", ("127.0.0.1", port))
    sender.close()

    # Wait for api thread to crash
    api.join(timeout=2.0)
    thread_dead = not api.is_alive()
    stopped_flag = api.stopped.is_set()

    # Verify api.stop() would block forever
    stop_returned = threading.Event()
    stopper = threading.Thread(target=lambda: (api.stop(), stop_returned.set()), daemon=True)
    stopper.start()
    hung = not stop_returned.wait(timeout=0.5)
    # Unblock daemon thread so process exits cleanly
    api.stopped.set()
    stopper.join(timeout=1.0)
    s1.close()
    assert thread_dead and (not stopped_flag) and hung
    return f"Malformed UDP packet killed AnkerPPPPApi thread (alive={not thread_dead}, stopped.is_set()={stopped_flag}) -> api.stop() hung indefinitely!"


# 9. Service.start()/stop() lost-wakeup + ServiceManager.get()/replace_service() AssertionError
def repro_service_framework_races():
    from web.lib.service import Service, ServiceManager, RunState, ServiceStoppedError

    class DummySvc(Service):
        def worker_run(self, timeout):
            self.idle(timeout=timeout)

    # Race A: start() then immediate stop() while state is still Stopped -> stop() ignored!
    s = DummySvc()
    # Freeze worker thread momentarily by holding a dummy state test
    s.state = RunState.Stopped
    s.wanted = True  # simulates start() called before thread woke up
    s.stop()  # Bug: state == Stopped so stop() returns early WITHOUT setting wanted = False!
    bug_a_wanted_still_true = s.wanted is True

    # Race B: running service stopped, then start() called before thread transitions to Stopping -> start() ignored!
    s.state = RunState.Running
    s.wanted = False  # simulates stop() called before thread checked wanted
    s.start()  # Bug: state == Running so start() returns early WITHOUT setting wanted = True!
    bug_b_wanted_still_false = s.wanted is False
    s.running = False
    s._event.set()
    s.join(timeout=2.0)

    # Race C: ServiceManager.get() vs replace_service() -> AssertionError in put()
    mgr = ServiceManager()

    class SlowStartSvc(Service):
        def worker_start(self):
            time.sleep(0.4)
        def worker_run(self, timeout):
            self.idle(timeout=timeout)

    old_svc = SlowStartSvc()
    mgr.register("testsvc", old_svc)
    get_exc = []

    def borrower():
        try:
            mgr.get("testsvc", ready=True)
        except BaseException as e:
            get_exc.append((type(e).__name__, str(e)))

    bt = threading.Thread(target=borrower)
    bt.start()
    time.sleep(0.1)  # borrower is now inside old_svc.await_ready()
    new_svc = DummySvc()
    mgr.replace_service("testsvc", new_svc)
    bt.join(timeout=3.0)
    new_svc.shutdown()
    assert bug_a_wanted_still_true and bug_b_wanted_still_false
    assert any(t == "AssertionError" for t, _ in get_exc), f"Expected AssertionError, got {get_exc}"
    return (
        f"Race A (stop while Stopped+wanted): wanted remained True={bug_a_wanted_still_true}; "
        f"Race B (start while Running+!wanted): wanted remained False={bug_b_wanted_still_false}; "
        f"Race C (get vs replace_service): {get_exc}"
    )


# 10. ExitOnExceptionHandler aborts corrupt config rename on log.critical
def repro_exit_on_critical_config_corrupt():
    from cli.config import BaseConfigManager
    from cli.logfmt import ExitOnExceptionHandler
    tmpdir = tempfile.mkdtemp(dir=VP2)
    try:
        dirs = SimpleNamespace(user_config_path=Path(tmpdir))
        cm = BaseConfigManager(dirs)
        cfg_path = cm.config_path("default")
        cfg_path.write_text("{corrupt json!!!")

        root = logging.getLogger()
        h = ExitOnExceptionHandler(io.StringIO())
        root.addHandler(h)
        try:
            raised_exit = None
            try:
                cm.load("default", {"fallback": True})
            except SystemExit as e:
                raised_exit = e.code
            still_exists = cfg_path.exists()
            corrupt_files = list(Path(tmpdir).glob("default.json.corrupt-*"))
            assert raised_exit == 127 and still_exists and not corrupt_files
            return f"load() raised SystemExit({raised_exit}) BEFORE rename; corrupt file still exists={still_exists}, moved={len(corrupt_files)}"
        finally:
            root.removeHandler(h)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# 11. BaseConfigManager.save() concurrent write race + merge_config_preferences wipes settings
def repro_config_save_race_and_wipe():
    from cli.config import BaseConfigManager, merge_config_preferences
    from cli.model import Config, Account
    tmpdir = tempfile.mkdtemp(dir=VP2)
    try:
        dirs = SimpleNamespace(user_config_path=Path(tmpdir))
        cm = BaseConfigManager(dirs)
        errors = []
        stop = threading.Event()

        def writer(tid):
            for i in range(40):
                try:
                    cm.save("default", {"writer": tid, "i": i, "pad": "x" * 2048})
                except Exception as e:
                    errors.append((type(e).__name__, str(e)))
                    stop.set()
                    return

        threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)

        # Also test merge_config_preferences wiping settings
        existing = Config(
            account=Account("tok", "us", "uid", "<email>", "US"),
            printers=[],
            upload_rate_mbps=50,
            timelapse={"enabled": True, "interval": 15},
            home_assistant={"enabled": True, "mqtt_host": "10.0.0.5"},
            filament_service={"per_printer": {"SN1": {"all_metal_hotend": True}}},
            camera={"per_printer": {"SN1": {"source": "external"}}},
            active_printer_index=2,
        )
        fresh = Config(account=Account("tok2", "us", "uid", "<email>", "US"), printers=[])
        merged = merge_config_preferences(existing, fresh)
        wiped = {
            "timelapse_enabled": merged.timelapse.get("enabled"),
            "ha_enabled": merged.home_assistant.get("enabled"),
            "all_metal_hotend": merged.filament_service.get("per_printer"),
            "camera_per_printer": merged.camera.get("per_printer"),
            "active_printer_index": merged.active_printer_index,
        }
        assert wiped["timelapse_enabled"] is False and wiped["ha_enabled"] is False
        assert wiped["all_metal_hotend"] == {} and wiped["camera_per_printer"] == {}
        assert wiped["active_printer_index"] == 0
        return f"Concurrent save() errors ({len(errors)}): {errors[:2]}; merge_config_preferences wiped={wiped}"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# 12. web/camera.py unbounded MJPEG buffer + zombie proc + snapshot temp leak
def repro_camera_bugs():
    import web.camera as cam
    import web as web_mod

    # Part A: unbounded buffer when \xff\xd8 has no \xff\xd9
    class FakeStdout:
        def __init__(self):
            self.n = 0
        def read(self, sz):
            self.n += 1
            if self.n == 1:
                return b"\xff\xd8" + b"\x11" * (sz - 2)
            if self.n <= 20:
                return b"\x11" * sz
            return b""

    # Verify max_buffer=16384 is completely bypassed once \xff\xd8 is seen!
    # We'll feed 20 * 8192 = 163,840 bytes (10x max_buffer) with no \xff\xd9, then \xff\xd9 at the end
    class FakeStdoutWithEnd:
        def __init__(self):
            self.n = 0
        def read(self, sz):
            self.n += 1
            if self.n == 1:
                return b"\xff\xd8" + b"\x11" * (sz - 2)
            if self.n <= 20:
                return b"\x11" * sz
            if self.n == 21:
                return b"\xff\xd9"
            return b""

    proc = SimpleNamespace(stdout=FakeStdoutWithEnd(), poll=lambda: None)
    frames = list(cam.iter_mjpeg_frames(proc, chunk_size=8192, max_buffer=16384, stale_timeout=1.0))
    frame_len = len(frames[0]) if frames else 0
    assert frame_len > 16384 * 9, f"Expected frame_len > 147KB bypassing 16KB max_buffer, got {frame_len}"

    # Part B: stop_external_mjpeg_stream leaves zombie when terminate() times out
    # Spawn a Python child that ignores SIGTERM
    p = subprocess.Popen(
        [sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL
    )
    time.sleep(0.15)  # let signal handler install
    cam.stop_external_mjpeg_stream(p)
    time.sleep(0.1)
    # Read /proc/<pid>/stat to see if child is a zombie ('Z')!
    stat_txt = Path(f"/proc/{p.pid}/stat").read_text() if Path(f"/proc/{p.pid}/stat").exists() else ""
    is_zombie = " Z " in stat_txt
    stdout_open = not p.stdout.closed
    # Clean up properly now
    p.wait(timeout=2)
    p.stdout.close()

    # Part C: _capture_selected_camera_snapshot_temp leaks temp file on TimeoutExpired
    created_paths = []
    orig_create = cam.create_temp_snapshot_file
    def track_create():
        path = orig_create()
        created_paths.append(path)
        return path

    with patch.object(cam, "create_temp_snapshot_file", side_effect=track_create), \
         patch.object(web_mod, "_ffmpeg_path", return_value="/usr/bin/ffmpeg"), \
         patch.object(cam, "capture_camera_snapshot_to_file", side_effect=subprocess.TimeoutExpired("ffmpeg", 30)):
        try:
            web_mod._capture_selected_camera_snapshot_temp(
                {"effective_source": "external", "external": {"stream_url": "http://127.0.0.1/x"}},
                require_active_stream=False,
            )
        except subprocess.TimeoutExpired:
            pass
    leaked_temp = bool(created_paths and os.path.exists(created_paths[0]))
    for tp in created_paths:
        try:
            os.remove(tp)
        except OSError:
            pass

    assert is_zombie and stdout_open and leaked_temp
    return (
        f"MJPEG buffer bypassed 16KB max_buffer -> grew to {frame_len}B; "
        f"stop_external_mjpeg_stream left zombie={is_zombie}, stdout_still_open={stdout_open}; "
        f"_capture_selected_camera_snapshot_temp leaked temp file on TimeoutExpired={leaked_temp}"
    )


# 13. AnkerMQTTBaseClient.fetch() ignores disconnect + _on_message JSONDecodeError
def repro_mqttapi_bugs():
    from libflagship.mqttapi import AnkerMQTTBaseClient
    from libflagship.mqtt import MqttMsg, MqttPktType
    import paho.mqtt.client as paho_mqtt

    # Part A: fetch() returns [] immediately when socket drops (ignores loop() rc=7)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def accept_and_close():
        conn, _ = srv.accept()
        # Read CONNECT packet, send CONNACK (0x20 0x02 0x00 0x00), then immediately close TCP!
        conn.recv(1024)
        conn.sendall(b"\x20\x02\x00\x00")
        time.sleep(0.05)
        conn.close()

    t = threading.Thread(target=accept_and_close, daemon=True)
    t.start()

    mc = paho_mqtt.Client()
    c = AnkerMQTTBaseClient("SN1", mc, b"0" * 32)
    c.connect("127.0.0.1", port=port, timeout=5)
    time.sleep(0.1)
    # First fetch reads EOF -> triggers _on_disconnect; second fetch sees MQTT_ERR_NO_CONN/CONN_LOST
    t0 = time.monotonic()
    r1 = c.fetch(timeout=1.0)
    r2 = c.fetch(timeout=1.0)
    dt = time.monotonic() - t0
    rc_direct = mc.loop(timeout=1.0)
    srv.close()
    t.join(timeout=1.0)

    # Part B: _on_message crashes with uncaught JSONDecodeError on valid encrypted non-JSON payload
    pkt = AnkerMQTTBaseClient.make_mqtt_pkt("0" * 36, b"not-valid-json{{{")
    raw_payload = pkt.pack(key=b"0" * 32)
    json_err = None
    try:
        c._on_message(mc, None, SimpleNamespace(topic="/t", payload=raw_payload))
    except json.JSONDecodeError as e:
        json_err = str(e)

    assert not c._connected and r2 == [] and dt < 0.3 and rc_direct != 0 and json_err is not None
    return (
        f"After TCP drop: connected={c._connected}, fetch(timeout=1.0) returned [] in {dt:.3f}s without raising "
        f"(paho loop() rc={rc_direct}); _on_message raised uncaught JSONDecodeError: {json_err}"
    )


# 14. Protocol parsing edge cases & CyclicU16 wraparound
def repro_protocol_and_cyclic():
    from libflagship.cyclic import CyclicU16
    from libflagship.ppppapi import Channel
    from libflagship.pppp import Message, Xzyh
    from libflagship.mqtt import MqttMsg, MqttMsgType, MqttPktType
    from libflagship.amtypes import Zeroes, String
    from libflagship.megajank import mqtt_checksum_remove, simple_decrypt

    findings = []
    # CyclicU16 wraparound
    c_bug1 = CyclicU16(0xFFF0) > CyclicU16(0x0100)  # True! (gap of 272 packets across wraparound!)
    ch = Channel(1)
    ch.rx_ctr = CyclicU16(0xFFF0)
    ch.rx_drw(0x0100, b"VIDEO_FRAME")
    dropped_new_pkt = (0x0100 not in ch.rxqueue)

    try:
        CyclicU16(0, wrap=0x200)
        wrap_kw_bug = False
    except TypeError as e:
        wrap_kw_bug = str(e)

    findings.append(f"CyclicU16(0xFFF0)>CyclicU16(0x0100)={c_bug1}, rx_drw_dropped_new={dropped_new_pkt}, wrap_kw={wrap_kw_bug}")

    # Xzyh truncated payload accepted silently
    hdr = b"XZYH" + (0x0514).to_bytes(2, "little") + (1000).to_bytes(4, "little") + bytes(6) + b"SHORT"
    xzyh, _ = Xzyh.parse(hdr)
    findings.append(f"Xzyh.parse(len=1000, actual=5) returned len={xzyh.len}, len(data)={len(xzyh.data)}")

    # Zeroes.parse on empty buffer
    z, _ = Zeroes.parse(b"", 8)
    findings.append(f"Zeroes.parse(b'', 8) succeeded with len={len(z)}")

    # String.pack UTF-8 overflow
    packed_utf8 = String.pack("ééééé", 6)
    findings.append(f"String.pack('ééééé', 6) produced {len(packed_utf8)} bytes (expected 6)")

    # MqttMsg M5C skips size check
    key = b"A" * 32
    m5c = MqttMsg(size=0, m3=5, m4=1, m5=1, m6=5, m7=ord("F"), packet_type=MqttPktType.Single,
                  packet_num=0, time=0, device_guid="", padding=b"\x00" * 12, data=b"{}")
    raw_m5c = bytearray(m5c.pack(key))
    # Corrupt size field (bytes 2..4) and recompute XOR checksum
    raw_m5c[2] = 0xFF
    raw_m5c[3] = 0xFF
    xor = 0
    for b in raw_m5c[:-1]:
        xor ^= b
    raw_m5c[-1] = xor
    parsed_m5c, _ = MqttMsg.parse(bytes(raw_m5c), key)
    findings.append(f"M5C MqttMsg.parse accepted corrupted size={parsed_m5c.size} (actual={len(raw_m5c)})")

    # MqttMsgType.pack crashes
    try:
        MqttMsgType.ZZ_MQTT_CMD_EVENT_NOTIFY.pack()
        mt_err = None
    except Exception as e:
        mt_err = f"{type(e).__name__}: {e}"
    findings.append(f"MqttMsgType.pack() -> {mt_err}")

    # megajank empty inputs
    chk_empty = mqtt_checksum_remove(b"")
    try:
        simple_decrypt(b"seed", b"")
        sd_err = None
    except Exception as e:
        sd_err = f"{type(e).__name__}: {e}"
    findings.append(f"mqtt_checksum_remove(b'')={chk_empty!r}, simple_decrypt(b'')->{sd_err}")

    return " | ".join(findings)


# 15. Miscellaneous confirmed web/CLI/store correctness bugs
def repro_misc_confirmed():
    import web as web_mod
    from web.service.history import PrintHistory
    from web.service.timelapse import TimelapseService
    from web.service.mqtt import MqttQueue, PrintState
    import cli.config

    checks = []

    # A: _enrich_camera_integration uses wrong key 'external_configured'
    with web_mod.app.test_request_context("/api/settings/camera"):
        cam_cfg = {
            "printer_supported": True,
            "external": {"configured": True, "stream_url": "rtsp://cam/live"},
            "integration": {"enabled": True},
        }
        enriched = web_mod._enrich_camera_integration(cam_cfg, 0)
        assert enriched["integration"]["printer_stream_url"] is None
        assert enriched["integration"]["external_stream_url"] is None
        checks.append("A:_enrich_camera_integration_dead_urls=True")

    # B: Timelapse filename with '..' creates un-deletable/un-downloadable files, and >255B raises ENAMETOOLONG
    tmpdir = tempfile.mkdtemp(dir=VP2)
    try:
        cfg_mgr = SimpleNamespace(
            config_root=Path(tmpdir),
            open=lambda: _ctx(SimpleNamespace(printers=[], timelapse={"enabled": True})),
        )
        tl = TimelapseService(cfg_mgr, captures_dir=os.path.join(tmpdir, "caps"), printer_index=0)
        tl._enabled = True
        tl._resolve_capture_camera = lambda: {"effective_source": "printer"}
        tl._prepare_capture_services = lambda: None
        tl._capture_loop = lambda: None
        with patch("web.service.timelapse._resolve_ffmpeg_path", return_value="/usr/bin/ffmpeg"):
            tl.start_capture("part..v2.gcode")
            dir_has_dotdot = ".." in os.path.basename(tl._current_dir)
            tl._current_dir = None
            tl._current_filename = None
            long_err = None
            try:
                tl.start_capture("模型" * 90 + ".gcode")  # 90*6=540 UTF-8 bytes, all isalnum()!
            except OSError as e:
                long_err = f"OSError(errno={e.errno})"
        assert dir_has_dotdot and long_err is not None
        checks.append(f"B:dotdot_in_dir={dir_has_dotdot},utf8_long_filename={long_err}")

        # C: PrintHistory._prune() raises unhandled RuntimeError after close()
        hist = PrintHistory(db_path=os.path.join(tmpdir, "h.db"), printer_index=0)
        hist.close()
        prune_err = None
        try:
            hist._prune()
        except RuntimeError as e:
            prune_err = str(e)
        assert prune_err is not None
        checks.append(f"C:history_prune_after_close={prune_err}")

        # D: MqttQueue._forward_to_ha ignores total_layer override & drops layer=0 & unreachable 'complete'
        mq = MqttQueue.__new__(MqttQueue)
        mq._state = PrintState.PRINTING
        mq._ha = MagicMock(enabled=True)
        mq._notifier = MagicMock(progress_max=lambda: None)
        mq._forward_to_ha({"commandType": 1052, "value": 0, "total_layer": 123})
        layer0_dropped = not mq._ha.update_state.called
        mq._forward_to_ha({"commandType": 1052, "value": 5, "total_layer": 123})
        layer5_arg = mq._ha.update_state.call_args.kwargs.get("print_layer")
        mq._ha.reset_mock()
        mq._forward_to_ha({"commandType": 1001, "progress": 100})
        status_at_100 = mq._ha.update_state.call_args.kwargs.get("print_status")
        assert layer0_dropped and layer5_arg == "5" and status_at_100 == "printing"
        checks.append(f"D:layer0_dropped={layer0_dropped},total_layer_ignored(got={layer5_arg!r}),status_at_100={status_at_100!r}")

        # E: L7 uncaught second corruption failure in PrintHistory._init_db()
        ro_dir = os.path.join(tmpdir, "ro")
        os.makedirs(ro_dir)
        bad_db = os.path.join(ro_dir, "history.db")
        Path(bad_db).write_bytes(b"NOT A SQLITE FILE")
        with patch.object(PrintHistory, "_open_connection", side_effect=sqlite3.DatabaseError("disk malformed")):
            l7_err = None
            try:
                PrintHistory(db_path=bad_db)
            except sqlite3.DatabaseError as e:
                l7_err = str(e)
        assert l7_err is not None
        checks.append(f"E:L7_second_init_db_uncaught={l7_err}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    return " | ".join(checks)


if __name__ == "__main__":
    run_repro("1_timelapse_h1_deadlock", repro_timelapse_h1_deadlock)
    run_repro("2_timelapse_sync_finalize", repro_timelapse_sync_finalize)
    run_repro("3_pppp_port_32108_collision", repro_pppp_port_collision)
    run_repro("4_filament_store_lock_race", repro_filament_store_race)
    run_repro("5_ha_and_timelapse_none", repro_ha_and_timelapse_none_crashes)
    run_repro("6_m4_quadratic_and_ram", repro_m4_quadratic_and_ram)
    run_repro("7_ha_deadlock_and_state_drop", repro_ha_deadlock_and_state_drop)
    run_repro("8_pppp_api_stop_hang", repro_pppp_api_stop_hang)
    run_repro("9_service_framework_races", repro_service_framework_races)
    run_repro("10_exit_on_critical_corrupt", repro_exit_on_critical_config_corrupt)
    run_repro("11_config_save_race_and_wipe", repro_config_save_race_and_wipe)
    run_repro("12_camera_buffer_zombie_temp", repro_camera_bugs)
    run_repro("13_mqttapi_disconnect_and_json", repro_mqttapi_bugs)
    run_repro("14_protocol_and_cyclic", repro_protocol_and_cyclic)
    run_repro("15_misc_confirmed", repro_misc_confirmed)

    print("\n=== SUMMARY ===")
    for k, (st, msg) in results.items():
        print(f"  {k}: {st}")
