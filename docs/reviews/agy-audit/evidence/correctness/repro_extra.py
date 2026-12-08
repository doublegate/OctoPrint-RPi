"""Follow-up local reproductions for VP2 findings."""
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

WT = Path("<scratch>/agy-audit-wt")
VP2 = Path("<scratch>/agy-scratch/vp2")
sys.path.insert(0, str(WT))


def test_udp_reuseaddr_steal():
    from libflagship.ppppapi import _configure_udp_socket
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("", 0))
    port = probe.getsockname()[1]
    probe.close()

    # Socket 1: simulates PPPPService[0] streaming from Printer 0
    s1 = _configure_udp_socket(socket.socket(socket.AF_INET, socket.SOCK_DGRAM), local_port=port)
    s1.settimeout(0.2)
    # Socket 2: simulates PPPPService[1] or probe_pppp() or lan_search() binding same local_port=32108
    s2 = _configure_udp_socket(socket.socket(socket.AF_INET, socket.SOCK_DGRAM), local_port=port)
    s2.settimeout(0.2)

    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for i in range(10):
        sender.sendto(f"PRINTER0_PKT_{i}".encode(), ("127.0.0.1", port))
    sender.close()

    s1_got, s2_got = [], []
    for _ in range(10):
        try:
            s1_got.append(s1.recvfrom(1024)[0])
        except TimeoutError:
            break
    for _ in range(10):
        try:
            s2_got.append(s2.recvfrom(1024)[0])
        except TimeoutError:
            break
    s1.close()
    s2.close()
    print(f"[UDP_STEAL] Both bound local_port={port} with SO_REUSEADDR=1 -> s1 (first/Printer0) received {len(s1_got)}/10 pkts, s2 (second/Printer1) stole {len(s2_got)}/10 pkts!")


def test_servicemanager_replace_assertion():
    from web.lib.service import Service, ServiceManager

    class SlowReadyFastStop(Service):
        def worker_start(self):
            # Fails first attempt so service stays in Starting/holdoff; when stop() is called,
            # Starting -> Stopped happens immediately (no 0.4s work), while await_ready() sleeps up to 0.4s.
            raise RuntimeError("not ready yet")
        def worker_run(self, timeout):
            self.idle(timeout=timeout)

    class Dummy(Service):
        def worker_run(self, timeout):
            self.idle(timeout=timeout)

    mgr = ServiceManager()
    old = SlowReadyFastStop()
    mgr.register("svc", old)
    exc_box = []

    def borrower():
        try:
            mgr.get("svc", ready=True)
        except BaseException as e:
            exc_box.append((type(e).__name__, str(e)))

    bt = threading.Thread(target=borrower)
    bt.start()
    time.sleep(0.08)  # borrower is inside old._ready_event.wait(timeout=0.4); old is in Starting holdoff
    new = Dummy()
    mgr.replace_service("svc", new)  # old stops quickly; mgr.refs["svc"] reset to 0 BEFORE bt wakes from wait(0.4)!
    bt.join(timeout=2.0)
    new.shutdown()
    print(f"[SVC_REPLACE_RACE] borrower got: {exc_box}, mgr.refs={mgr.refs}")


def test_filament_tx_interleave():
    from web.service.filament import FilamentStore
    tmpdir = tempfile.mkdtemp(dir=VP2)
    try:
        store = FilamentStore(os.path.join(tmpdir, "f.db"))
        # Thread 1 opens _connect() (no self._lock!), creates a profile, then raises -> rollback()
        # Concurrently Thread 2 runs store.create() -> commits BOTH Thread 1's uncommitted write AND its own!
        t1_ready = threading.Event()
        t2_done = threading.Event()

        def t1_aborted_tx():
            try:
                with store._connect() as conn:
                    conn.execute("INSERT INTO filaments (name) VALUES (?)", ("SHOULD_HAVE_ROLLED_BACK",))
                    t1_ready.set()
                    t2_done.wait(timeout=2.0)
                    raise ValueError("abort t1!")
            except ValueError:
                pass

        t1 = threading.Thread(target=t1_aborted_tx)
        t1.start()
        assert t1_ready.wait(timeout=2.0)
        store.create({"name": "Legit PLA"})
        t2_done.set()
        t1.join(timeout=2.0)

        names = [p["name"] for p in store.list_all()]
        leaked_rollback = "SHOULD_HAVE_ROLLED_BACK" in names
        store.close()
        print(f"[FILAMENT_TX_CORRUPT] Aborted thread's row permanently committed by concurrent create(): {leaked_rollback} (names={names})")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_swap_confirm_double_spawn_and_no_cooldown():
    import web as web_mod
    # Test 1: _run_legacy_swap_unload on TimeoutError does NOT send cooldown M104 S0
    sent_gcodes = []
    fake_mqtt = SimpleNamespace(
        is_printing=False,
        nozzle_temp=100,
        nozzle_temp_updated_at=time.time(),
        nozzle_temp_target=220,
        request_status=lambda: None,
        send_gcode=lambda g: sent_gcodes.append(g),
    )

    class _B:
        def __enter__(self):
            return fake_mqtt
        def __exit__(self, *a):
            return False

    state = {
        "token": "tok1",
        "created_at": int(time.time()),
        "printer_index": 0,
        "mode": "legacy",
        "phase": "homing",
        "unload_profile_id": 1,
        "unload_profile_name": "PLA",
        "load_profile_id": 1,
        "load_profile_name": "PLA",
        "unload_temp_c": 220,
        "load_temp_c": 220,
        "prime_length_mm": 10.0,
        "unload_length_mm": 40.0,
        "load_length_mm": 120.0,
        "manual_swap_preheat_temp_c": 180,
    }
    web_mod.app.filament_swap_state = {0: dict(state)}
    web_mod.app.filament_swap_threads = {}
    with patch.object(web_mod, "borrow_mqtt", return_value=_B()), \
         patch.object(web_mod, "_wait_for_filament_service_nozzle", side_effect=TimeoutError("heating timeout")):
        web_mod._run_legacy_swap_unload("tok1")
    after_state = web_mod._filament_swap_state_get("tok1", printer_index=0)
    cooldown_sent = any("M104 S0" in g for g in sent_gcodes)
    print(f"[SWAP_NO_COOLDOWN] After TimeoutError during heating: phase={after_state['phase']}, sent_gcodes={sent_gcodes}, cooldown_M104_S0_sent={cooldown_sent}")

    # Test 2: Confirm TOCTOU double-spawn
    barrier = threading.Barrier(2)
    started_threads = []
    web_mod.app.filament_swap_state = {0: {**state, "token": "tok2", "phase": "await_manual_swap"}}
    web_mod.app.filament_swap_threads = {}
    web_mod.app.config["login"] = True
    web_mod.app.config["api_key"] = None
    web_mod.app.config["printer_index"] = 0
    web_mod.app.config["unsupported_device"] = False

    orig_get = web_mod._filament_swap_state_get
    def sync_get(*a, **kw):
        res = orig_get(*a, **kw)
        if res and res.get("phase") == "await_manual_swap":
            try:
                barrier.wait(timeout=1.0)
            except threading.BrokenBarrierError:
                pass
        return res

    with patch.object(web_mod, "_filament_swap_state_get", side_effect=sync_get), \
         patch.object(web_mod, "borrow_mqtt", return_value=_B()), \
         patch.object(web_mod, "_filament_swap_start_background", side_effect=lambda fn, tok, pi: started_threads.append((fn.__name__, tok, pi))):
        resps = []
        def call_confirm():
            with web_mod.app.test_client() as tc:
                r = tc.post("/api/filaments/service/swap/confirm", json={"token": "tok2"})
                resps.append(r.status_code)
        t1 = threading.Thread(target=call_confirm)
        t2 = threading.Thread(target=call_confirm)
        t1.start(); t2.start()
        t1.join(timeout=3.0); t2.join(timeout=3.0)
    print(f"[SWAP_DOUBLE_CONFIRM] Concurrent confirm status codes={resps}, spawned_threads={len(started_threads)} ({started_threads})")


def test_ws_ctrl_and_cli_bugs():
    import web as web_mod
    import ankerctl
    from click.testing import CliRunner

    # A: /ws/ctrl crashes with TypeError on JSON primitive "123"
    class FakeSock:
        def __init__(self):
            self.sent = []
            self.msgs = ["123"]
        def send(self, m):
            self.sent.append(m)
        def receive(self):
            return self.msgs.pop(0) if self.msgs else None

    web_mod.app.config["login"] = True
    web_mod.app.config["api_key"] = None
    web_mod.app.config["printer_index"] = 0
    web_mod.app.config["unsupported_device"] = False
    with web_mod.app.test_request_context("/ws/ctrl"):
        fs = FakeSock()
        try:
            web_mod.ctrl(fs)
            ws_err = None
        except TypeError as e:
            ws_err = f"TypeError: {e}"
    print(f"[WS_CTRL_PRIMITIVE] Sending JSON '123' to /ws/ctrl raised: {ws_err}")

    # B: ankerctl.py config login UnboundLocalError on non-captcha APIError
    runner = CliRunner()
    with patch("cli.config.fetch_config_by_login", side_effect=ankerctl.libflagship.httpapi.APIError("bad credentials", json={"code": 10001})):
        res = runner.invoke(ankerctl.main, ["config", "login", "US", "<email>", "pw"])
        print(f"[CLI_LOGIN_UNBOUND] exit_code={res.exit_code}, exc={type(res.exception).__name__}: {res.exception}")

    # C: ankerctl.py config decode with no file on Linux -> AttributeError
    with patch("ankerctl._find_login_file", return_value=None):
        res2 = runner.invoke(ankerctl.main, ["config", "decode"])
        print(f"[CLI_DECODE_NONE] exit_code={res2.exit_code}, exc={type(res2.exception).__name__}: {res2.exception}")


def test_timelapse_sort_and_pppp_fd_leak():
    from web.service.timelapse import TimelapseService
    tmpdir = tempfile.mkdtemp(dir=VP2)
    try:
        caps = os.path.join(tmpdir, "caps")
        os.makedirs(caps)
        cfg_mgr = SimpleNamespace(
            config_root=Path(tmpdir),
            open=lambda: SimpleNamespace(__enter__=lambda s: SimpleNamespace(printers=[], timelapse={"enabled": True}), __exit__=lambda s, *a: False),
        )
        tl = TimelapseService(cfg_mgr, captures_dir=caps, printer_index=0)
        # Create an OLDER file starting with 'z' and a NEWER file starting with 'a'
        old_f = os.path.join(caps, "printer_index_0_zebra.gcode_20260101_000000.mp4")
        new_f = os.path.join(caps, "printer_index_0_apple.gcode_20261128_120000.mp4")
        Path(old_f).write_bytes(b"old")
        Path(new_f).write_bytes(b"new")
        os.utime(old_f, (1700000000, 1700000000))
        os.utime(new_f, (1795000000, 1795000000))
        vids = [v["filename"] for v in tl.list_videos()]
        print(f"[TIMELAPSE_SORT] Expected newest first (apple), got: {vids}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    # Check PPPPService.worker_start() socket leak on failed connect
    import web.service.pppp as pppp_mod
    from libflagship.ppppapi import AnkerPPPPAsyncApi, PPPPState
    from libflagship.pppp import Duid
    created_socks = []
    orig_open_lan = AnkerPPPPAsyncApi.open_lan

    @classmethod
    def tracking_open_lan(cls, duid, host):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        created_socks.append(s)
        return cls(s, duid, addr=("127.0.0.1", 1))

    svc = pppp_mod.PPPPService.__new__(pppp_mod.PPPPService)
    svc.printer_index = 0
    svc._log_repeat_state = {}
    svc._connected_since = None
    svc._connect_failure_count = 0
    fake_printer = SimpleNamespace(name="M5", p2p_duid="EUPRAKM-000001-ABCDE", ip_addr="127.0.0.1")
    fake_cfg = SimpleNamespace(printers=[fake_printer])
    fake_cfg_mgr = SimpleNamespace(open=lambda: SimpleNamespace(__enter__=lambda s: fake_cfg, __exit__=lambda s, *a: False))
    import web as web_mod
    web_mod.app.config["config"] = fake_cfg_mgr
    web_mod.app.config["pppp_dump"] = None

    with patch.object(AnkerPPPPAsyncApi, "open_lan", tracking_open_lan), \
         patch("cli.pppp.pppp_resolve_printer_ip", return_value="127.0.0.1"), \
         patch.object(AnkerPPPPAsyncApi, "connect_lan_search"), \
         patch.object(AnkerPPPPAsyncApi, "recv", side_effect=ConnectionResetError):
        try:
            svc.worker_start()
        except Exception as e:
            pass
    # Note: api is only kept alive by created_socks here, check if worker_start closed s explicitly:
    sock_still_open = (created_socks[0].fileno() != -1)
    created_socks[0].close()
    print(f"[PPPP_SOCK_LEAK] After ConnectionResetError in worker_start(), api.sock.fileno() != -1 (never closed): {sock_still_open}")


if __name__ == "__main__":
    test_udp_reuseaddr_steal()
    test_servicemanager_replace_assertion()
    test_filament_tx_interleave()
    test_swap_confirm_double_spawn_and_no_cooldown()
    test_ws_ctrl_and_cli_bugs()
    test_timelapse_sort_and_pppp_fd_leak()
