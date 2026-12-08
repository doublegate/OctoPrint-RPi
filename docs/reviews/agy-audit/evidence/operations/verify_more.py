import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

WT = Path("<scratch>/agy-audit-wt")
sys.path.insert(0, str(WT))

print("=== 1. openssl verify -x509_strict on ssl/ankermake-mqtt.crt ===")
cert = str(WT / "ssl/ankermake-mqtt.crt")
r_normal = subprocess.run(["openssl", "verify", "-CAfile", cert, cert], capture_output=True, text=True)
r_strict = subprocess.run(["openssl", "verify", "-x509_strict", "-CAfile", cert, cert], capture_output=True, text=True)
print("openssl verify (normal): rc=", r_normal.returncode, r_normal.stdout.strip(), r_normal.stderr.strip())
print("openssl verify (-x509_strict, Python 3.13 default): rc=", r_strict.returncode, r_strict.stdout.strip(), r_strict.stderr.strip())

print("\n=== 2. paho-mqtt Client() DeprecationWarning check ===")
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter("always")
    from libflagship.mqttapi import AnkerMQTTBaseClient
    AnkerMQTTBaseClient.login("SN1", "u", "p", b"\x00" * 16, verify=True)
    for item in w:
        print(f"Warning ({item.category.__name__}): {item.message}")

print("\n=== 3. PrintHistory / FilamentStore OperationalError wipes VALID DB! ===")
from web.service.history import PrintHistory
from web.service.filament import FilamentStore

with tempfile.TemporaryDirectory() as td:
    # Create a valid SQLite DB in default rollback journal mode (e.g. restored from backup or older install),
    # then lock it with an exclusive transaction in another connection -> timeout triggers OperationalError: database is locked
    db_file = Path(td) / "history.db"
    ph = PrintHistory(db_path=str(db_file))
    ph.record_start("precious_print.gcode", task_id="t99")
    ph.record_finish("precious_print.gcode", task_id="t99")
    ph.close()

    # Make it readonly AND switch to DELETE journal mode first so PRAGMA journal_mode=WAL tries to write & raises OperationalError
    c = sqlite3.connect(str(db_file))
    c.execute("PRAGMA journal_mode=DELETE")
    c.close()
    os.chmod(db_file, 0o444)
    print("DB file mode:", oct(db_file.stat().st_mode & 0o777), "rows before reopen: 1")
    try:
        ph2 = PrintHistory(db_path=str(db_file))
        rows = ph2.get_history()
        ph2.close()
        print("After OperationalError on 0444 DELETE-mode DB: rows =", len(rows), "exists =", db_file.exists(), "new mode =", oct(db_file.stat().st_mode & 0o777))
    except Exception as e:
        print("Raised:", type(e).__name__, e)

    # Also test FilamentStore with locked/readonly DB
    fdb = Path(td) / "filament.db"
    fs = FilamentStore(db_path=str(fdb))
    fs.create({"name": "Custom Prusament ASA", "nozzle_temp_other_layer": 255})
    fs.close()
    c2 = sqlite3.connect(str(fdb))
    c2.execute("PRAGMA journal_mode=DELETE")
    c2.close()
    os.chmod(fdb, 0o444)
    fs2 = FilamentStore(db_path=str(fdb))
    names = [p["name"] for p in fs2.list_all()]
    fs2.close()
    print("FilamentStore after OperationalError on 0444 DB: profiles =", names, "(Custom Prusament ASA lost?:", "Custom Prusament ASA" not in names, ")")

print("\n=== 4. attempt_config_upgrade double-KeyError bug ===")
from cli.config import BaseConfigManager, attempt_config_upgrade
from cli.model import Config, Account, Printer
import cli.config as cli_config_mod

with tempfile.TemporaryDirectory() as td:
    cfg_dir = Path(td)
    # Write a legacy default.json missing a required field (e.g. wifi_mac) that triggers KeyError in Printer.from_dict
    legacy = {
        "__type__": "Config",
        "account": {"__type__": "Account", "auth_token": "tok", "region": "us", "user_id": "uid", "email": "<email>"},
        "printers": [{"__type__": "Printer", "id": "1", "sn": "SN1", "name": "M5", "model": "V8111"}],
    }
    (cfg_dir / "default.json").write_text(json.dumps(legacy))
    class FakeDirs:
        user_config_path = cfg_dir
    mgr = cli_config_mod.AnkerConfigManager(FakeDirs(), classes=(Config, Account, Printer))
    # Stub load_config_from_api so no network is touched
    orig_loader = cli_config_mod.load_config_from_api
    cli_config_mod.load_config_from_api = lambda tok, reg, ins: Config(account=Account(tok, reg, "uid", "<email>", "US"), printers=[])
    try:
        attempt_config_upgrade(mgr, "default", False)
        print("attempt_config_upgrade: SUCCEEDED")
    except Exception as e:
        print(f"attempt_config_upgrade: FAILED with {type(e).__name__}: {e}")
    finally:
        cli_config_mod.load_config_from_api = orig_loader

print("\n=== 5. FLASK_PERMANENT_SESSION_LIFETIME='' crash test ===")
from flask import Flask, session
os.environ["FLASK_PERMANENT_SESSION_LIFETIME"] = ""
try:
    tapp = Flask("test")
    tapp.config.from_prefixed_env()
    tapp.secret_key = "test-secret"
    # Mirror web/__init__.py:626
    if "FLASK_PERMANENT_SESSION_LIFETIME" not in os.environ:
        from datetime import timedelta
        tapp.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=365)
    @tapp.get("/login")
    def _l():
        session.permanent = True
        session["authenticated"] = True
        return "ok"
    with tapp.test_client() as cl:
        resp = cl.get("/login")
        print("Response status:", resp.status_code)
except Exception as e:
    print(f"CRASH with FLASK_PERMANENT_SESSION_LIFETIME='': {type(e).__name__}: {e}")
finally:
    os.environ.pop("FLASK_PERMANENT_SESSION_LIFETIME", None)

print("\n=== 6. AppriseClient RequestException key leak test ===")
import requests
from libflagship.notifications.apprise_client import AppriseClient
ac = AppriseClient({"enabled": True, "server_url": "http://127.0.0.1:1", "key": "<redacted>"})
# Don't actually connect to network — simulate requests.post raising ConnectionError as requests does
orig_post = requests.post
def fake_post(url, **kw):
    raise requests.exceptions.ConnectionError(f"HTTPConnectionPool(host='apprise.local', port=8000): Max retries exceeded with url: /notify/SECRET_APPRISE_KEY_XYZ123 (Caused by NewConnectionError(...))")
requests.post = fake_post
try:
    ok, msg = ac.test_connection()
    print("Apprise error returned:", msg)
    print("Contains SECRET_APPRISE_KEY_XYZ123?:", "SECRET_APPRISE_KEY_XYZ123" in msg)
finally:
    requests.post = orig_post

print("\n=== 7. Check camera._scrub_url_credentials against ?apikey= ===")
import web.camera
err_sample = "http://127.0.0.1:4470/video?for_timelapse=1&apikey=<redacted>: Connection refused"
scrubbed = web.camera._scrub_url_credentials(err_sample)
print("Scrubbed:", scrubbed)
print("Still contains SECRET_API_KEY_123456?:", "SECRET_API_KEY_123456" in scrubbed)
