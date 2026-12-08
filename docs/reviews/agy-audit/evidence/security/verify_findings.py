import io
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import web
from cli.model import Account, Config, Printer
from web.service.filament import FilamentStore

TEST_KEY = "test-audit-key-0123456789abcdef"

class DummyConfigMgr:
    def __init__(self, cfg, root):
        self._cfg = cfg
        self.config_root = Path(root)

    @contextmanager
    def open(self):
        yield self._cfg

    @contextmanager
    def modify(self):
        yield self._cfg

    def config_path(self, name):
        return self.config_root / f"{name}.json"

class DummyHistory:
    def get_history(self, **kw): return []
    def get_count(self, **kw): return 0
    def has_active_entry(self, **kw): return False
    def get_entry(self, eid): return None
    def get_thumbnail_path(self, eid): return None
    def get_archive_path(self, eid): return None

class DummyTimelapse:
    enabled = True
    def __init__(self, root):
        self._captures_dir = str(Path(root) / "captures")
        os.makedirs(self._captures_dir, exist_ok=True)
    def list_videos(self): return []
    def list_snapshots(self): return []
    def get_video_path(self, fn): return None
    def get_snapshot_path(self, cid, fn): return None
    def delete_video(self, fn): return False
    def delete_snapshot_collection(self, cid): return False
    def delete_snapshot(self, cid, fn): return False
    def get_runtime_state(self): return {"enabled": True, "capturing": False}

class DummyMqtt:
    is_printing = False
    has_pending_print_start = False
    is_preparing_print = False
    nozzle_temp = 25
    def __init__(self, root):
        self.history = DummyHistory()
        self.timelapse = DummyTimelapse(root)
        self.ha = None
    def get_state(self): return {"print": {"print_state": "idle"}}
    def get_z_offset_state(self): return {"available": True, "steps": 0, "mm": 0.0, "seq": 1}
    def get_cached_stored_file_preview_url(self, p): return None
    def get_stored_file_preview_url(self, p, allow_probe=True): return None
    def reset_reconnect_backoff(self): pass
    def set_debug_logging(self, b): pass
    def simulate_event(self, t, p): pass
    def send_gcode(self, g): pass
    def send_home(self, a): pass
    def send_print_control(self, v): pass
    def send_auto_leveling(self): pass
    def start_stored_file(self, p): return False

class DummySvcMgr:
    def __init__(self, mqtt):
        self._mqtt = mqtt
        self.svcs = {"mqttqueue:0": mqtt}
        self.refs = {"mqttqueue:0": 0}
    @contextmanager
    def borrow(self, name):
        if name.startswith("mqttqueue"):
            yield self._mqtt
        else:
            yield None
    def restart_all(self, await_ready=False): pass

with tempfile.TemporaryDirectory() as td:
    cfg = Config(
        account=Account(
            auth_token="SYNTHETIC_TOKEN_1234567890",
            region="us",
            user_id="SYNTHETIC_USERID_1234567890",
            email="<email>",
            country="US",
        ),
        printers=[
            Printer(
                id="SYNTHETIC_PRINTER_ID",
                sn="V8111SYNTHETIC01",
                name="AuditM5",
                model="V8111",
                create_time=datetime(2025, 1, 1),
                update_time=datetime(2025, 1, 1),
                mqtt_key=b"\x00" * 16,
                wifi_mac="AABBCCDDEEFF",
                ip_addr="192.0.2.50",
                api_hosts=["api.example.invalid"],
                p2p_hosts=["p2p.example.invalid"],
                p2p_duid="EUPRAKM-SYNTHETIC-DUID",
                p2p_key="SYNTHETIC_P2P_KEY",
            )
        ],
    )
    web.app.config["config"] = DummyConfigMgr(cfg, td)
    web.app.config["login"] = True
    web.app.config["printer_index"] = 0
    web.app.config["api_key"] = TEST_KEY
    web.app.config["unsupported_device"] = False
    web.app.config["video_supported"] = True
    web.app.filaments = FilamentStore(":memory:")
    web.app.svc = DummySvcMgr(DummyMqtt(td))
    # Monkeypatch _probe_printer_storage_files so we NEVER touch network!
    orig_probe = web._probe_printer_storage_files
    web._probe_printer_storage_files = lambda **kw: (
        {"source_value": 1, "reply_count": 1, "files": [{"name": "secret_model.gcode", "path": "/usr/data/local/model/secret_model.gcode", "timestamp": 1700000000}]},
        None,
    )
    web._record_printer_alert(printer_index=0, printer_name="AuditM5", alert_type="test", title="TestAlert", message="Secret alert body")

    client = web.app.test_client()

    print("=== 1. UNAUTHENTICATED PROBE OF ALL NON-WS ROUTES ===")
    unauth_allowed = []
    unauth_blocked = []
    for rule in sorted(web.app.url_map.iter_rules(), key=lambda r: r.rule):
        if getattr(rule, "websocket", False) or rule.endpoint == "static":
            continue
        path = rule.rule
        path = path.replace("<int:entry_id>", "1").replace("<int:profile_id>", "1")
        path = path.replace("<collection_id>", "col1").replace("<filename>", "test.log").replace("<name>", "firmware")
        methods = sorted(m for m in rule.methods if m not in ("HEAD", "OPTIONS"))
        for m in methods:
            resp = client.open(path, method=m)
            rec = (rule.rule, m, resp.status_code)
            if resp.status_code == 401:
                unauth_blocked.append(rec)
            else:
                unauth_allowed.append(rec)
    print(f"Blocked (401): {len(unauth_blocked)}")
    print(f"NOT 401 ({len(unauth_allowed)}):")
    for r in unauth_allowed:
        print(f"  {r[1]:6s} {r[0]:45s} -> HTTP {r[2]}")

    print("\n=== 2. CHECK GET / UNAUTHENTICATED HTML LEAKS ===")
    r_root = client.get("/")
    body = r_root.get_data(as_text=True)
    leaks = {
        "email": "<email>" in body,
        "printer_sn": "V8111SYNTHETIC01" in body,
        "printer_ip": "192.0.2.50" in body,
        "wifi_mac": "AA:BB:CC:DD:EE:FF" in body,
        "p2p_duid": "EUPRAKM-SYNTHETIC-DUID" in body,
        "partial_user_id": "SYNTHETIC_..." in body or "SYNTHETIC_" in body,
        "api_host": "api.example.invalid" in body,
        "ankerctl_root": str(os.path.realpath(web.ROOT_DIR)) in body,
    }
    print("GET / status:", r_root.status_code, "Leaks found:", leaks)

    print("\n=== 3. CHECK GET /api/files/printer & /api/printer/alerts UNAUTHED ===")
    r_files = client.get("/api/files/printer")
    print("GET /api/files/printer:", r_files.status_code, r_files.get_json())
    r_alerts = client.get("/api/printer/alerts")
    print("GET /api/printer/alerts:", r_alerts.status_code, r_alerts.get_json())

    print("\n=== 4. CHECK CADDY-EXEMPT /api/version?apikey= SESSION MINTING & ORACLE ===")
    c2 = web.app.test_client()
    r_v_bad = c2.get("/api/version?apikey=wrong")
    r_v_ok = c2.get(f"/api/version?apikey={TEST_KEY}")
    print("GET /api/version?apikey=wrong ->", r_v_bad.status_code, "Set-Cookie:", r_v_bad.headers.get("Set-Cookie"))
    print("GET /api/version?apikey=VALID ->", r_v_ok.status_code, "Set-Cookie present:", bool(r_v_ok.headers.get("Set-Cookie")), "Secure flag:", "Secure" in (r_v_ok.headers.get("Set-Cookie") or ""))
    # Confirm minted cookie works on protected endpoint!
    r_after = c2.get("/api/printers")
    print("Subsequent GET /api/printers with minted cookie ->", r_after.status_code)

    print("\n=== 5. CHECK SESSION_COOKIE_SECURE ENV PARSING ===")
    from flask import Flask
    for env_name, env_val in [("SESSION_COOKIE_SECURE", "True"), ("FLASK_SESSION_COOKIE_SECURE", "true"), ("FLASK_SESSION_COOKIE_SECURE", "True")]:
        old = os.environ.get(env_name)
        os.environ[env_name] = env_val
        tapp = Flask("t")
        try:
            tapp.config.from_prefixed_env()
            val = tapp.config.get("SESSION_COOKIE_SECURE")
        except Exception as exc:
            val = f"ERROR: {exc}"
        finally:
            if old is None: os.environ.pop(env_name, None)
            else: os.environ[env_name] = old
        print(f"  {env_name}={env_val} -> SESSION_COOKIE_SECURE={val!r}")

    print("\n=== 6. CHECK _safe_same_site_redirect_target ===")
    for p in ["/", "//evil.example", "///evil.example", "/\\evil.example", "/%09/evil.example", "/@evil.example", "/foo?bar=1"]:
        print(f"  {p!r} -> {web._safe_same_site_redirect_target(p)!r}")

    print("\n=== 7. CHECK _block_unsupported_device / _require_printer_for_control ORDERING ===")
    web.app.config["unsupported_device"] = True
    r_unsup = client.post("/api/printer/gcode", json={"gcode": "M115"})
    print("Unauth POST /api/printer/gcode when unsupported_device=True ->", r_unsup.status_code, r_unsup.get_json())
    web.app.config["unsupported_device"] = False
    web.app.config["login"] = False
    r_nolog = client.post("/api/printer/gcode", json={"gcode": "M115"})
    print("Unauth POST /api/printer/gcode when login=False ->", r_nolog.status_code, r_nolog.get_json())
    web.app.config["login"] = True

    print("\n=== 8. CHECK FILAMENTSTORE UNSANITIZED/UNVALIDATED FIELDS ===")
    fs = FilamentStore(":memory:")
    rec = fs.create({
        "name": "TestPLA",
        "color": 'red" onmouseover="x()',
        "filament_diameter": "<img src=x onerror=y()>",
        "notes": "<" + "a"*1005 + ">",
    })
    print("Stored color:", repr(rec["color"]))
    print("Stored filament_diameter:", repr(rec["filament_diameter"]))
    print("Stored notes len (>1000 char tag bypass):", len(rec["notes"]), "starts with <:", rec["notes"].startswith("<"))

    print("\n=== 9. CHECK WINDOWS .BAT LAUNCHER INJECTION ===")
    bat = web._build_windows_launcher_bat(r"C:\ankerctl & whoami")
    for idx, line in enumerate(bat.splitlines(), 1):
        if "ANKERCTL_DIR" in line:
            print(f"  bat line {idx}: {line}")

    print("\n=== 10. CHECK GCODE UNSAFE-WHILE-PRINTING GUARD BYPASSES ===")
    for g in ["G28", "G00 X10", "G01 X10", "G1X10", "N10 G28", "M112", "M502", "M420 S0", "M420 S0.0"]:
        print(f"  {g:12s} -> blocked={web._gcode_unsafe_while_printing(g)}")

    print("\n=== 11. CHECK TIMELAPSE OUTPUT_DIR VALIDATION ===")
    res_tl = web.timelapse_settings.update_timelapse_settings(cfg, 0, {"output_dir": "/etc"})
    print("  timelapse output_dir='/etc' accepted ->", res_tl["output_dir"])

    print("\n=== 12. CHECK POST /api/files/local WITH SESSION COOKIE ONLY + CROSS-ORIGIN HEADER ===")
    # Use c2 which has the session cookie from step 4 (no X-Api-Key!)
    r_csrf = c2.post(
        "/api/files/local",
        headers={"Origin": "https://<pi-host>.<tailnet>.ts.net"},
        data={"print": "false"},
        content_type="multipart/form-data",
    )
    print("  POST /api/files/local with session cookie + cross-origin Origin (no file) ->", r_csrf.status_code, "(400 means auth PASSED!)")

    print("\n=== 13. CHECK GET /api/settings/camera LEAKS PLAINTEXT API KEY ===")
    r_cam = c2.get("/api/settings/camera")
    cam_json = r_cam.get_json()
    print("  GET /api/settings/camera status:", r_cam.status_code, "api_key in stream_url:", TEST_KEY in (cam_json.get("camera", {}).get("integration", {}).get("stream_url") or ""))

    web._probe_printer_storage_files = orig_probe
