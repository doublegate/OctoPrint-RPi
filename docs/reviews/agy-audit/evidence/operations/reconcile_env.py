import re
from pathlib import Path

WT = Path("<scratch>/agy-audit-wt")
OUT = Path("<scratch>/agy-scratch/vp6")

# Master list of all env vars referenced in code (manually verified + AST + Apprise + Click + Flask)
CODE_ENV_VARS = {
    # Server / Flask
    "FLASK_HOST": ("ankerctl.py:797; web/__init__.py:4502; homeassistant.py:553,587; timelapse.py:820", "127.0.0.1 (Dockerfile CMD overrides to 0.0.0.0)"),
    "FLASK_PORT": ("ankerctl.py:798; web/__init__.py:4505; homeassistant.py:556,590; timelapse.py:823", "4470"),
    "FLASK_SECRET_KEY": ("web/__init__.py:288,5775", "auto-generated & persisted in flask_secret.key"),
    "FLASK_PERMANENT_SESSION_LIFETIME": ("web/__init__.py:288,626", "31536000 (365 days); empty string crashes Flask!"),
    "FLASK_* (arbitrary Flask config)": ("web/__init__.py:288 (from_prefixed_env)", "any Flask config key e.g. FLASK_SESSION_COOKIE_SECURE"),
    "PRINTER_INDEX": ("ankerctl.py:89; web/__init__.py:5791", "0 (locks UI printer selector when set)"),
    "UPLOAD_MAX_MB": ("web/__init__.py:555", "512"),
    "UPLOAD_MAX_FORM_MEMORY_KB": ("web/__init__.py:556", "512"),
    "UPLOAD_MAX_FORM_PARTS": ("web/__init__.py:557", "20"),
    "UPLOAD_RATE_MBPS": ("cli/util.py:171,182; web/__init__.py:2936", "10 (choices: 5,10,25,50,100)"),
    # Security & TLS
    "ANKERCTL_API_KEY": ("cli/config.py:143; web/service/homeassistant.py:601", "unset (auth disabled)"),
    "ANKERCTL_MQTT_CA_CERT": ("ankerctl.py:82,108; cli/model.py:11,104", "unset (bundled ssl/ankermake-mqtt.crt)"),
    # Feature flags / Logging
    "ANKERCTL_DEV_MODE": ("web/__init__.py:5833,5839", "false (only 'true' matches!)"),
    "ANKERCTL_LOG_DIR": ("ankerctl.py:111; web/__init__.py:670", "/logs if /logs exists, else None"),
    "ANKERCTL_CONSOLE_BUFFER_LINES": ("web/__init__.py:570", "2000 (min 100)"),
    "ANKERCTL_PRINTER_ALERT_BUFFER_SIZE": ("web/__init__.py:594", "100 (min 10)"),
    # Print History
    "PRINT_HISTORY_RETENTION_DAYS": ("web/service/history.py:61", "90"),
    "PRINT_HISTORY_MAX_ENTRIES": ("web/service/history.py:62", "500"),
    # Timelapse
    "TIMELAPSE_ENABLED": ("cli/model.py:54", "false"),
    "TIMELAPSE_INTERVAL_SEC": ("cli/model.py:55", "30"),
    "TIMELAPSE_MAX_VIDEOS": ("cli/model.py:56", "10"),
    "TIMELAPSE_SAVE_PERSISTENT": ("cli/model.py:57", "true"),
    "TIMELAPSE_CAPTURES_DIR": ("cli/model.py:58; web/service/timelapse.py:51", "<config_root>/captures (doc says /captures!)"),
    "TIMELAPSE_LIGHT": ("cli/model.py:62", "None"),
    "TIMELAPSE_CAMERA_SOURCE": ("cli/model.py:63", "follow"),
    # Home Assistant
    "HA_MQTT_ENABLED": ("cli/model.py:69", "false"),
    "HA_MQTT_HOST": ("cli/model.py:70", "localhost"),
    "HA_MQTT_PORT": ("cli/model.py:71", "1883"),
    "HA_MQTT_USER": ("cli/model.py:72", '""'),
    "HA_MQTT_PASSWORD": ("cli/model.py:73", '""'),
    "HA_MQTT_DISCOVERY_PREFIX": ("cli/model.py:74", "homeassistant"),
    "HA_MQTT_TOPIC_PREFIX": ("web/service/homeassistant.py:113", "ankerctl"),
    "HA_BASE_URL": ("cli/model.py:76; web/service/homeassistant.py:141", '""'),
    "HA_TOKEN": ("cli/model.py:77; web/service/homeassistant.py:142", '""'),
    # Apprise
    "APPRISE_ENABLED": ("libflagship/notifications/apprise_client.py:105", "false"),
    "APPRISE_SERVER_URL": ("libflagship/notifications/apprise_client.py:109", '""'),
    "APPRISE_KEY": ("libflagship/notifications/apprise_client.py:113", '""'),
    "APPRISE_TAG": ("libflagship/notifications/apprise_client.py:117", '""'),
    "APPRISE_EVENT_PRINT_STARTED": ("libflagship/notifications/events.py:24; apprise_client.py:122", "true"),
    "APPRISE_EVENT_PRINT_FINISHED": ("libflagship/notifications/events.py:25; apprise_client.py:122", "true"),
    "APPRISE_EVENT_PRINT_FAILED": ("libflagship/notifications/events.py:26; apprise_client.py:122", "true"),
    "APPRISE_EVENT_GCODE_UPLOADED": ("libflagship/notifications/events.py:27; apprise_client.py:122", "true"),
    "APPRISE_EVENT_PRINT_PROGRESS": ("libflagship/notifications/events.py:28; apprise_client.py:122", "true"),
    "APPRISE_PROGRESS_INTERVAL": ("libflagship/notifications/apprise_client.py:126", "25"),
    "APPRISE_PROGRESS_INCLUDE_IMAGE": ("libflagship/notifications/apprise_client.py:130", "false"),
    "APPRISE_SNAPSHOT_QUALITY": ("libflagship/notifications/apprise_client.py:134", "hd (sd NOT supported in web/notifications.py!)"),
    "APPRISE_SNAPSHOT_FALLBACK": ("libflagship/notifications/apprise_client.py:138", "true"),
    "APPRISE_SNAPSHOT_LIGHT": ("libflagship/notifications/apprise_client.py:142", "false"),
    "APPRISE_PROGRESS_MAX": ("libflagship/notifications/apprise_client.py:147", "unset/0"),
    # Filament Service
    "FILAMENT_ALLOW_LEGACY_SWAP": ("cli/model.py:83", "false"),
    "FILAMENT_MANUAL_SWAP_PREHEAT_TEMP_C": ("cli/model.py:84", "180"),
    "FILAMENT_QUICK_MOVE_LENGTH_MM": ("cli/model.py:85", "40"),
    "FILAMENT_SWAP_PRIME_LENGTH_MM": ("cli/model.py:86", "10"),
    "FILAMENT_SWAP_UNLOAD_LENGTH_MM": ("cli/model.py:87", "40"),
    "FILAMENT_SWAP_LOAD_LENGTH_MM": ("cli/model.py:88", "120"),
    "FILAMENT_SWAP_HOME_PAUSE_S": ("cli/model.py:89; web/__init__.py:1136", "70"),
    "FILAMENT_SWAP_HOME_SETTLE_S": ("cli/model.py:91; web/__init__.py:1138", "70 (legacy alias)"),
    "FILAMENT_SWAP_HOME_READY_TEMP_C": ("web/__init__.py:1135", "180"),
    "FILAMENT_SWAP_COOLDOWN_DELAY_S": ("web/__init__.py:1140", "0.75"),
    "FILAMENT_SWAP_MOTION_SETTLE_S": ("web/__init__.py:1141", "1.0"),
    "FILAMENT_SWAP_PARK_MIN_TRAVEL_MM": ("web/__init__.py:1142", "250.0"),
    "FILAMENT_SERVICE_TARGET_ACK_TIMEOUT_S": ("web/__init__.py:1144", "3.0"),
    "FILAMENT_SERVICE_TEMP_MAX_AGE_S": ("web/__init__.py:1148", "15.0"),
    # OS-specific
    "LOCALAPPDATA": ("web/__init__.py:345 (Windows ffmpeg WinGet lookup)", "OS env"),
}

docs = {
    ".env.example": (WT / ".env.example").read_text(),
    "configuration.md": (WT / "docs/agents/configuration.md").read_text(),
    "README.md": (WT / "README.md").read_text(),
    "hassio-run.sh": (WT / "hassio-addon/run.sh").read_text(),
}

# Also check if any doc has env vars NOT in CODE_ENV_VARS
doc_only = set()
env_var_pat = re.compile(r"\b((?:ANKERCTL|FLASK|PRINTER|UPLOAD|PRINT_HISTORY|TIMELAPSE|HA_MQTT|HA_BASE|HA_TOKEN|APPRISE|FILAMENT)[A-Z0-9_]*)\b")
for dname, txt in docs.items():
    for m in env_var_pat.finditer(txt):
        v = m.group(1)
        if v not in CODE_ENV_VARS and not v.endswith("_"):
            doc_only.add((v, dname))

print("=== Documented/Referenced but NOT in CODE_ENV_VARS ===")
for v, d in sorted(doc_only):
    print(f"  {v} (in {d})")

print("\n=== Coverage Matrix ===")
rows = []
for v in sorted(CODE_ENV_VARS):
    if " " in v or v == "LOCALAPPDATA":
        continue
    presence = {d: ("Y" if re.search(rf"\b{re.escape(v)}\b", txt) else "-") for d, txt in docs.items()}
    rows.append((v, presence[".env.example"], presence["configuration.md"], presence["README.md"], presence["hassio-run.sh"]))
    print(f"{v:40s} | .env:{presence['.env.example']} | cfg.md:{presence['configuration.md']} | README:{presence['README.md']} | HA:{presence['hassio-run.sh']}")

print(f"\nTotal real code env vars (excl. LOCALAPPDATA & FLASK_*): {len(rows)}")
missing_env_example = [r[0] for r in rows if r[1] == "-"]
missing_cfg_md = [r[0] for r in rows if r[2] == "-"]
print(f"Missing from .env.example ({len(missing_env_example)}): {missing_env_example}")
print(f"Missing from docs/agents/configuration.md ({len(missing_cfg_md)}): {missing_cfg_md}")
