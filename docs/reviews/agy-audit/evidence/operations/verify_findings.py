import io
import json
import logging
import os
import sqlite3
import ssl
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

WT = Path("<scratch>/agy-audit-wt")
sys.path.insert(0, str(WT))

print("=== 1. SQLite OperationalError subclass check ===")
print("issubclass(sqlite3.OperationalError, sqlite3.DatabaseError):",
      issubclass(sqlite3.OperationalError, sqlite3.DatabaseError))

print("\n=== 2. paho-mqtt version & AnkerMQTTBaseClient.login check ===")
import paho.mqtt
import paho.mqtt.client as paho_mqtt_client
print("paho.mqtt.__version__:", getattr(paho.mqtt, "__version__", "unknown"))
from libflagship.mqttapi import AnkerMQTTBaseClient
try:
    c = AnkerMQTTBaseClient.login("SN123", "user", "pass", b"\x00" * 16, verify=True)
    print("AnkerMQTTBaseClient.login(verify=True): SUCCESS", type(c._mqtt))
except Exception as e:
    print(f"AnkerMQTTBaseClient.login(verify=True): FAILED {type(e).__name__}: {e}")

print("\n=== 3. Bundled SSL cert (ssl/ankermake-mqtt.crt) OpenSSL verification flags ===")
cert_path = WT / "ssl/ankermake-mqtt.crt"
ctx = ssl.create_default_context(cafile=str(cert_path))
print("OpenSSL version:", ssl.OPENSSL_VERSION)
print("Default verify_flags:", ctx.verify_flags)
print("VERIFY_X509_STRICT in default flags:", bool(ctx.verify_flags & getattr(ssl, "VERIFY_X509_STRICT", 0)))
print("cert_store_stats:", ctx.cert_store_stats())

print("\n=== 4. ExitOnExceptionHandler + BaseConfigManager.load corrupt file test ===")
from cli.logfmt import ExitOnExceptionHandler
from cli.config import BaseConfigManager
from platformdirs import PlatformDirs

with tempfile.TemporaryDirectory() as td:
    cfg_dir = Path(td) / "cfg"
    cfg_dir.mkdir()
    bad_file = cfg_dir / "default.json"
    bad_file.write_text("{corrupt json")

    class FakeDirs:
        user_config_path = cfg_dir

    # Attach ExitOnExceptionHandler temporarily to root logger
    root_log = logging.getLogger()
    orig_handlers = root_log.handlers[:]
    orig_level = root_log.level
    h = ExitOnExceptionHandler(io.StringIO())
    root_log.handlers = [h]
    root_log.setLevel(logging.INFO)
    try:
        mgr = BaseConfigManager(FakeDirs())
        try:
            res = mgr.load("default", {"fallback": True})
            print("Returned:", res)
        except SystemExit as se:
            print(f"CRASHED with SystemExit({se.code})!")
        print("Files in cfg_dir after load():", [p.name for p in cfg_dir.iterdir()])
        print("default.json still exists (NOT renamed aside!):", bad_file.exists())
    finally:
        root_log.handlers = orig_handlers
        root_log.setLevel(orig_level)

print("\n=== 5. merge_config_preferences data loss check ===")
from cli.model import Config, Account, Printer
from cli.config import merge_config_preferences
from datetime import datetime

existing = Config(
    account=Account("tok", "us", "uid", "<email>", "US"),
    printers=[],
    upload_rate_mbps=50,
    notifications={"apprise": {"enabled": True, "server_url": "http://apprise:8000"}},
    timelapse={"enabled": True, "interval": 15, "per_printer": {"SN1": {"enabled": True}}},
    home_assistant={"enabled": True, "mqtt_host": "10.0.0.5", "mqtt_password": "secret"},
    filament_service={"allow_legacy_swap": True, "per_printer": {"SN1": {"all_metal_hotend": True}}},
    camera={"per_printer": {"SN1": {"source": "external", "external": {"stream_url": "rtsp://cam/1"}}}},
    active_printer_index=1,
)
fresh = Config(account=Account("tok2", "us", "uid", "<email>", "US"), printers=[])
merged = merge_config_preferences(existing, fresh)
print("upload_rate_mbps preserved:", merged.upload_rate_mbps == 50)
print("notifications preserved:", merged.notifications["apprise"]["enabled"] is True)
print("timelapse preserved:", merged.timelapse.get("enabled") is True, "actual:", merged.timelapse)
print("home_assistant preserved:", merged.home_assistant.get("enabled") is True, "actual:", merged.home_assistant.get("mqtt_host"))
print("filament_service.per_printer preserved:", bool(merged.filament_service.get("per_printer")))
print("camera.per_printer preserved:", bool(merged.camera.get("per_printer")))
print("active_printer_index preserved:", merged.active_printer_index == 1, "actual:", merged.active_printer_index)

print("\n=== 6. Env-var vs default.json precedence (HA addon / .env update test) ===")
saved_json = existing.to_dict()
saved_json["timelapse"]["enabled"] = False
saved_json["home_assistant"]["enabled"] = False
saved_json["home_assistant"]["mqtt_host"] = "localhost"
os.environ["TIMELAPSE_ENABLED"] = "true"
os.environ["HA_MQTT_ENABLED"] = "true"
os.environ["HA_MQTT_HOST"] = "<lan-ip>"
try:
    reloaded = Config.from_dict(saved_json)
    print("With TIMELAPSE_ENABLED=true env var, reloaded.timelapse['enabled'] =", reloaded.timelapse["enabled"])
    print("With HA_MQTT_ENABLED=true env var, reloaded.home_assistant['enabled'] =", reloaded.home_assistant["enabled"])
    print("With HA_MQTT_HOST=<lan-ip> env var, reloaded.home_assistant['mqtt_host'] =", reloaded.home_assistant["mqtt_host"])
finally:
    os.environ.pop("TIMELAPSE_ENABLED", None)
    os.environ.pop("HA_MQTT_ENABLED", None)
    os.environ.pop("HA_MQTT_HOST", None)

print("\n=== 7. Invalid env var crash tests ===")
for var, fn_name, fn in [
    ("TIMELAPSE_INTERVAL_SEC", "default_timelapse_config", lambda: __import__("cli.model", fromlist=["default_timelapse_config"]).default_timelapse_config()),
    ("HA_MQTT_PORT", "default_home_assistant_config", lambda: __import__("cli.model", fromlist=["default_home_assistant_config"]).default_home_assistant_config()),
    ("FILAMENT_MANUAL_SWAP_PREHEAT_TEMP_C", "default_filament_service_config", lambda: __import__("cli.model", fromlist=["default_filament_service_config"]).default_filament_service_config()),
]:
    os.environ[var] = ""
    try:
        fn()
        print(f"{var}='': OK")
    except Exception as e:
        print(f"{var}='': CRASH {type(e).__name__}: {e}")
    finally:
        os.environ.pop(var, None)

print("\n=== 8. Werkzeug access log ?apikey= redaction & _ConsoleLogBuffer check ===")
import web
web._configure_access_log_noise()
buf = web._get_console_log_buffer()
# Simulate root handler so _get_console_log_buffer attaches handler
root_log = logging.getLogger()
orig_handlers = root_log.handlers[:]
if not root_log.handlers:
    root_log.addHandler(logging.NullHandler())
buf = web._get_console_log_buffer()
wk_log = logging.getLogger("werkzeug")
wk_log.setLevel(logging.INFO)
test_secret = "SUPER_SECRET_API_KEY_999999"
wk_log.info('127.0.0.1 - - [28/Nov/2026 13:00:00] "GET /?apikey=%s HTTP/1.1" 302 -', test_secret)
wk_log.info('127.0.0.1 - - [28/Nov/2026 13:00:01] "GET /video?for_timelapse=1&apikey=%s HTTP/1.1" 200 -', test_secret)
snap = buf.snapshot(limit=10)
leaked_lines = [e["text"] for e in snap["entries"] if test_secret in e["text"]]
print(f"Leaked lines in _ConsoleLogBuffer (/api/console/logs): {len(leaked_lines)}")
for line in leaked_lines:
    print("  LEAKED:", line)
root_log.handlers = orig_handlers

print("\n=== 9. split_chunks & G-code pipeline memory/time benchmark (20 MB synthetic G-code) ===")
import cli.util
line_bytes = b"G1 X100.123 Y100.456 E12.34567 ; move\n"
header = b"; estimated printing time (normal mode) = 2h 30m 15s\n;LAYER_COUNT:500\n; filament_type = PLA\n; filament_vendor = Generic\nG28\n"
body_count = (20 * 1024 * 1024 - len(header)) // len(line_bytes)
raw = header + line_bytes * body_count
print(f"Synthetic G-code size: {len(raw) / (1024*1024):.2f} MB ({body_count} lines)")

tracemalloc.start()
t0 = time.perf_counter()
lc = cli.util.extract_layer_count(raw)
t1 = time.perf_counter()
fi = cli.util.extract_filament_info(raw)
t2 = time.perf_counter()
patched = cli.util.patch_gcode_time(raw)
t3 = time.perf_counter()
thumb = cli.util.extract_gcode_thumbnail(patched)
t4 = time.perf_counter()
chunks = cli.util.split_chunks(patched, 32 * 1024)
t5 = time.perf_counter()
curr, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()

print(f"extract_layer_count:     {t1-t0:.3f}s (lc={lc})")
print(f"extract_filament_info:   {t2-t1:.3f}s (fi={fi})")
print(f"patch_gcode_time:        {t3-t2:.3f}s (patched_len={len(patched)})")
print(f"extract_gcode_thumbnail: {t4-t3:.3f}s (thumb={thumb})")
print(f"split_chunks (32KB):     {t5-t4:.3f}s ({len(chunks)} chunks)")
print(f"Peak Python tracemalloc (on top of raw): {peak / (1024*1024):.1f} MB (total with raw ~{(peak+len(raw))/(1024*1024):.1f} MB)")

print("\n=== 10. PrintHistory corruption handler vs OperationalError test ===")
from web.service.history import PrintHistory
with tempfile.TemporaryDirectory() as td:
    db_file = Path(td) / "history.db"
    ph = PrintHistory(db_path=str(db_file))
    ph.record_start("important_print.gcode", task_id="t1")
    ph.record_finish("important_print.gcode", task_id="t1")
    ph.close()
    assert db_file.exists()
    print("Before readonly: DB exists, size =", db_file.stat().st_size, "bytes")
    # Make DB file read-only (0444) while directory is writable -> sqlite3 raises OperationalError on WAL/migration/write
    # Actually test what happens if sqlite3 raises OperationalError (e.g. database is locked / readonly)
    os.chmod(db_file, 0o444)
    try:
        ph2 = PrintHistory(db_path=str(db_file))
        rows = ph2.get_history()
        ph2.close()
        print("After 0444 db_file reopen: rows count =", len(rows), "(if 0, DB was WIPED & RECREATED!)")
    except Exception as e:
        print(f"After 0444 db_file reopen: raised {type(e).__name__}: {e}")
    finally:
        if db_file.exists():
            os.chmod(db_file, 0o644)
