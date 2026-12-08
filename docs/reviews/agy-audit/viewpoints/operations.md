# Viewpoint 6 Audit Report: Operations and Deployment (`OPS-`)

- **Target:** `doublegate/ankermake-m5-protocol` (`ankerctl` + `libflagship`) at commit `2d176d6`
- **Audit Date:** 2026-11-28
- **Scope:** Deployment packaging (WSGI/Werkzeug, systemd, Docker, Home Assistant add-on, PyInstaller, CI/CD, offline MQTT + bundled TLS cert), logging & secret redaction, configuration & environment-variable surface, upgrade/migration/backup safety, and Raspberry Pi 3B (1 GB RAM, armv7l, SD card, systemd + Caddy + Tailscale) operational behavior.
- **Methodology:** Read-only code inspection combined with isolated sandbox reproductions under Python 3.11.15 (`PYTHONDONTWRITEBYTECODE=1`) in `$SCRATCH/vp6/`. Zero modifications to the audited worktree; zero contact with printers, cloud endpoints, Tailscale, or `octopi`.

---

## 1. Executive Summary

`ankerctl` has accumulated a rich feature set (multi-printer support, SQLite print history and filament profiles, timelapse + snapshot gallery, Apprise notifications, Home Assistant MQTT Discovery, API-key session binding), but its **operational engineering has not kept pace with production single-board-computer (SBC) or unattended daemon deployment**.

| Severity | Count | Key Themes |
|---|---:|---|
| **Critical** | 3 | Silent SQLite DB deletion on non-corruption `OperationalError` (`OPS-01`); $O(N^2)$ memory-copy & 6.5× RAM blowup on G-code upload/reprint OOM-killing a 1 GB Pi 3B (`OPS-02`); missing `SIGTERM` handler causing abrupt ungraceful teardown under `systemd` (`OPS-03`). |
| **High** | 9 | Plaintext `?apikey=` / `APPRISE_KEY` / `user_id` leakage into journald, file logs, `/api/console/logs`, and `ffmpeg` argv (`OPS-04`); Werkzeug dev server without `ProxyFix` or `SESSION_COOKIE_SECURE` (`OPS-05`); unbounded SD-card disk growth across unrotated logs, G-code archives, raw timelapse frames, and `.bed` files (`OPS-06`); `GET /api/snapshot` mutating disk and evicting timelapse frames on every HA poll (`OPS-07`); `ExitOnExceptionHandler` breaking corrupt-config recovery into crash-loops (`OPS-08`); config re-login wiping user preferences + broken `attempt_config_upgrade()` (`OPS-09`); inverted env-var vs `default.json` precedence breaking `.env`/HA updates (`OPS-10`); 18 unprotected `int()`/`float()` env parsers + empty `FLASK_PERMANENT_SESSION_LIFETIME` HTTP 500 (`OPS-11`); Docker `CMD --host 0.0.0.0` silently overriding `FLASK_HOST=127.0.0.1` + broken `docker-import.sh` (`OPS-12`). |
| **Medium** | 8 | Broken fork release workflow (`ref: master`, no test gate) and HA add-on still pulling upstream `django1982` images (`OPS-13`); HA add-on `full_access: true`, unmasked secret fields, hardcoded port-4470 watchdog (`OPS-14`); Dockerfile `bullseye` vs `slim` mismatch, missing `.dockerignore`, un-chowned config mount, `pip`/`setuptools` in `requirements.txt` (`OPS-15`); thread-unsafe `tmp-<pid>` atomic write & `0644` TOCTOU window on secret files without `fsync` (`OPS-16`); uncapped `ffmpeg libx264` CPU/RAM + 120s timeout on Pi 3B (`OPS-17`); missing systemd unit template, no backup/export, WAL hot-copy hazards & `FilamentStore` migration/lock drift (`OPS-18`); offline Mosquitto anonymous `0.0.0.0:8789` listener + `0644` TLS private key (`OPS-19`); 23 env vars missing from `.env.example`, dead `ANKERCTL_PRINT_CONTROLS`, 5 incompatible bool parsers, `sd` snapshot doc conflict (`OPS-20`). |
| **Low / Info** | 4 | CI skips Python 3.11, pins stale `pytest==8.4.2` vs `requirements-dev.txt` (`9.1.1`), Dependabot omits Docker (`OPS-21`); 100-year self-signed MQTT cert pinning fragility & `paho-mqtt` `VERSION1` deprecation (`OPS-22`); PyInstaller omits ARM & web smoke test, source archive ships 966 KB COFF binary `ankernet_probe.obj` (`OPS-23`); server-side `xdg-open` endpoint & state-mutating `GET /api/ankerctl/server/reload` (`OPS-24`). |

### Top Immediate Risks for the Live Pi 3B + systemd + Caddy Host (`<pi-host>.<tailnet>.ts.net`)

1. **Every `sudo systemctl restart ankerctl` sends `SIGTERM`**, which bypasses `ServiceManager.atexit()` completely (`OPS-03`). Printer PPPP slots are left open, `ffmpeg` children can be orphaned, and SQLite WAL files are left uncheckpointed.
2. **Even though Caddy redacts `?apikey=` and `X-Api-Key`**, `ankerctl`'s own Werkzeug access logger writes `?apikey=<KEY>` in plaintext into `journalctl -u ankerctl`, `ankerctl.log`, and the live web console buffer `/api/console/logs` (`OPS-04`).
3. **Uploading or reprinting a >50–100 MB G-code file** stalls for minutes in $O(N^2)$ slicing (`cli/util.py:split_chunks`) and expands to ~6.5× file size in RAM, threatening Linux OOM kills on the 1 GB Pi 3B (`OPS-02`).
4. **No `SESSION_COOKIE_SECURE`** is configured despite HTTPS termination at Caddy, and **no `ProxyFix`** is installed (`OPS-05`).
5. **Re-authenticating via Setup -> Account Login** silently wipes `timelapse`, `home_assistant`, `filament_service` (including `all_metal_hotend`), `camera`, and `active_printer_index` from `default.json` (`OPS-09`).
6. **Any transient SQLite `OperationalError` at startup** (e.g., locked DB, brief RO remount, disk full) triggers `os.unlink()` of `history.db` or `filament.db` with **no backup** (`OPS-01`).

---

## 2. Packaging & Runtime Matrix

| Deployment Target | Files | Runtime / Base | Signal Handling | Health / Watchdog | Arch Support | Key Operational Blockers |
|---|---|---|---|---|---|---|
| **Bare-metal / Pi 3B `systemd`** | `ankerctl.py`, `web/__init__.py`, `requirements.txt` (no unit file in repo) | Python >=3.10 (Pi runs 3.11.2), Werkzeug dev server (`app.run`) | **Broken on `SIGTERM`**: only `atexit` registered; no `signal.SIGTERM` handler (`OPS-03`) | `/api/health` (unauthed 200), no `sd_notify` / watchdog (`OPS-18`) | Native (`armv7l`, `arm64`, `amd64`) | `OPS-01`, `OPS-02`, `OPS-03`, `OPS-04`, `OPS-05`, `OPS-06`, `OPS-16`, `OPS-18` |
| **Docker / Compose** | `Dockerfile`, `entrypoint.sh`, `docker-compose.yaml`, `docker-import.sh`, `.docker-os-detect` | Build: `python:3.11-bullseye`; Runtime: `python:3.11-slim` + `ffmpeg` + `gosu` | `STOPSIGNAL SIGINT` workaround + `exec gosu` (`Dockerfile:57`, `entrypoint.sh:12`) | `HEALTHCHECK` polls `/api/health` every 30s (`Dockerfile:59-60`) | `linux/arm/v7`, `linux/arm64`, `linux/amd64` (Linux host-net only) | `CMD --host 0.0.0.0` overrides `FLASK_HOST` (`OPS-12`); `bullseye` vs `slim` mismatch + no `.dockerignore` + un-chowned config mount + `compose` has no `build:` (`OPS-15`); `docker-import.sh` broken & insecure (`OPS-12`) |
| **Docker Offline MQTT Stack** | `docker-compose_offline.yaml`, `offline/mosquitto/config/mosquitto.conf`, `offline/setup-certs.sh` | `eclipse-mosquitto:2` + `django01982/ankerctl:local` (host network) | Same as Docker | Mosquitto `mosquitto_sub --insecure` on `127.0.0.1:8789` | Same as Docker | `allow_anonymous true` on `0.0.0.0:8789`, `chmod 644 server-key.pem`, 365-day server cert with no renewal, `log_type all` unrotated (`OPS-19`, `OPS-06`) |
| **Home Assistant Add-on** | `hassio-addon/{Dockerfile,config.yaml,run.sh,README.md}`, `repository.yaml` | `FROM ghcr.io/django1982/ankermake-m5-protocol:latest` (**upstream!**) | `exec /app/entrypoint.sh` -> `gosu` (`STOPSIGNAL SIGINT` inherited) | `watchdog: http://[HOST]:4470/api/health` (hardcoded port `4470`) | `aarch64`, `amd64`, `armv7` | Pulls upstream `django1982` image instead of `doublegate` (`OPS-13`); `full_access: true` (`OPS-14`); UI option edits ignored once `default.json` exists (`OPS-10`); `api_key`/`secret_key` unmasked (`OPS-14`); no Ingress |
| **PyInstaller Native Bundles** | `packaging/pyinstaller/ankerctl.spec`, `Makefile` | Python 3.11, `pyinstaller<7` (onedir `COLLECT`) | Same as bare metal | None | `linux-amd64`, `windows-amd64`, `macos-amd64`, `macos-arm64` (**no Linux ARM**) | No `ffmpeg` bundled; smoke test only runs `--help` (never imports `web`); no ARM binaries (`OPS-23`) |
| **GitHub Actions CI/CD** | `.github/workflows/{ci.yml,build-and-publish.yml}`, `.github/dependabot.yml` | `ubuntu-latest`, Python `3.10` & `3.13` (CI); `3.11` (release) | N/A | N/A | Multi-arch Docker via QEMU (30m timeout) | Release `update-ha-config` pushes to `master` instead of `main` (`OPS-13`); release workflow skips `make check` (`OPS-13`); CI omits Python 3.11 & uses `pytest==8.4.2` vs `9.1.1` (`OPS-21`); source zip ships 966 KB `ankernet_probe.obj` (`OPS-23`) |

---

## 3. Environment Variable Reconciliation Table

Programmatic AST + regex extraction across all 44 non-test Python files (`$SCRATCH/vp6/extract_env_and_logs.py`, `$SCRATCH/vp6/reconcile_env.py`) identified **62 concrete application environment variables** (plus Flask's open-ended `FLASK_*` ingestion via `app.config.from_prefixed_env()` and Windows-only `LOCALAPPDATA`), plus **1 dead documented variable** (`ANKERCTL_PRINT_CONTROLS`).

- **Legend — Precedence:** `CLI > Env` (Click flag beats env), `Env > Config` (env always overrides `default.json`), `Config > Env` (env only seeds defaults when key is absent from `default.json`!), `Env-only` (not stored in `default.json`).
- **Legend — Docs columns:** `Y` = present, `-` = absent, `CONFLICT` = documented default/values contradict code.

| Env Variable | Code Location(s) | Code Default | `.env.example` | `configuration.md` | `README.md` | `hassio-addon` | Precedence | Parsing / Risk Notes |
|---|---|---|---|---|---|---|---|---|
| `FLASK_HOST` | `ankerctl.py:797`; `web/__init__.py:4502`; `homeassistant.py:553,587`; `timelapse.py:820` | `127.0.0.1` | `Y` (`<lan-ip>`) | `Y` (`127.0.0.1`) | `Y` (`127.0.0.1`) | `Y` (`0.0.0.0`) | `CLI > Env` | **CONFLICT (`OPS-12`):** `Dockerfile:63` CMD `--host 0.0.0.0` overrides `FLASK_HOST`. `timelapse.py`/`homeassistant.py` ignore `--host` CLI flag. |
| `FLASK_PORT` | `ankerctl.py:798`; `web/__init__.py:4505`; `homeassistant.py:556,590`; `timelapse.py:823` | `4470` | `Y` (`4470`) | `Y` (`4470`) | `Y` (`4470`) | `Y` (`4470`) | `CLI > Env` | `timelapse.py:823` & `homeassistant.py:556,590` ignore CLI `--port` (read env only); HA watchdog hardcodes `4470` (`OPS-14`). |
| `FLASK_SECRET_KEY` | `web/__init__.py:288,5775` | auto + persisted (`flask_secret.key`) | `CONFLICT` (claims ephemeral) | `Y` | `CONFLICT` (implies ephemeral) | `CONFLICT` (claims ephemeral, `str?`) | `Env > file` | `from_prefixed_env()` runs `json.loads()`; empty string falls through to `flask_secret.key`. |
| `FLASK_PERMANENT_SESSION_LIFETIME` | `web/__init__.py:288,626` | `31536000` (365d) | `-` | `-` | `Y` | `-` | `Env-only` | **CRASH (`OPS-11`):** Setting `""` leaves `str` in `app.config` -> HTTP 500 `TypeError` on every login! Missing from `.env.example` & `configuration.md`. |
| `FLASK_*` (wildcard) | `web/__init__.py:288` (`from_prefixed_env()`) | Flask defaults | `-` | `-` | `-` | `-` | `Env-only` | Undocumented surface; `FLASK_SESSION_COOKIE_SECURE=true` works (JSON bool), `FLASK_DEBUG=true` enables debugger. |
| `PRINTER_INDEX` | `ankerctl.py:89`; `web/__init__.py:5791` | `0` | `-` | `Y` | `Y` | `Y` (`0`) | `CLI > Env > Config` | Missing from `.env.example`. When set (even `0`), locks web UI printer switcher (`403`). Evaluated at Click decorator import time (`ankerctl.py:89`). |
| `UPLOAD_MAX_MB` | `web/__init__.py:555` | `512` | `Y` (`512`) | `Y` (`512`) | `Y` (`512`) | `-` | `Env-only` | Safe `_env_int(..., min_value=1)`. Default 512 MB exceeds Pi 3B 1 GB RAM (`OPS-02`). |
| `UPLOAD_MAX_FORM_MEMORY_KB` | `web/__init__.py:556` | `512` | `-` | `Y` (`512`) | `-` | `-` | `Env-only` | Safe `_env_int`. Missing from `.env.example`. |
| `UPLOAD_MAX_FORM_PARTS` | `web/__init__.py:557` | `20` | `-` | `Y` (`20`) | `-` | `-` | `Env-only` | Safe `_env_int`. Missing from `.env.example`. |
| `UPLOAD_RATE_MBPS` | `cli/util.py:171,182`; `web/__init__.py:2936` | `10` | `Y` (`10`) | `Y` (`10`) | `Y` (`10`) | `Y` (`10`) | `CLI > Env > Config` | Validated against `{5,10,25,50,100}`; invalid value logs warning and falls back. |
| `ANKERCTL_API_KEY` | `cli/config.py:143`; `homeassistant.py:601` | unset | `Y` | `Y` | `Y` | `Y` (`str?`) | `Env > Config` | Validated (`>=16`, `[a-zA-Z0-9_-]+`); invalid key calls `log.critical` + `SystemExit`. Unmasked in HA UI (`OPS-14`). |
| `ANKERCTL_MQTT_CA_CERT` | `ankerctl.py:82,108`; `cli/model.py:11,104` | unset (bundled cert) | `-` | `Y` | `-` | `-` | `CLI > Env` | Missing from `.env.example`. Click `Path(exists=True)` rejects missing file cleanly. |
| `ANKERCTL_DEV_MODE` | `web/__init__.py:5833,5839` | `false` | `Y` (`false`) | `Y` (`true` ex.) | `Y` (`false`) | `-` | `Env-only` | **Bool inconsistency (`OPS-20`):** `.lower() == "true"` ONLY (`1`/`yes`/`on` silently ignored!). Routes registered at import time (`line 5839`). |
| `ANKERCTL_LOG_DIR` | `ankerctl.py:111`; `web/__init__.py:670` | `/logs` if dir exists, else `None` | `Y` (`/logs`) | `Y` | `Y` (unset) | `Y` (`/data/logs`) | `Env-only` | **Divergence:** `ankerctl.py:111` treats `""` as disabled; `web/__init__.py:670` uses `or` so `""` falls back to `/logs` if `/logs` exists! Unrotated (`OPS-06`). |
| `ANKERCTL_CONSOLE_BUFFER_LINES` | `web/__init__.py:570` | `2000` | `-` | `Y` (`2000`) | `-` | `-` | `Env-only` | Safe `_env_int(..., min_value=100)`. Missing from `.env.example`. |
| `ANKERCTL_PRINTER_ALERT_BUFFER_SIZE` | `web/__init__.py:594` | `100` | `-` | `Y` (`100`) | `-` | `-` | `Env-only` | Safe `_env_int(..., min_value=10)`. Missing from `.env.example`. |
| `ANKERCTL_PRINT_CONTROLS` | **NONE (DEAD!)** | N/A | `Y` (`1`) | `-` | `-` | `-` | Dead | **DEAD VAR (`OPS-20`):** Documented at `.env.example:62`, zero references in code. |
| `PRINT_HISTORY_RETENTION_DAYS` | `web/service/history.py:61` | `90` | `Y` (`90`) | `Y` (`90`) | `Y` (`90`) | `-` | `Env-only` | **CRASH (`OPS-11`):** Unprotected `int(os.getenv(...))` crashes on `""` or non-int. |
| `PRINT_HISTORY_MAX_ENTRIES` | `web/service/history.py:62` | `500` | `Y` (`500`) | `Y` (`500`) | `Y` (`500`) | `-` | `Env-only` | **CRASH (`OPS-11`):** Unprotected `int(os.getenv(...))` crashes on `""` or non-int. |
| `TIMELAPSE_ENABLED` | `cli/model.py:54` | `false` | `Y` (`false`) | `Y` (`false`) | `Y` (`false`) | `Y` (`false`) | **`Config > Env`!** | Accepts `("true","1","yes")`. Ignored once `default.json` exists (`OPS-10`). |
| `TIMELAPSE_INTERVAL_SEC` | `cli/model.py:55` | `30` | `Y` (`30`) | `Y` (`30`) | `-` | `Y` (`30`) | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `int(...)`. Ignored once `default.json` exists (`OPS-10`). |
| `TIMELAPSE_MAX_VIDEOS` | `cli/model.py:56` | `10` | `Y` (`10`) | `Y` (`10`) | `-` | `-` | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `int(...)`. `0` disables pruning (`OPS-06`). Ignored once `default.json` exists (`OPS-10`). |
| `TIMELAPSE_SAVE_PERSISTENT` | `cli/model.py:57` | `true` | `Y` (`true`) | `Y` (`true`) | `-` | `-` | **`Config > Env`!** | Accepts `("true","1","yes")`. Ignored once `default.json` exists (`OPS-10`). |
| `TIMELAPSE_CAPTURES_DIR` | `cli/model.py:58`; `timelapse.py:51` | `<config_root>/captures` | `CONFLICT` (`/captures`) | `CONFLICT` (`/captures`) | `-` | `Y` (`/data/captures`) | **`Config > Env`!** | **CONFLICT (`OPS-20`):** Code default is `~/.config/ankerctl/captures`, NOT `/captures`! Docker compose mounts `/captures` unused unless set. Ignored once `default.json` exists (`OPS-10`). |
| `TIMELAPSE_LIGHT` | `cli/model.py:62` | `None` | `Y` (`snapshot`) | `Y` (unset) | `-` | `-` | **`Config > Env`!** | Validated in `timelapse_settings.py:31`. Ignored once `default.json` exists (`OPS-10`). |
| `TIMELAPSE_CAMERA_SOURCE` | `cli/model.py:63` | `follow` | `Y` (`follow`) | `Y` (`follow`) | `-` | `-` | **`Config > Env`!** | Ignored once `default.json` exists (`OPS-10`). |
| `HA_MQTT_ENABLED` | `cli/model.py:69` | `false` | `Y` (`false`) | `Y` (`false`) | `-` | `Y` (`false`) | **`Config > Env`!** | Accepts `("true","1","yes")`. Ignored once `default.json` exists (`OPS-10`). |
| `HA_MQTT_HOST` | `cli/model.py:70` | `localhost` | `Y` (`localhost`) | `Y` (`localhost`) | `-` | `Y` (`localhost`) | **`Config > Env`!** | Ignored once `default.json` exists (`OPS-10`). |
| `HA_MQTT_PORT` | `cli/model.py:71` | `1883` | `Y` (`1883`) | `Y` (`1883`) | `-` | `Y` (`1883`) | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `int(...)`. Ignored once `default.json` exists (`OPS-10`). |
| `HA_MQTT_USER` | `cli/model.py:72` | `""` | `Y` | `Y` | `-` | `Y` | **`Config > Env`!** | Ignored once `default.json` exists (`OPS-10`). |
| `HA_MQTT_PASSWORD` | `cli/model.py:73` | `""` | `Y` | `Y` | `-` | `Y` (`password?`) | **`Config > Env`!** | Ignored once `default.json` exists (`OPS-10`). |
| `HA_MQTT_DISCOVERY_PREFIX` | `cli/model.py:74` | `homeassistant` | `Y` | `Y` | `-` | `-` | **`Config > Env`!** | Ignored once `default.json` exists (`OPS-10`). |
| `HA_MQTT_TOPIC_PREFIX` | `web/service/homeassistant.py:113` | `ankerctl` | `Y` | `Y` | `-` | `-` | `Env-only` | Not persisted in `default.json` (inconsistent with sibling `HA_MQTT_*` vars). |
| `HA_BASE_URL` | `cli/model.py:76`; `homeassistant.py:141` | `""` | `-` | `Y` | `-` | `-` | `Env > Config` | Missing from `.env.example` & HA addon. |
| `HA_TOKEN` | `cli/model.py:77`; `homeassistant.py:142` | `""` | `-` | `Y` | `-` | `-` | `Env > Config` | Missing from `.env.example` & HA addon. |
| `APPRISE_ENABLED` | `apprise_client.py:105` | `false` | `Y` | `Y` | `Y` | `Y` | `Env > Config` | Safe `_read_bool_env` (`1/true/yes/on/y/t`). |
| `APPRISE_SERVER_URL` | `apprise_client.py:109` | `""` | `Y` | `Y` | `Y` | `Y` | `Env > Config` | Credentials in URL leaked on `RequestException` (`OPS-04`). |
| `APPRISE_KEY` | `apprise_client.py:113` | `""` | `Y` | `Y` | `-` | `Y` | `Env > Config` | Leaked in logs on `RequestException` (`OPS-04`). |
| `APPRISE_TAG` | `apprise_client.py:117` | `""` | `Y` | `Y` | `-` | `-` | `Env > Config` | String. |
| `APPRISE_EVENT_PRINT_STARTED` | `events.py:24`; `apprise_client.py:122` | `true` | `Y` | `Y` | `-` | `-` | `Env > Config` | Safe `_read_bool_env`. |
| `APPRISE_EVENT_PRINT_FINISHED` | `events.py:25`; `apprise_client.py:122` | `true` | `Y` | `Y` | `-` | `-` | `Env > Config` | Safe `_read_bool_env`. |
| `APPRISE_EVENT_PRINT_FAILED` | `events.py:26`; `apprise_client.py:122` | `true` | `Y` | `Y` | `-` | `-` | `Env > Config` | Safe `_read_bool_env`. |
| `APPRISE_EVENT_GCODE_UPLOADED` | `events.py:27`; `apprise_client.py:122` | `true` | `Y` | `Y` | `-` | `-` | `Env > Config` | Safe `_read_bool_env`. |
| `APPRISE_EVENT_PRINT_PROGRESS` | `events.py:28`; `apprise_client.py:122` | `true` | `Y` | `Y` | `-` | `-` | `Env > Config` | Safe `_read_bool_env`. |
| `APPRISE_PROGRESS_INTERVAL` | `apprise_client.py:126` | `25` | `Y` | `Y` | `-` | `-` | `Env > Config` | Safe `_read_int_env`. |
| `APPRISE_PROGRESS_INCLUDE_IMAGE` | `apprise_client.py:130` | `false` | `Y` | `Y` | `-` | `-` | `Env > Config` | Safe `_read_bool_env`. |
| `APPRISE_SNAPSHOT_QUALITY` | `apprise_client.py:134`; `web/notifications.py:25-28,184-194` | `hd` | `Y` (`hd`) | `CONFLICT` (lists `sd`) | `-` | `-` | `Env > Config` | **CONFLICT (`OPS-20`):** `configuration.md:65` documents `'sd' (848x480)`, but `web/notifications.py:25-28` only allows `hd` and `fhd`; `sd` silently becomes `hd`. |
| `APPRISE_SNAPSHOT_FALLBACK` | `apprise_client.py:138` | `true` | `Y` | `Y` | `-` | `-` | `Env > Config` | Safe `_read_bool_env`. |
| `APPRISE_SNAPSHOT_LIGHT` | `apprise_client.py:142` | `false` | `Y` | `Y` | `-` | `-` | `Env > Config` | Safe `_read_bool_env`. |
| `APPRISE_PROGRESS_MAX` | `apprise_client.py:147` | unset / `0` | `Y` (`0`) | `Y` (`0`) | `-` | `-` | `Env > Config` | Safe `_read_int_env`. |
| `FILAMENT_ALLOW_LEGACY_SWAP` | `cli/model.py:83` | `false` | `-` | `Y` | `-` | `-` | **`Config > Env`!** | Missing from `.env.example`. Accepts `("true","1","yes")`. |
| `FILAMENT_MANUAL_SWAP_PREHEAT_TEMP_C` | `cli/model.py:84` | `180` | `-` | `Y` | `-` | `-` | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `int(...)`. Missing from `.env.example`. |
| `FILAMENT_QUICK_MOVE_LENGTH_MM` | `cli/model.py:85` | `40` | `-` | `Y` | `-` | `-` | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `float(...)`. Missing from `.env.example`. |
| `FILAMENT_SWAP_PRIME_LENGTH_MM` | `cli/model.py:86` | `10` | `-` | `Y` | `-` | `-` | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `float(...)`. Missing from `.env.example`. |
| `FILAMENT_SWAP_UNLOAD_LENGTH_MM` | `cli/model.py:87` | `40` | `-` | `Y` | `-` | `-` | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `float(...)`. Missing from `.env.example`. |
| `FILAMENT_SWAP_LOAD_LENGTH_MM` | `cli/model.py:88` | `120` | `-` | `Y` | `-` | `-` | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `float(...)`. Missing from `.env.example`. |
| `FILAMENT_SWAP_HOME_PAUSE_S` | `cli/model.py:89`; `web/__init__.py:1136` | `70` | `-` | `Y` | `-` | `-` | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `float(...)` at `web` import time! Missing from `.env.example`. |
| `FILAMENT_SWAP_HOME_SETTLE_S` | `cli/model.py:91`; `web/__init__.py:1138` | `70` (alias) | `-` | `Y` | `-` | `-` | **`Config > Env`!** | **CRASH (`OPS-11`):** Unprotected `float(...)` at `web` import time! Missing from `.env.example`. |
| `FILAMENT_SWAP_HOME_READY_TEMP_C` | `web/__init__.py:1135` | `180` | `-` | `Y` | `-` | `-` | `File > Env` | **CRASH (`OPS-11`):** Unprotected `int(...)` at `web` import time! Missing from `.env.example`. |
| `FILAMENT_SWAP_COOLDOWN_DELAY_S` | `web/__init__.py:1140` | `0.75` | `-` | `Y` | `-` | `-` | `File > Env` | **CRASH (`OPS-11`):** Unprotected `float(...)` at `web` import time! Missing from `.env.example`. |
| `FILAMENT_SWAP_MOTION_SETTLE_S` | `web/__init__.py:1141` | `1.0` | `-` | `Y` | `-` | `-` | `Env-only` | **CRASH (`OPS-11`):** Unprotected `float(...)` at `web` import time! Missing from `.env.example`. |
| `FILAMENT_SWAP_PARK_MIN_TRAVEL_MM` | `web/__init__.py:1142` | `250.0` | `-` | `Y` | `-` | `-` | `Env-only` | **CRASH (`OPS-11`):** Unprotected `float(...)` at `web` import time! Missing from `.env.example`. |
| `FILAMENT_SERVICE_TARGET_ACK_TIMEOUT_S` | `web/__init__.py:1144` | `3.0` | `-` | `Y` | `-` | `-` | `Env-only` | **CRASH (`OPS-11`):** Unprotected `float(...)` at `web` import time! Missing from `.env.example`. |
| `FILAMENT_SERVICE_TEMP_MAX_AGE_S` | `web/__init__.py:1148` | `15.0` | `-` | `Y` | `-` | `-` | `Env-only` | **CRASH (`OPS-11`):** Unprotected `float(...)` at `web` import time! Missing from `.env.example`. |
| `LOCALAPPDATA` | `web/__init__.py:345` | OS env | N/A | N/A | N/A | N/A | OS env | Windows WinGet `ffmpeg.exe` fallback search. |

---

## 4. Raspberry Pi 3B Hardware & SD-Card Risk Assessment

Target host profile (per `docs/operations/authentication-and-sessions.md`): **Raspberry Pi 3B (1 GB RAM, quad-core Cortex-A53 1.2 GHz, armv7l, Raspbian 12 Bookworm, Python 3.11.2, microSD storage)** running OS + Tailscale + Caddy + `ankerctl.service` (and potentially OctoPrint or `ffmpeg`).

### 4.1 Memory Pressure Budget (1 GB Total RAM)

| Component / Workload | Estimated Resident RAM | Risk on 1 GB Pi 3B | Evidence |
|---|---:|---|---|
| Baseline OS + systemd + journald + Tailscale + Caddy | ~220–320 MB | Baseline (~680–780 MB left) | Standard Bookworm + Tailscale + Caddy footprint |
| `ankerctl` idle Python 3.11 + Flask + services + `_ConsoleLogBuffer` (2000 lines, ~0.5–1 MB) + video/MQTT queues (`VIDEO_STREAM_QUEUE_MAX=30`, `MQTT_STREAM_QUEUE_MAX=500`, `UPLOAD_STREAM_QUEUE_MAX=500`) | ~60–110 MB | Low (well bounded) | `web/__init__.py:365-367,570` |
| **G-code Upload / Reprint (`UPLOAD_MAX_MB=512`)** | **~6.5× file size** (measured: **130.3 MB** peak for 20 MB file; **~650 MB** for 100 MB; **~3.3 GB** for 512 MB!) | **CRITICAL — OOM Kill + multi-minute CPU freeze** | `web/service/filetransfer.py:48,68-70,105`; `cli/util.py:120-126,217-371` (`OPS-02`) |
| `ffmpeg` HD/FHD snapshot (`-frames:v 1`) | ~40–90 MB per process | Medium (High if concurrent with upload or HA poll storm) | `web/camera.py:261-274`; `web/__init__.py:4731-4787` |
| `ffmpeg` MJPEG transcoding (`/api/camera/stream`, 1 process per viewer!) | ~60–120 MB + 4 MB buffer per viewer | High if multiple tabs/HA clients open `/api/camera/stream` | `web/camera.py:341-369`; `web/__init__.py:4626-4728` |
| `ffmpeg` timelapse assembly (`libx264` default `medium` preset, uncapped threads) | ~150–300 MB + 400% CPU | **High — RAM spike + thermal throttle + 120s timeout failure** | `web/service/timelapse.py:1289-1301` (`OPS-17`) |

### 4.2 SD-Card Write Amplification & Disk-Full Risk Matrix

| Storage Path | Trigger Frequency | Pruning / Quota | SD-Card Risk | Evidence |
|---|---|---|---|---|
| `ANKERCTL_LOG_DIR/*.log` (`ankerctl.log` + 5 component logs) | Every log line **written twice** (`propagate=True`) via unbuffered `FileHandler` | **NONE** (no `RotatingFileHandler`, no `maxBytes`, no retention) | **HIGH** — continuous wear + guaranteed disk-full when `ANKERCTL_LOG_DIR` is enabled | `cli/logfmt.py:48-72` (`OPS-06`) |
| `~/.config/ankerctl/gcode_archive/` | Every `start_print=True` upload (no deduplication) | Entry count only (`500` rows / `90` days) — **NO byte quota** | **HIGH** — 500 × 20–50 MB = **10–25 GB**, fills typical 16–32 GB SD card | `web/service/history.py:18-19,232-284` (`OPS-06`) |
| `captures/snapshots/` via `GET /api/snapshot` | **Every `GET /api/snapshot` call** (incl. HA polling every ~10s!) | Shares `TIMELAPSE_MAX_VIDEOS` (10); `0` disables pruning | **HIGH** — mkdir + JPEG + `.meta` + `rmtree` churn every ~10s; evicts real timelapses! | `web/__init__.py:4766-4778`; `web/service/timelapse.py:1108-1170` (`OPS-07`) |
| `captures/in_progress/` + `captures/snapshots/` (timelapse) | Every `TIMELAPSE_INTERVAL_SEC` (30s): 1 JPEG + full `.meta` rewrite; raw JPGs **kept after MP4 assembly** | Count cap (`TIMELAPSE_MAX_VIDEOS=10`, disabled if `0`) | **HIGH** — 12h print = 1,440 frames (~216 MB JPGs + 1,440 `.meta` rewrites); 10 prints = **~2.2 GB** redundant raw frames | `web/service/timelapse.py:842-861,950-951,1076-1191` (`OPS-06`) |
| `$ANKERCTL_LOG_DIR/bed_leveling/*.bed` | Every bed-level mesh read | **NONE** | **Low** (~2–5 KB each, but unbounded) | `web/__init__.py:4060-4071` (`OPS-06`) |
| `history.db` & `filament.db` (SQLite WAL) | Print start/finish/fail/preview_url only (**NOT** per telemetry tick!) + manual filament CRUD | History pruned to 500 rows / 90d | **Low for wear** (`WAL` + `synchronous=NORMAL` is SD-friendly); **CRITICAL for data loss** on `OperationalError` (`OPS-01`) and uncheckpointed `SIGTERM` (`OPS-03`) | `web/service/mqtt.py:288,385,420,1374,1457,1602,1617`; `history.py:114-115` |
| `offline/mosquitto/log/mosquitto.log` | `log_type all` (every MQTT packet/ping) | **NONE** | **HIGH** (if offline stack enabled) | `offline/mosquitto/config/mosquitto.conf:12-14` (`OPS-06`) |

---

## 5. Detailed Findings

### Critical Findings

#### `OPS-01` — Destructive SQLite "Corruption" Recovery Deletes Valid Databases on Transient `OperationalError` Without Backup
- **Status:** `CONFIRMED`
- **Severity:** `Critical`
- **Evidence:**
  - `web/service/history.py:84-103,120-130` (`PrintHistory._recreate_db_after_corruption` / `_init_db`)
  - `web/service/filament.py:340-359,361-380` (`FilamentStore._recreate_db_after_corruption` / `_init_db`)
  - Both `_init_db()` methods catch `sqlite3.DatabaseError` and immediately call `os.unlink(db_path)` plus `-wal`/`-shm` with **no backup rename**.
  - In Python's `sqlite3`, `sqlite3.OperationalError` is a subclass of `sqlite3.DatabaseError`!
  - **Command & Output** (`$SCRATCH/vp6/verify_more.py` tests 1 & 3):
    ```text
    issubclass(sqlite3.OperationalError, sqlite3.DatabaseError): True
    DB file mode: 0o444 rows before reopen: 1
    History: database corruption detected at /tmp/tmpwcr6vcx_/history.db: attempt to write a readonly database. Recreating database.
    After OperationalError on 0444 DELETE-mode DB: rows = 0 exists = True new mode = 0o644
    Filament store: database corruption detected at /tmp/tmpwcr6vcx_/filament.db: attempt to write a readonly database. Recreating database.
    FilamentStore after OperationalError on 0444 DB: profiles = ['Generic PLA', 'Generic PETG', 'Generic ABS', 'Generic TPU'] (Custom Prusament ASA lost?: True )
    ```
- **Impact:** Any transient startup `OperationalError` — lock contention (`database is locked` >10s), temporary read-only permissions (e.g. after manual restore or `chown` glitch), disk full (`database or disk is full`), or SD-card I/O retry — is misdiagnosed as corruption and **permanently deletes the user's entire print history (`history.db`) or custom filament profiles (`filament.db`)** without keeping a `.corrupt-<ts>` copy.
- **Recommendation:**
  1. Never unlink a database on generic `sqlite3.DatabaseError`. Only treat confirmed corruption errors (`sqlite3.DatabaseError` that is **not** `sqlite3.OperationalError`, or explicit `PRAGMA quick_check` failure / `SQLITE_CORRUPT` / `SQLITE_NOTADB` error codes via `exc.sqlite_errorcode` on Python 3.11+) as corruption.
  2. When corruption is genuinely confirmed, **rename** `db_path` (and `-wal`/`-shm`) aside to `<name>.corrupt-<timestamp>` (matching `cli/config.py:85`) rather than calling `os.unlink()`.
  3. On `OperationalError` (locked, readonly, disk full), log an error and fail fast so `systemd` / the operator sees the real filesystem fault instead of silently losing data.

---

#### `OPS-02` — G-Code Upload and Reprint Pipeline Has $O(N^2)$ Memory-Copy Stall and 6.5× Peak RAM Amplification (OOM-Kills 1 GB Pi 3B)
- **Status:** `CONFIRMED`
- **Severity:** `Critical`
- **Evidence:**
  - `cli/util.py:120-126`:
    ```python
    def split_chunks(data, chunksize):
        data = data[:]
        res = []
        while data:
            res.append(data[:chunksize])
            data = data[chunksize:]   # O(N^2): copies entire remaining buffer every 32 KB!
        return res
    ```
  - `web/service/filetransfer.py:47-147` and `web/__init__.py:4966-4987`:
    1. `raw = fd.read()` (or `fh.read()` on reprint) loads the entire G-code file (up to `UPLOAD_MAX_MB=512` MB, `web/__init__.py:555`) into RAM.
    2. `extract_layer_count(raw)` (`cli/util.py:318-344`), `extract_filament_info(raw)` (`cli/util.py:353-371`), `patch_gcode_time(raw)` (`cli/util.py:217-255`), and `history.archive_upload(upload_name, data)` -> `extract_gcode_thumbnail(payload)` (`cli/util.py:265-309`) perform **four separate full-file `decode("utf-8")` + `.splitlines()` allocations** (creating millions of Python `str` objects in RAM) while keeping `raw` alive for the entire duration of `send_bytes()`.
    3. `cli.pppp.pppp_send_file()` (`cli/pppp.py:340`) calls `cli.util.split_chunks(data, 32768)`, copying $\approx N^2 / (2 \cdot 32768)$ bytes and holding a third full copy of the file as a list of chunks in RAM.
  - **Command & Output** (`$SCRATCH/vp6/verify_findings.py` test 9, 20 MB synthetic G-code on i9-10850K):
    ```text
    Synthetic G-code size: 20.00 MB (551878 lines)
    extract_layer_count:     0.386s (lc=500)
    extract_filament_info:   0.329s (fi={'type': 'PLA', 'vendor': 'Generic'})
    patch_gcode_time:        0.459s (patched_len=20971499)
    extract_gcode_thumbnail: 0.678s (thumb=None)
    split_chunks (32KB):     1.540s (640 chunks)
    Peak Python tracemalloc (on top of raw): 110.3 MB (total with raw ~130.3 MB)
    ```
- **Impact:**
  - Peak RAM is **~6.5× file size**. On a 1 GB Raspberry Pi 3B (~680 MB free after OS + Tailscale + Caddy), a **100 MB** G-code upload spikes Python RAM by ~650 MB (triggering Linux OOM-kill of `ankerctl` or Caddy/Tailscale), and `split_chunks` alone executes $3200$ iterations copying ~160 GB of RAM (~38s on an i9-10850K; **~6–10 minutes of 100% CPU stall on a Pi 3B** before the first UDP packet leaves, tripping OrcaSlicer/Caddy upload timeouts).
  - Setting `UPLOAD_MAX_MB=512` by default gives a false sense of safety while guaranteeing an OOM crash well below 150 MB.
- **Recommendation:**
  1. Replace `split_chunks(data, chunksize)` with a zero-copy generator using `memoryview`:
     ```python
     def split_chunks(data, chunksize):
         mv = memoryview(data)
         return [bytes(mv[i:i + chunksize]) for i in range(0, len(mv), chunksize)]
     ```
     (or yield slices lazily in `pppp_send_file()` instead of materializing `chunks`).
  2. Stream uploads to a temporary file on disk (`SpooledTemporaryFile` / `NamedTemporaryFile`) and extract header/footer metadata (`;LAYER_COUNT`, `;filament_*`, `;TIME:`, thumbnails) in a **single streaming line pass** over the file rather than four full-file `decode()` + `splitlines()` passes.
  3. On Pi 3B, lower `UPLOAD_MAX_MB` in `/etc/ankerctl.env` (e.g., `UPLOAD_MAX_MB=128`) until streaming upload is implemented.

---

#### `OPS-03` — No `SIGTERM` Handler: `systemd stop/restart` Kills Process Abruptly Without Running `ServiceManager.atexit()` or Closing SQLite
- **Status:** `CONFIRMED`
- **Severity:** `Critical`
- **Evidence:**
  - `grep` across all 44 Python files (`$SCRATCH/vp6/ops_patterns.txt`) confirms **zero** occurrences of `signal.signal` or `SIGTERM`.
  - `web/lib/service.py:390`: `atexit.register(self.atexit)` is the **only** shutdown hook. In CPython, `atexit` callbacks **do not execute on `SIGTERM`** (default POSIX disposition terminates immediately).
  - `Dockerfile:57` explicitly worked around this for Docker only with `STOPSIGNAL SIGINT`, leaving `systemd` deployments (whose default `KillSignal` is `SIGTERM`) completely unprotected.
  - Furthermore, even when `ServiceManager.atexit()` **does** run (on `SIGINT`):
    - `web/lib/service.py:428,136` calls `svc.await_stopped()` and `svc.shutdown()` -> `self.join()` with **no timeout**, so any thread blocked in `ffmpeg`, PPPP connect, or upload hangs shutdown until systemd's `TimeoutStopSec` (90s) sends `SIGKILL`.
    - `web/service/mqtt.py:949-956` (`MqttQueue.worker_stop()`) never calls `self._history.close()`, never calls `self.client._mqtt.disconnect()`, and only calls `self._timelapse.handle_mqtt_service_stopped()` (which releases video/light, **not** stopping `_capture_thread` or cancelling `_finalize_timer`).
    - `app.filaments.close()` (`web/service/filament.py:330`) and `PrintHistory.close()` (`web/service/history.py:154`) have docstrings saying *"Call from worker_stop / teardown"* but have **zero callers anywhere in the codebase**.
- **Impact:** On the Pi 3B (`sudo systemctl restart ankerctl`):
  - `PPPPService` never sends `PktClose` -> the printer's single PPPP session slot stays wedged until firmware keepalive timeout (up to 30–60s), causing immediate reconnect failures after restart.
  - `VideoQueue` never sends `CLOSE_LIVE` -> printer camera keeps streaming UDP packets into closed ports.
  - `HomeAssistantService` never publishes `"offline"` -> HA waits for MQTT keepalive timeout (60s) before LWT fires.
  - Active `ffmpeg` snapshot/assembly/MJPEG children are orphaned (`init` adopts them) and continue burning Pi 3B CPU/RAM after restart.
  - `history.db` and `filament.db` WAL files are dropped uncheckpointed.
- **Recommendation:**
  1. Register a `signal.SIGTERM` (and `SIGINT`) handler in `web.webserver()` that triggers graceful server shutdown and raises `SystemExit(0)` (or invokes `app.svc.atexit()` directly) with a bounded per-service shutdown timeout (e.g., 5s).
  2. Call `self._history.close()`, `self._timelapse.shutdown()` (terminating active `ffmpeg` subprocesses and cancelling timers), and `self.client._mqtt.disconnect()` in `MqttQueue.worker_stop()`, and call `app.filaments.close()` + `PRAGMA wal_checkpoint(TRUNCATE)` on teardown.
  3. Immediate systemd unit workaround on Pi 3B: add `KillSignal=SIGINT` and `TimeoutStopSec=15` to `/etc/systemd/system/ankerctl.service` until `SIGTERM` handling is implemented in Python.

---

### High Findings

#### `OPS-04` — Plaintext API Keys, Apprise Keys, and `user_id` Leak Into Logs, `/api/console/logs`, and `ffmpeg` Command Lines
- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Evidence:**
  1. **Werkzeug access logs leak `?apikey=` into journald, `ankerctl.log`, and `/api/console/logs`:**
     - `web/__init__.py:49-69`: `_AccessLogNoiseFilter` filters static/polling URLs but performs **no redaction** of `?apikey=...`.
     - `web/__init__.py:567-588`: `_ConsoleLogBufferHandler` attaches to the root logger (`level=DEBUG`), capturing Werkzeug's `"werkzeug"` log records into the in-memory ring buffer served at `GET /api/console/logs`.
     - **Command & Output** (`$SCRATCH/vp6/verify_findings.py` test 8):
       ```text
       Leaked lines in _ConsoleLogBuffer (/api/console/logs): 2
         LEAKED: [*] 127.0.0.1 - - [28/Nov/2026 13:00:00] "GET /?apikey=<redacted> HTTP/1.1" 302 -
         LEAKED: [*] 127.0.0.1 - - [28/Nov/2026 13:00:01] "GET /video?for_timelapse=1&apikey=<redacted> HTTP/1.1" 200 -
       ```
     - Even though `docs/operations/caddy-and-slicer-access.md:56-60` carefully configured Caddy to redact `?apikey=` and `X-Api-Key`, **`ankerctl` itself writes `?apikey=<KEY>` verbatim to `journalctl -u ankerctl`, `ankerctl.log`, and the web UI Console tab**.
  2. **`AppriseNotifier` puts `?apikey=` on `ffmpeg` argv and `_scrub_url_credentials()` fails to redact it:**
     - Unlike `timelapse.py:826` and `web/__init__.py:4549` (which pass `extra_headers=f"X-Api-Key: {api_key}\r\n"`), `web/notifications.py:375-384` calls `capture_camera_snapshot_to_file(..., api_key=app.config.get("api_key"))` **without `extra_headers`**, so `web/camera.py:236` appends `?apikey=<KEY>` to the `ffmpeg -i` URL argument (visible in `ps aux` / `/proc/<pid>/cmdline` to local users AND logged by Werkzeug on `/video`).
     - `web/camera.py:11-14` (`_scrub_url_credentials`) only scrubs `scheme://user:pass@`, **not** `?apikey=...` — verified (`$SCRATCH/vp6/verify_more.py` test 7):
       ```text
       Scrubbed: http://127.0.0.1:4470/video?for_timelapse=1&apikey=<redacted>: Connection refused
       Still contains SECRET_API_KEY_123456?: True
       ```
  3. **`AppriseClient` logs `APPRISE_KEY` in plaintext on HTTP failure:**
     - `libflagship/notifications/apprise_client.py:213,240-243,298-302` and `web/notifications.py:242`: `url = f"{base}/{key}"`, and `except requests.RequestException as err: log.warning(f"Apprise request failed: {err}")`.
     - Verified (`$SCRATCH/vp6/verify_more.py` test 6):
       ```text
       WARNING:root:Apprise request failed: HTTPConnectionPool(host='apprise.local', port=8000): Max retries exceeded with url: /notify/SECRET_APPRISE_KEY_XYZ123 ...
       Contains SECRET_APPRISE_KEY_XYZ123?: True
       ```
  4. **Debug HTTP logging omits `user_id` from redaction:**
     - `libflagship/httpapi.py:36-38,61-62`: `_SENSITIVE_JSON_KEYS` redacts `auth_token`, `token`, `password`, `secret_key`, `dsk_key`, `mqtt_key`, `p2p_key`, but **omits `user_id`**, despite `README.md:145` and `AGENTS.md` warning that `user_id` authenticates to the MQTT broker like a password. Running `-v` logs `user_id` in plaintext.
- **Impact:** Operators who carefully redacted Caddy logs (`slicer-access-caddy.md`) still have plaintext `ANKERCTL_API_KEY` persisted in `journalctl -u ankerctl`, `ankerctl.log`, and visible in the Home page console widget; any Apprise network hiccup leaks `APPRISE_KEY`; local users on the Pi can read `ANKERCTL_API_KEY` from `ps` during Apprise snapshot capture.
- **Recommendation:**
  1. Add a root-level `logging.Filter` (and Werkzeug filter) that redacts `([?&]apikey=)[^&\s"']+`, `(/notify/)[^/\s"'?]+`, and `([a-z]+://[^:@/\s]+:)[^@/\s]+(@)` across all handlers (stdout, file logs, and `_ConsoleLogBuffer`).
  2. Update `web/notifications.py:375-384` to pass `extra_headers=f"X-Api-Key: {api_key}\r\n"` (or a temp ffmpeg header file) and extend `web/camera.py:_scrub_url_credentials()` to redact `apikey=` query params.
  3. Add `"user_id"` to `_SENSITIVE_JSON_KEYS` in `libflagship/httpapi.py:36-38`.

---

#### `OPS-05` — Werkzeug Development Server Used in Production Without `ProxyFix`, Thread Limits, or `SESSION_COOKIE_SECURE`
- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Evidence:**
  - `web/__init__.py:5836`: `app.run(host=host, port=port)` starts Werkzeug's built-in development WSGI server (Flask `3.1.3` / Werkzeug `3.1.9`).
  - `web/__init__.py:621-628`: Sets `SESSION_COOKIE_SAMESITE = 'Strict'` and `SESSION_COOKIE_HTTPONLY = True`, but **does not set `SESSION_COOKIE_SECURE`**. Live Pi verification in `docs/operations/authentication-and-sessions.md:47` confirms:
    `Set-Cookie: session=...; Expires=<one year ahead>; HttpOnly; Path=/; SameSite=Strict` (missing `Secure`).
  - Zero occurrences of `ProxyFix` anywhere in the codebase (`$SCRATCH/vp6/ops_patterns.txt`).
  - `web/__init__.py:2911-2916` (`app_root`) assumes `request_port = "80"` whenever `:` is absent from `request.host`; `web/__init__.py:3513` (`_enrich_camera_integration`) constructs integration URLs from `request.host_url` (which reports `http://` behind HTTPS Caddy).
- **Impact:**
  - **No `ProxyFix`:** Behind Caddy (`127.0.0.1:4470`), `request.remote_addr` is always `127.0.0.1` (losing client attribution in logs), `request.scheme` is always `http`, and camera/integration URLs generated by `/api/settings/camera` emit `http://<pi-host>.<tailnet>.ts.net/...` (breaking mixed-content/HTTPS clients and exposing `?apikey=` if pasted without changing scheme).
  - **No `Secure` cookie flag:** The 365-day authenticated session cookie will be transmitted over cleartext HTTP if a user ever hits an HTTP URL on the same host/tailnet.
  - **Werkzeug dev server:** Spawns an unbounded OS thread per HTTP/WS/MJPEG connection with no thread pool ceiling, no header/slowloris timeout, and no graceful connection draining.
- **Recommendation:**
  1. Wrap `app.wsgi_app` in `werkzeug.middleware.proxy_fix.ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)` behind an explicit opt-in env var (e.g., `ANKERCTL_TRUST_PROXY=1`, set in `/etc/ankerctl.env` on the Pi behind Caddy).
  2. Set `FLASK_SESSION_COOKIE_SECURE=true` in `/etc/ankerctl.env` on the Pi 3B immediately (already works via `app.config.from_prefixed_env()`, `web/__init__.py:288`), and document it.
  3. Evaluate migrating `webserver run` to a single-process threaded/gevent production WSGI server (`waitress` or `gunicorn --worker-class gthread --workers 1 --threads 16`, preserving in-process `ServiceManager` singleton state and `flask-sock` WebSockets).

---

#### `OPS-06` — Unbounded Disk Growth Vectors Threaten SD-Card Exhaustion
- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Evidence:**
  1. **Unrotated, double-written log files:** `cli/logfmt.py:53,68-71` opens 6 plain `logging.FileHandler` files (`ankerctl.log`, `mqtt.log`, `web.log`, `history.log`, `timelapse.log`, `homeassistant.log`) with **no `RotatingFileHandler`**, **no `maxBytes`**, **no `backupCount`**, and `propagate=True` (every component log line is written twice to disk).
  2. **Uncapped G-code archive disk usage:** `web/service/filetransfer.py:100-105` -> `web/service/history.py:262-284` writes every uploaded G-code file to `~/.config/ankerctl/gcode_archive/` with a unique timestamp+UUID filename (zero deduplication). `_prune()` (`history.py:232-249`) enforces only row count (`500`) and age (`90` days) — **no byte quota**. At 20–50 MB per print, 500 entries consume **10–25 GB**.
  3. **Timelapse retains full raw JPG frame sets after MP4 assembly:** `web/service/timelapse.py:1172-1191` moves the entire `in_progress` frame folder into `captures/snapshots/` instead of deleting frames after creating the MP4. A 12-hour print at 30s intervals produces 1,440 frames (~216 MB of JPGs + 1,440 full `.meta` rewrites at `timelapse.py:861,950-951`), so 10 prints keep ~2.2 GB of redundant JPGs. Setting `TIMELAPSE_MAX_VIDEOS=0` disables pruning altogether (`timelapse.py:1110,1338`).
  4. **Unpruned `.bed` files:** `web/__init__.py:4060-4071` writes a new `<ts>_p<idx>.bed` file on every bed-level query with no cleanup.
  5. **Offline Mosquitto `log_type all`:** `offline/mosquitto/config/mosquitto.conf:12-14` logs every broker packet to `/mosquitto/log/mosquitto.log` with no rotation.
- **Impact:** On a 16–32 GB Raspberry Pi 3B microSD card, enabling `ANKERCTL_LOG_DIR`, printing regularly with `gcode_archive`, or enabling timelapse will silently consume gigabytes until the root filesystem hits 100% full — at which point SQLite writes fail (`OperationalError: database or disk is full`), triggering `OPS-01` (wiping `history.db` and `filament.db`!) and breaking `default.json` atomic saves and systemd journald.
- **Recommendation:**
  1. Replace `logging.FileHandler` in `cli/logfmt.py` with `logging.handlers.RotatingFileHandler(..., maxBytes=5*1024*1024, backupCount=3)` and avoid double-writing or bound `ankerctl.log` tightly.
  2. Add a disk-space quota env var for `gcode_archive/` (e.g., `PRINT_HISTORY_ARCHIVE_MAX_MB=1024`), evicting oldest archive files (keeping DB metadata with `archive_relpath=None`) and optionally deduplicating by SHA-256.
  3. Add an option (default `false` on SBCs) to discard raw timelapse JPGs after successful MP4 assembly, batch `.meta` updates (or derive frame count from directory listing on recovery), and cap `.bed` files (e.g., keep last 20 per printer).

---

#### `OPS-07` — `GET /api/snapshot` Mutates Disk and Evicts Archived Timelapse Collections on Every Home Assistant Camera Poll
- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Evidence:**
  - `web/__init__.py:4731-4787`: Every `GET /api/snapshot` spawns `ffmpeg`, then unconditionally calls `timelapse.save_manual_snapshot(temp_path, ...)` (`line 4771`).
  - `web/service/timelapse.py:1134-1160`: `save_manual_snapshot()` creates a new directory under `captures/snapshots/<scope>_manual_snapshot_<ts>/`, copies the JPEG, writes `.meta`, and calls `self._prune_old_snapshot_collections()` (`line 1159`).
  - `web/service/timelapse.py:1108-1132`: `_prune_old_snapshot_collections()` counts **all** snapshot collections (both archived timelapse frame folders AND single manual snapshots) against `self._max_videos` (default `10`) and calls `shutil.rmtree()` on the oldest!
  - `web/service/homeassistant.py:557,564,606,680`: Publishes `GET /api/snapshot` as Home Assistant's MQTT camera `url_template` AND MJPEG integration `still_image_url`.
- **Impact:**
  - Violates HTTP GET idempotency.
  - When Home Assistant is connected (polling `still_image_url` every ~10 seconds while a dashboard is open), **10 polls (~100 seconds) evict and permanently delete ALL archived timelapse snapshot collections**, while hammering the Pi's microSD card with continuous directory create/copy/meta-write/`rmtree` cycles and spawning `ffmpeg` every 10 seconds!
- **Recommendation:**
  1. Do **not** archive snapshots on `GET /api/snapshot` by default (make archival opt-in via `POST /api/snapshot` or explicit `?save=1` from the UI "Take Snapshot" button).
  2. Separate manual-snapshot retention from timelapse-collection retention so manual snapshots never evict print timelapses.

---

#### `OPS-08` — `ExitOnExceptionHandler` Aborts Corrupt-Config Recovery Before Rename and Can Crash Webserver Request Handlers
- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Evidence:**
  - `cli/logfmt.py:37-42`:
    ```python
    class ExitOnExceptionHandler(logging.StreamHandler):
        def emit(self, record):
            super().emit(record)
            if record.levelno == logging.CRITICAL:
                raise SystemExit(127)
    ```
  - `cli/config.py:84-91`:
    ```python
    except (json.JSONDecodeError, UnicodeDecodeError) as err:
        corrupt_path = path.with_name(f"{path.name}.corrupt-{int(datetime.now().timestamp())}")
        log.critical(f"Config file {path} is corrupt ({err}); moving aside to {corrupt_path} and using defaults")
        try:
            path.rename(corrupt_path)
    ```
  - **Command & Output** (`$SCRATCH/vp6/verify_findings.py` test 4):
    ```text
    CRASHED with SystemExit(127)!
    Files in cfg_dir after load(): ['default.json']
    default.json still exists (NOT renamed aside!): True
    ```
  - Additionally, `cli/config.py:245,250,253` (`import_config_from_server`) calls `log.critical(...)`, and `web/config.py:124,157` calls `cli.config.import_config_from_server(...)` from Flask POST routes `/api/ankerctl/config/upload`, `/import-slicer`, and `/login` (`web/__init__.py:3129,3156,3191`). Because `SystemExit` inherits from `BaseException` (not `Exception`), Flask's `except Exception` blocks at `web/__init__.py:3136,3167,3208` **do not catch it** — a bad login upload or transient Anker API error inside the web UI kills the Flask request thread with `SystemExit(127)` (returning an empty/dropped HTTP connection to Caddy -> HTTP 502)!
- **Impact:** A corrupt `default.json` (e.g. after Pi power loss) throws `ankerctl.service` into an infinite `status=127` systemd crash-loop instead of self-healing; failed web UI config imports drop the HTTP connection abruptly.
- **Recommendation:**
  1. Remove `ExitOnExceptionHandler` completely in `webserver` mode (or replace it globally with explicit `raise SystemExit(...)` in CLI commands only).
  2. In `cli/config.py:84-91`, perform `path.rename(corrupt_path)` **before** logging at `ERROR` (not `CRITICAL`) level.

---

#### `OPS-09` — Config Re-Import / Re-Login Silently Wipes User Preferences and `attempt_config_upgrade()` Double-Fails
- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Evidence:**
  - `cli/model.py:226-235` defines 7 user-preference fields on `Config`: `upload_rate_mbps`, `notifications`, `timelapse`, `home_assistant`, `filament_service`, `camera`, `active_printer_index`.
  - `cli/config.py:288-306` (`merge_config_preferences`) only copies `upload_rate_mbps` and `notifications`, dropping the other 5 fields completely!
  - **Command & Output** (`$SCRATCH/vp6/verify_findings.py` test 5):
    ```text
    upload_rate_mbps preserved: True
    notifications preserved: True
    timelapse preserved: False
    home_assistant preserved: False actual: localhost
    filament_service.per_printer preserved: False
    camera.per_printer preserved: False
    active_printer_index preserved: False actual: 0
    ```
  - `cli/config.py:309-323` (`attempt_config_upgrade`): Triggered only when `config.open()` raises `(KeyError, TypeError)` (`ankerctl.py:61-70`), yet line 320 calls `existing = config.load("default", None)` — re-invoking the exact failing `from_dict()`!
  - **Command & Output** (`$SCRATCH/vp6/verify_more.py` test 4):
    ```text
    attempt_config_upgrade: FAILED with KeyError: 'create_time'
    ```
- **Impact:**
  - Whenever an Anker `auth_token` expires and the user re-authenticates via Setup -> Account Login or `ankerctl config login`, **all configured timelapse settings, Home Assistant MQTT settings/tokens, external camera URLs, active printer selection, and per-printer `all_metal_hotend` settings are silently wiped**. (Losing `all_metal_hotend=True` silently clamps nozzle temps back down to 260°C!)
  - Any schema upgrade that relies on `attempt_config_upgrade()` is guaranteed to fail with the original `KeyError`/`TypeError`.
- **Recommendation:**
  1. Preserve `timelapse`, `home_assistant`, `filament_service`, `camera`, and `active_printer_index` in `merge_config_preferences()`.
  2. In `attempt_config_upgrade()`, read raw preferences from the already-loaded `data` dict instead of calling `config.load("default", None)` on the unparseable file.

---

#### `OPS-10` — Inverted Env-Var vs `default.json` Precedence Silently Ignores `.env`, `/etc/ankerctl.env`, and HA Add-on Option Edits
- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Evidence:**
  - `cli/model.py:52-94,108-123,250-272`: `default_timelapse_config()`, `default_home_assistant_config()`, and `default_filament_service_config()` read env vars only as the fallback dict passed to `merge_dict_defaults(data.get(...), defaults)`. Because `merge_dict_defaults` executes `data.get(key, default_value)`, **any key already written into `default.json` permanently shadows environment variables**.
  - On first `config import` / `config login` / `config.modify()` (even automatic PPPP IP persistence!), `Config.to_dict()` serializes the full default dicts into `default.json`.
  - **Command & Output** (`$SCRATCH/vp6/verify_findings.py` test 6):
    ```text
    With TIMELAPSE_ENABLED=true env var, reloaded.timelapse['enabled'] = False
    With HA_MQTT_ENABLED=true env var, reloaded.home_assistant['enabled'] = False
    With HA_MQTT_HOST=<lan-ip> env var, reloaded.home_assistant['mqtt_host'] = localhost
    ```
  - Meanwhile, `ANKERCTL_API_KEY` (`cli/config.py:143`), `UPLOAD_RATE_MBPS` (`cli/util.py:182`), `APPRISE_*` (`apprise_client.py:105-149`), `HA_BASE_URL`, and `HA_TOKEN` (`homeassistant.py:141-142`) implement the **opposite** rule (`Env > Config`).
- **Impact:** Operators editing `/etc/ankerctl.env`, `.env`, or **Home Assistant Add-on Configuration UI options** (`hassio-addon/run.sh`) to enable timelapse, change `TIMELAPSE_INTERVAL_SEC`, enable HA MQTT, or rotate `HA_MQTT_PASSWORD` see **zero effect after restart**, with no log warning explaining that `default.json` shadowed their environment variables.
- **Recommendation:** Standardize precedence across all subsystems: if an environment variable is **explicitly set** (`name in os.environ`), it should override `default.json` (matching `ANKERCTL_API_KEY`, `UPLOAD_RATE_MBPS`, and `APPRISE_*`), and the Web UI should mark env-overridden fields read-only (just as it already does for `PRINTER_INDEX` and `UPLOAD_RATE_MBPS`).

---

#### `OPS-11` — Unprotected `int()`/`float()` Env Parsing and Empty `FLASK_PERMANENT_SESSION_LIFETIME` Crash Startup or Return HTTP 500
- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Evidence:**
  - **18 env vars** cast raw `os.getenv(...)` directly with `int()`/`float()` without `try/except`:
    - `cli/model.py:55,56,71,84-92` (9 vars: `TIMELAPSE_INTERVAL_SEC`, `TIMELAPSE_MAX_VIDEOS`, `HA_MQTT_PORT`, `FILAMENT_MANUAL_SWAP_PREHEAT_TEMP_C`, `FILAMENT_QUICK_MOVE_LENGTH_MM`, `FILAMENT_SWAP_PRIME_LENGTH_MM`, `FILAMENT_SWAP_UNLOAD_LENGTH_MM`, `FILAMENT_SWAP_LOAD_LENGTH_MM`, `FILAMENT_SWAP_HOME_PAUSE_S` / `SETTLE_S`)
    - `web/__init__.py:1135-1148` (7 vars evaluated at **module import time**!)
    - `web/service/history.py:61-62` (2 vars: `PRINT_HISTORY_RETENTION_DAYS`, `PRINT_HISTORY_MAX_ENTRIES`)
  - **Command & Output** (`$SCRATCH/vp6/verify_findings.py` test 7):
    ```text
    TIMELAPSE_INTERVAL_SEC='': CRASH ValueError: invalid literal for int() with base 10: ''
    HA_MQTT_PORT='': CRASH ValueError: invalid literal for int() with base 10: ''
    FILAMENT_MANUAL_SWAP_PREHEAT_TEMP_C='': CRASH ValueError: invalid literal for int() with base 10: ''
    ```
  - `web/__init__.py:288,626-628`: `if "FLASK_PERMANENT_SESSION_LIFETIME" not in os.environ:` checks key presence instead of non-empty valid integer. If an operator leaves `FLASK_PERMANENT_SESSION_LIFETIME=` empty in `/etc/ankerctl.env` or `.env`, `from_prefixed_env()` stores `""` (`str`), causing Flask's session finalizer to raise `TypeError: unsupported type for timedelta seconds component: str` (**HTTP 500**) on every login!
  - **Command & Output** (`$SCRATCH/vp6/verify_more.py` test 5):
    ```text
    File ".../flask/sansio/app.py", line 56, in _make_timedelta
      return timedelta(seconds=value)
    TypeError: unsupported type for timedelta seconds component: str
    Response status: 500
    ```
- **Impact:** A single blank placeholder line in `/etc/ankerctl.env` or `.env` (very common when copying templates) either prevents `ankerctl` from booting at all or breaks all browser logins with HTTP 500.
- **Recommendation:** Route every numeric env var through shared safe helpers (`_env_int` / `_env_float`, already partially implemented at `web/__init__.py:317`) that treat empty/whitespace as unset and log a clear warning on invalid values. Parse `FLASK_PERMANENT_SESSION_LIFETIME` explicitly with `_env_int(..., default=31536000, min_value=60)`.

---

#### `OPS-12` — Docker `CMD --host 0.0.0.0` Silently Overrides `FLASK_HOST`, and `docker-import.sh` Writes to `/root` With `-k` and Leaks `/tmp/login.json`
- **Status:** `CONFIRMED`
- **Severity:** `High`
- **Evidence:**
  - `Dockerfile:63`: `CMD ["/app/ankerctl.py", "webserver", "run", "--host", "0.0.0.0"]`
  - `docker-compose_offline.yaml:54`: `command: ["/app/ankerctl.py", "webserver", "run", "--host", "0.0.0.0"]`
  - `ankerctl.py:797`: `@click.option("--host", default='127.0.0.1', envvar="FLASK_HOST", ...)` — Click CLI options strictly override `envvar`.
  - `docker-import.sh:30-38`:
    - Line 34: `docker cp -L "${name}" ${CONTAINER}:/tmp` copies `user_info` as `/tmp/user_info`, but line 35 hardcodes `/tmp/login.json` -> always fails on eufyMake Studio `user_info`!
    - Line 35: `docker exec -it ${CONTAINER} /app/ankerctl.py -k config import /tmp/login.json` passes `-k` (disables TLS verification), executes as **`root`** (because `Dockerfile` never sets `USER ankerctl`, relying on `entrypoint.sh` `gosu`), writing `default.json` to `/root/.config/ankerctl/default.json` instead of the mounted volume `/home/ankerctl/.config/ankerctl/`, and **never deletes `/tmp/login.json`** after import!
- **Impact:**
  - Under `network_mode: host`, a Docker operator setting `FLASK_HOST=127.0.0.1` in `.env` (expecting localhost-only exposure behind Caddy/Nginx, as instructed in `documentation/install-from-docker.md:69`) silently gets `0.0.0.0:4470` exposed to the entire LAN!
  - `docker-import.sh` is non-functional for `ankerctl` containers (config lands in ephemeral `/root`), disables TLS validation, and leaves plaintext credentials in container `/tmp`.
- **Recommendation:**
  1. Remove `--host 0.0.0.0` from `Dockerfile:63` and `docker-compose_offline.yaml:54`; instead set `ENV FLASK_HOST=0.0.0.0` in `Dockerfile` so `.env` / `-e FLASK_HOST=127.0.0.1` overrides it cleanly.
  2. Fix `docker-import.sh` to copy to a consistent target path, run `docker exec -u ankerctl`, drop `-k`, and `rm -f` the copied credential file in a `trap`/cleanup step.

---

### Medium Findings

#### `OPS-13` — Release Workflow Fails on Fork Branch (`ref: master`), Publishes Without Running Tests, and HA Add-on Pulls Upstream `django1982` Images
- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Evidence:**
  - `.github/workflows/build-and-publish.yml:127-145` (`update-ha-config`): Checks out `ref: master` and runs `git push`. Per `AGENTS.md`, this fork's default branch is `main`, not `master`.
  - `.github/workflows/build-and-publish.yml:13-287`: No `checks` / `pytest` job anywhere in the release workflow; tagging `v*` publishes Docker, HA add-on, PyInstaller binaries, and GitHub Release even if tests fail. Furthermore, `release` (`line 251`) does not depend on `docker-publish` / `ha-docker-publish`, and `docker-publish` (`lines 54-61`) never passes `build-args: GIT_COMMIT=${{ github.sha }}` despite `Dockerfile:29,31` declaring `ARG GIT_COMMIT=unknown`.
  - `hassio-addon/config.yaml:18`: `image: ghcr.io/django1982/ankermake-m5-protocol-ha` (still upstream, even though line 5 was retargeted to `https://github.com/doublegate/ankermake-m5-protocol`).
  - `hassio-addon/Dockerfile:1`: `ARG BUILD_FROM=ghcr.io/django1982/ankermake-m5-protocol:latest` (still upstream).
  - Version drift across manifests (`pyproject.toml:3` = `1.11.0`, `hassio-addon/config.yaml:2` = `1.11.1`, `CHANGELOG.md` top entry = `[1.0.0]` while `[1.11.1]` is at line 126).
- **Impact:** Cutting a release tag `vX.Y.Z` on `doublegate/ankermake-m5-protocol` will fail `update-ha-config`, can publish broken code without test verification, and users installing the HA add-on from `doublegate`'s repo silently run `django1982`'s image (missing all fork fixes such as API-key session binding `2d176d6` and SQLite lock fix `1856632`).
- **Recommendation:** Change `ref: master` -> `ref: main` (or `${{ github.event.repository.default_branch }}`), add a `checks` job prerequisite to `build-and-publish.yml`, pass `GIT_COMMIT=${{ github.sha }}`, update `hassio-addon/config.yaml:18` and `hassio-addon/Dockerfile:1` to `ghcr.io/doublegate/...`, and reconcile version numbers before the next tag.

---

#### `OPS-14` — Home Assistant Add-on Over-Privileged (`full_access: true`), Unmasked Secrets, Hardcoded Watchdog Port, and Startup `chown -R`
- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Evidence:**
  - `hassio-addon/config.yaml:15`: `full_access: true` (grants unrestricted access to all host `/dev/*` hardware devices). The comment claims AppArmor blocks raw UDP broadcast, which is conflated: `host_network: true` already permits UDP LAN broadcast; `full_access: true` exposes raw disks/hardware.
  - `hassio-addon/config.yaml:58-59`: `flask_secret_key: str?` and `ankerctl_api_key: str?` (plaintext in HA UI) vs line 71 `ha_mqtt_password: password?`.
  - `hassio-addon/config.yaml:31`: `watchdog: http://[HOST]:4470/api/health` hardcodes port `4470`, even though `flask_port` is user-configurable (`line 39,57`). Changing `flask_port` causes HA Supervisor to perpetually kill and restart the add-on.
  - `hassio-addon/run.sh:45`: `chown -R ankerctl:ankerctl /data` runs recursively over all captures, snapshots, and logs on every restart (heavy SD-card metadata churn on HAOS Raspberry Pis).
- **Impact:** Excessive container privilege on Home Assistant hosts, credential shoulder-surfing in HA UI, broken watchdog if port is customized, and slow restarts with flash wear.
- **Recommendation:** Remove `full_access: true` (verify UDP broadcast under HA Supervisor; if AppArmor blocks anything, use a minimal profile rather than raw device access), change `flask_secret_key`, `ankerctl_api_key`, and `apprise_key` schema types to `password?`, use `http://[HOST]:[PORT:4470]/api/health` for `watchdog`, and scope `chown` only when ownership mismatches (`find /data ! -user ankerctl ...` or top-level dirs).

---

#### `OPS-15` — Docker Build Hygiene: `bullseye` vs `slim` Base Mismatch, Missing `.dockerignore`, Un-chowned Config Mount, `pip`/`setuptools` in `requirements.txt`, Broken Compose `--build`
- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Evidence:**
  - `Dockerfile:2,21,55`: Stage 1 uses `python:3.11-bullseye` (Debian 11 oldstable/EOL, glibc 2.31) and copies `/usr/local/lib/python3.11/site-packages` raw into Stage 2 `python:3.11-slim` (floating tag: Debian 12 Bookworm glibc 2.36 or Debian 13 Trixie glibc 2.41). Compiled C extensions (`pycryptodomex`, `crcmod`) cross Debian major releases, and Stage 2 inherits `pip==26.2.1` + `setuptools==84.0.0`.
  - `requirements.txt:2,10`: Pins `pip==26.2.1` and `setuptools==84.0.0` as runtime dependencies (`Dockerfile:17-18` runs `pip install --upgrade pip && pip install -r requirements.txt`, upgrading pip then immediately replacing it!).
  - No `.dockerignore` exists (`ls -la "$WT/.dockerignore"` -> `No such file or directory`): `docker build` ships `.git/`, `ankernet_probe.obj`, `tests/`, and any local `.env`, `login.json`, or `offline/mosquitto/certs/*-key.pem` to the Docker daemon.
  - `entrypoint.sh:5-10`: `chown -R ankerctl:ankerctl` touches `/captures` and `/logs` on every start, but **skips `/home/ankerctl/.config/ankerctl`** — host bind-mounts with mismatched UID fail with `PermissionError` on `default.json` / `flask_secret.key` / SQLite DBs.
  - `docker-compose.yaml:3`: Specifies `image: django01982/ankerctl:local` with **no `build: .`**, breaking `docker compose up --build` documented in `docs/agents/configuration.md:124-125` and `README.md:94`.
- **Impact:** ABI drift across base Debian releases, bloated armv7 images (~200–350 MB extra from `ffmpeg` + `pip`/`setuptools`), accidental secret upload into Docker build context, and broken first-run bind-mounts / compose workflow.
- **Recommendation:** Pin both Docker stages to the exact same Debian release (`python:3.11-bookworm` -> `python:3.11-slim-bookworm`), add `.dockerignore` excluding `.git`, `tests`, `offline/mosquitto/certs`, `.env`, `login.json`, `*.obj`, remove `pip`/`setuptools` from `requirements.txt`, add `build: .` to `docker-compose.yaml`, and fix config-dir ownership checks in `entrypoint.sh`.

---

#### `OPS-16` — Thread-Unsafe Config Writes (`tmp-<pid>`), `0644` TOCTOU Window on Secret Files, and Missing `fsync`
- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Evidence:**
  - `cli/config.py:93-98`:
    ```python
    tmp_path = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    tmp_path.write_text(json.dumps(value, default=self._save_json, indent=2) + "\n")
    tmp_path.chmod(0o600)
    os.replace(tmp_path, path)
    ```
    - All threads in the Werkzeug webserver share one PID -> concurrent `config.save("default", ...)` calls (e.g. PPPP `persist_printer_ip` + Web UI settings POST) race on the exact same `default.json.tmp-<pid>` filename, risking corrupted JSON or `FileNotFoundError` on `os.replace()`.
    - `write_text()` creates the file under default umask (`0644`) **before** `chmod(0o600)` (brief TOCTOU window; mitigated while parent dir stays `0o700`, `cli/config.py:41`).
    - No `fsync()` on the temp file or parent directory before `os.replace()`.
  - `web/__init__.py:5776-5781` (`flask_secret.key`): Same `write_text()` before `chmod(0o600)`, non-atomic, no `fsync`; if `flask_secret.key` exists but is 0 bytes (e.g. Pi power cut before flush), `persisted or token(24)` silently falls back to an **ephemeral** secret on every restart without rewriting the file!
  - `web/__init__.py:1461-1463,1475` (`filament_swap_commands.json`): Non-atomic `write_text()` + `chmod(0o600)` after write.
- **Impact:** On a Raspberry Pi 3B prone to unexpected power loss, lack of `fsync` on `default.json` and `flask_secret.key` can produce 0-byte files on reboot (forcing ephemeral sessions or corrupt-config crash loops per `OPS-08`). Concurrent thread writes can corrupt `default.json`.
- **Recommendation:** Implement a single `atomic_write_secret(path, text)` helper using `tempfile.NamedTemporaryFile(dir=path.parent, delete=False)` (created `0600` atomically by `mkstemp` with unique per-call filename), `f.flush(); os.fsync(f.fileno())`, `os.replace()`, and directory `fsync`, protected by a per-config `threading.RLock`. If `flask_secret.key` is empty, atomically regenerate and persist it.

---

#### `OPS-17` — Timelapse Assembly (`ffmpeg libx264` Uncapped Threads / 120s Timeout) and `FLASK_HOST`/`FLASK_PORT` Desync
- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Evidence:**
  - `web/service/timelapse.py:1289-1301`: Runs `ffmpeg ... -c:v libx264 -pix_fmt yuv420p -movflags +faststart <output_path>` with `timeout=120`, **no `-preset`**, and **no `-threads` cap**. Default `libx264` uses `medium` preset and auto-threads (6 threads on a 4-core Pi 3B).
  - `web/service/timelapse.py:820-823` and `web/service/homeassistant.py:553-558,587-590`: Resolve local server address from `os.getenv("FLASK_HOST")`/`os.getenv("FLASK_PORT")` instead of `app.config["host"]`/`app.config["port"]`.
    - If launched with `--port 5000` (without `FLASK_PORT`), timelapse snapshots fail against `:4470`.
    - In `homeassistant.py:554-558,588-590`, when `FLASK_HOST=0.0.0.0` (Docker default), HA receives `http://127.0.0.1:4470/api/snapshot` and `http://127.0.0.1:4470/api/camera/stream` — unreachable if Home Assistant runs on a different host!
    - Also `homeassistant.py:603` embeds raw `api_key` into URL without `urllib.parse.quote()` and `homeassistant.py:682` hardcodes `"verify_ssl": False`.
- **Impact:** On a Pi 3B, assembling a multi-hour 720p timelapse with default `libx264 medium` saturates all 4 Cortex-A53 cores (thermal throttling, ~150–300 MB RAM) and frequently exceeds the 120s timeout — deleting the partial MP4 while leaving hundreds of raw JPGs behind. Remote HA instances receive broken `127.0.0.1` camera URLs.
- **Recommendation:** Pass `-preset veryfast -threads 2` (configurable via env, e.g. `TIMELAPSE_FFMPEG_PRESET` / `TIMELAPSE_FFMPEG_THREADS` / `TIMELAPSE_ASSEMBLE_TIMEOUT_SEC`, default 300–600s for SBCs). Read internal loopback port from `app.config.get("port")`, and introduce an explicit `ANKERCTL_EXTERNAL_URL` (e.g. `https://<pi-host>.<tailnet>.ts.net`) for Home Assistant camera URLs.

---

#### `OPS-18` — Missing Systemd Unit Template, No Backup/Export Path, SQLite WAL Hot-Copy Hazards & `FilamentStore` Drift
- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Evidence:**
  - `find "$WT" -name "*.service"` returns **zero files** — no canonical systemd unit template exists in the repo.
  - Both `history.db` (`web/service/history.py:114-115`) and `filament.db` (`web/service/filament.py:311-312`) run in `PRAGMA journal_mode=WAL` + `PRAGMA synchronous=NORMAL`, with persistent unclosed connections (`OPS-03`) and **no backup/export CLI command or API endpoint** (`sqlite3.Connection.backup()` or `VACUUM INTO`).
  - `web/service/filament.py:318-328`: `FilamentStore._connect()` does **not** acquire `self._lock` (unlike `PrintHistory._connect()` fixed in commit `1856632`). Currently all callers wrap `_connect()` in `with self._lock:`, making it a latent regression risk if a background thread or future caller invokes `_connect()` directly.
  - `web/service/filament.py:422-432`: `_migrate_schema()` catches and ignores per-column `ALTER TABLE` exceptions (`lines 429-430`) yet unconditionally executes `PRAGMA user_version = 1` (`line 432`), permanently skipping any failed migration on subsequent boots.
  - `web/service/history.py:165-205` & `filament.py:381-434`: Forward-only `user_version` checks (`if version >= _CURRENT_SCHEMA_VERSION: return`) tolerate downgrade to older code only when old queries use explicit columns (note `filament.py:451` uses `SELECT *`, whereas `history.py:47` uses explicit `_HISTORY_COLUMNS`), and neither performs a pre-migration backup.
- **Impact:** Operators backing up `~/.config/ankerctl/` via `cp`/`rsync`/`tar` while `ankerctl.service` is running risk copying a stale or inconsistent `history.db`/`filament.db` if `-wal`/`-shm` change mid-copy. Failed schema migrations silently leave missing columns behind.
- **Recommendation:**
  1. Ship a hardened `packaging/systemd/ankerctl.service.example` (with `EnvironmentFile=/etc/ankerctl.env`, `KillSignal=SIGINT` until `SIGTERM` fix lands, `MemoryMax=512M`, `Restart=on-failure`, `RestartSec=5`, `UMask=0077`).
  2. Add an `ankerctl config backup <dest>` CLI command (and/or admin endpoint) using SQLite's online `.backup()` API + atomic snapshot of `default.json`, `api_key.json`, `flask_secret.key`, and `filament_swap_commands.json`.
  3. Hold `self._lock` inside `FilamentStore._connect()` (mirroring `1856632`), and abort setting `user_version` if any `ALTER TABLE` fails.

---

#### `OPS-19` — Offline Mosquitto Stack Exposes Anonymous Listener on `0.0.0.0:8789` With `0644` Private Keys and 1-Year Cert Expiry
- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Evidence:**
  - `offline/mosquitto/config/mosquitto.conf:1,7`: `listener 8789` + `allow_anonymous true`, deployed with `network_mode: host` (`docker-compose_offline.yaml:27`), binding `0.0.0.0:8789` across all host interfaces.
  - `offline/setup-certs.sh:32`: `chmod 644 server-cert.pem server-key.pem ca-cert.pem` makes **`server-key.pem` world-readable** (`0644`); `ca-key.pem` (line 16) is created under default umask (typically `0644` too!).
  - `offline/setup-certs.sh:10-13,29`: Server cert is valid for only `365` days (`-days 365`) while CA is valid `3650` days; script refuses to renew if `server-cert.pem` exists and provides no expiry check.
- **Impact:** Any host on the LAN can connect anonymously to the offline MQTT broker (note: Anker payloads are AES-256-CBC encrypted with `mqtt_key`, limiting command forgery, but attackers can observe encrypted traffic, flood topics, or DoS the printer/ankerctl). Any local user can read the TLS private keys (`server-key.pem` / `ca-key.pem`). Offline MQTT breaks silently after 365 days.
- **Recommendation:** Set `chmod 600 ca-key.pem` and `chmod 640 server-key.pem` (owned by Mosquitto UID/GID `1883`), document firewalling port 8789 to printer + host IPs (or enabling Mosquitto `password_file` matching `eufy_<user_id>`), add a `--renew` mode to `setup-certs.sh`, and disable `log_type all` in favor of `log_type warning` / `error`.

---

#### `OPS-20` — Configuration Surface Drift: 23 Undocumented Vars in `.env.example`, Dead `ANKERCTL_PRINT_CONTROLS`, 5 Bool Parsers, and `sd` Quality Conflict
- **Status:** `CONFIRMED`
- **Severity:** `Medium`
- **Evidence:**
  - `README.md:186` states *"`.env.example` is the authoritative list — it documents every variable with its default"*, yet `$SCRATCH/vp6/reconcile_env.py` confirms **23 live env vars are missing** from `.env.example` (`PRINTER_INDEX`, `FLASK_PERMANENT_SESSION_LIFETIME`, `ANKERCTL_MQTT_CA_CERT`, `HA_BASE_URL`, `HA_TOKEN`, `UPLOAD_MAX_FORM_MEMORY_KB`, `UPLOAD_MAX_FORM_PARTS`, `ANKERCTL_CONSOLE_BUFFER_LINES`, `ANKERCTL_PRINTER_ALERT_BUFFER_SIZE`, and all 14 `FILAMENT_*` vars), and `.env.example` is written in German while the rest of the repo is English.
  - `ANKERCTL_PRINT_CONTROLS=1` (`.env.example:62`) is **completely dead** (0 occurrences in code).
  - `FLASK_PERMANENT_SESSION_LIFETIME` is missing from both `.env.example` and `docs/agents/configuration.md`.
  - **5 inconsistent boolean parsers** across the codebase:
    1. `web/__init__.py:5833,5839` (`ANKERCTL_DEV_MODE`): `.lower() == "true"` ONLY (`1`/`yes`/`on` silently fail!).
    2. `cli/model.py:54,57,69,83`: `.lower() in ("true", "1", "yes")`.
    3. `web/timelapse_settings.py:17` & `web/__init__.py:1280`: `in ("true", "1", "yes", "on")`.
    4. `apprise_client.py:12` & `web/notifications.py:35`: `{"1", "true", "yes", "on", "y", "t"}`.
    5. `cli/util.py:130`: `{"true", "True", "1"}`.
  - **Doc/Code Conflicts:**
    - `APPRISE_SNAPSHOT_QUALITY`: `docs/agents/configuration.md:65` advertises `'sd' (848x480)`, but `web/notifications.py:25-28` only defines `{"hd": (1280, 720), "fhd": (1920, 1080)}` (`sd` silently falls back to `hd`).
    - `TIMELAPSE_CAPTURES_DIR`: `.env.example:93` & `configuration.md:79` state default `/captures`, whereas code defaults to `<config_root>/captures` (`cli/model.py:58-61`).
    - `FLASK_SECRET_KEY`: `.env.example:22-25`, `README.md:196`, and `hassio-addon/README.md:29` still claim sessions reset on restart without it, contradicting `flask_secret.key` persistence (`web/__init__.py:5775-5781`).
- **Impact:** Operators setting `ANKERCTL_DEV_MODE=1` (matching `ANKERCTL_PRINT_CONTROLS=1` in `.env.example`) wonder why Debug mode never activates; Docker operators leaving `TIMELAPSE_CAPTURES_DIR` unset store videos in the config volume instead of `captures_vol`; `APPRISE_SNAPSHOT_QUALITY=sd` silently produces 720p images.
- **Recommendation:** Centralize env parsing in a single `cli/env.py` module (`env_bool`, `env_int`, `env_float`), delete `ANKERCTL_PRINT_CONTROLS`, add `sd` to `web/notifications.py:_SNAPSHOT_SIZES` (or remove from docs), align `TIMELAPSE_CAPTURES_DIR` default/docs, and regenerate `.env.example` (in English) from the canonical registry.

---

### Low / Informational Findings

#### `OPS-21` — CI Matrix Omits Production Python 3.11, Pins Stale `pytest==8.4.2`, and Dependabot Skips Docker
- **Status:** `CONFIRMED`
- **Severity:** `Low`
- **Evidence:**
  - `.github/workflows/ci.yml:31-33`: Matrix tests only Python `"3.10"` and `"3.13"`, omitting `"3.11"` (the exact version used by `Dockerfile`, PyInstaller release builds, and the Raspberry Pi 3B Bookworm host!).
  - `.github/workflows/ci.yml:54`: Installs `pytest==8.4.2` inline, ignoring `requirements-dev.txt:2` which Dependabot bumped to `pytest==9.1.1`.
  - `.github/workflows/ci.yml:59-69`: `docker-build` only builds `amd64`, never runs a container startup/healthcheck smoke test, and never builds `hassio-addon/Dockerfile`.
  - `.github/dependabot.yml`: Tracks `pip` and `github-actions`, but **not** `docker` (`Dockerfile`, `docker-compose*.yaml`, `hassio-addon/Dockerfile`).
- **Impact:** Python 3.11 regressions or Docker runtime/entrypoint/armv7 breakages can slip past PR CI and only surface on release tags or the live Pi 3B.
- **Recommendation:** Add `"3.11"` (and `"3.12"`) to `ci.yml`, install from `requirements-dev.txt`, add a container smoke test (`docker run ... /api/health`), and add a `docker` ecosystem entry to `.github/dependabot.yml`.

---

#### `OPS-22` — Bundled 100-Year Self-Signed MQTT Certificate Pinning Fragility, `paho-mqtt` `VERSION1` Deprecation, and Unbounded Region-Probe Socket Timeout
- **Status:** `CONFIRMED`
- **Severity:** `Low`
- **Evidence:**
  - `openssl x509 -noout -text -in "$WT/ssl/ankermake-mqtt.crt"` confirms:
    - Self-signed leaf cert (`Issuer == Subject: C=CN, ST=Shenzhen, O=ankermake, CN=*.ankermake.com`), RSA 2048-bit, `sha256WithRSAEncryption`, SAN `DNS:ankermake.com, DNS:*.ankermake.com`, valid `Jun 17 2022` to `May 24 2122` (100 years).
    - No `Basic Constraints` extension (`x509_ca: 0` in `ctx.cert_store_stats()`) and no `keyCertSign` Key Usage. (`openssl verify -x509_strict -CAfile cert cert` currently returns `OK` when matched directly as trust anchor, verified in `$SCRATCH/vp6/verify_more.py` test 1.)
  - `libflagship/mqttapi.py:80-84`: Hard-pins this single cert via `ssl.create_default_context(cafile=str(ca_cert))` unless `ANKERCTL_MQTT_CA_CERT` or `-k` is passed.
  - `libflagship/mqttapi.py:76`: Calls `mqtt.Client()` without `CallbackAPIVersion.VERSION1` under `paho-mqtt==2.1.0`, emitting `DeprecationWarning: Callback API version 1 is deprecated` (verified in `$SCRATCH/vp6/verify_more.py` test 2; will break on `paho-mqtt` 3.0).
  - `libflagship/httpapi.py:238-248`: `_measure_host_connect_time()` opens a TCP socket with **no timeout** (`s.settimeout()` not called), potentially blocking `guess_region()` for ~127s if one region host drops packets.
- **Impact:** If Anker/eufyMake rotates its MQTT broker cert (likely during eufyMake infrastructure consolidation), all cloud-connected `ankerctl` instances break simultaneously until updated or switched to `-k`. Future `paho-mqtt` 3.x upgrade breaks `libflagship/mqttapi.py`.
- **Recommendation:** Document `ANKERCTL_MQTT_CA_CERT` prominently for cert rotation recovery; pass `paho_mqtt.CallbackAPIVersion.VERSION1` (or migrate to `VERSION2`) in `libflagship/mqttapi.py:76`; add `s.settimeout(5.0)` in `libflagship/httpapi.py:239`.

---

#### `OPS-23` — PyInstaller Packaging Gaps and 966 KB Windows COFF Binary Shipped in Source Release Archives
- **Status:** `CONFIRMED`
- **Severity:** `Low`
- **Evidence:**
  - `packaging/pyinstaller/ankerctl.spec` and `.github/workflows/build-and-publish.yml:175-247`:
    - Builds only `linux-amd64`, `windows-amd64`, `macos-amd64`, `macos-arm64` (no `linux-arm64`/`linux-armv7`).
    - Smoke test (`line 222`) only executes `./dist/ankerctl/ankerctl --help` — since `import web` is lazy (`ankerctl.py:801`), broken Flask/template/hiddenimport bundling in `web/` is **never detected** by the smoke test!
    - Does not bundle `ffmpeg` (timelapse/snapshots silently degrade unless installed separately).
  - `ankernet_probe.obj` (966 KB, `x86-64 COFF object file, not stripped, 12202 symbols`) is committed in the repository root and packaged into `ankerctl-<ver>.zip` and `.tar.gz` by `.github/workflows/build-and-publish.yml:161-166`.
- **Impact:** Untested web-server startup in PyInstaller release bundles; bloated source archives shipping an unreferenced reverse-engineering object file.
- **Recommendation:** Extend the PyInstaller smoke test to import `web` and verify `GET /api/health` (via Flask test client or ephemeral port), and remove or exclude `ankernet_probe.obj` from source archives (and git HEAD if no longer needed).

---

#### `OPS-24` — Headless Server Misbehavior of `advanced/open` (`xdg-open`) and State-Mutating `GET /api/ankerctl/server/reload`
- **Status:** `CONFIRMED`
- **Severity:** `Info`
- **Evidence:**
  - `web/__init__.py:1538-1547,3771-3790`: `POST /api/settings/filament-service/advanced/open` executes `subprocess.Popen(["xdg-open", str(path)])` on the **server host**. On a headless Pi 3B (`systemd`) or Docker container, `xdg-open` either fails or spawns an orphaned background helper with no `$DISPLAY`.
  - `web/__init__.py:3213-3258`: `/api/ankerctl/server/reload` restarts all background services via a **`GET`** route (guarded by `_PROTECTED_GET_PATHS`, so authenticated, but violates REST safety and can be triggered by link prefetching/browser history navigation).
- **Impact:** Confusing 500 error or orphan process when clicking "Open Advanced Config" on a headless Pi; accidental service restart if a user revisits `/api/ankerctl/server/reload` in browser history.
- **Recommendation:** Hide or disable server-side `xdg-open` when no GUI display is present (`$DISPLAY`/`$WAYLAND_DISPLAY` unset on Linux) and expose an in-browser JSON editor or download/upload instead; migrate `/api/ankerctl/server/reload` to `POST` (keeping a deprecated redirect/405).

---

## 6. Prioritized Remediation Roadmap for the Live Pi 3B Host

### Immediate Operator Mitigations (No Code Changes Required, Deployable Today on `octopi`)
1. **Set `FLASK_SESSION_COOKIE_SECURE=true`** in `/etc/ankerctl.env` (already supported via `from_prefixed_env()`, secures the 365-day cookie over HTTPS Caddy).
2. **Set `UPLOAD_MAX_MB=128`** in `/etc/ankerctl.env` to guard against accidental >150 MB OOM kills until `OPS-02` is fixed.
3. **Add `KillSignal=SIGINT`, `TimeoutStopSec=15`, `MemoryMax=512M`, `UMask=0077`** to `/etc/systemd/system/ankerctl.service` so `systemctl restart` triggers `ServiceManager.atexit()` cleanly (`OPS-03`).
4. **Do NOT enable `ANKERCTL_LOG_DIR`** on the Pi SD card until `RotatingFileHandler` is added (`OPS-06`); rely on `journald` (with `SystemMaxUse=` cap).
5. **Back up `~/.config/ankerctl/` safely** using `sqlite3 ~/.config/ankerctl/history.db ".backup /tmp/history.bak"` (same for `filament.db`) rather than raw `cp` while `ankerctl.service` is running (`OPS-18`).

### High-Priority Fork Code Fixes
1. **`OPS-01`** (`history.py`, `filament.py`): Narrow corruption catch + rename aside instead of `os.unlink`.
2. **`OPS-02`** (`cli/util.py`, `web/service/filetransfer.py`): Fix $O(N^2)$ `split_chunks` with `memoryview` + single-pass G-code metadata scan.
3. **`OPS-03`** (`web/__init__.py`, `web/lib/service.py`, `web/service/mqtt.py`): Install `SIGTERM` handler, add shutdown timeouts, close SQLite DBs & MQTT client cleanly.
4. **`OPS-04`** (`web/__init__.py`, `cli/logfmt.py`, `web/notifications.py`, `web/camera.py`, `apprise_client.py`, `httpapi.py`): Redact `?apikey=`, `/notify/<key>`, and `user_id` across all loggers & switch Apprise snapshot to `X-Api-Key` header.
5. **`OPS-08` + `OPS-09` + `OPS-10` + `OPS-11`**: Remove `ExitOnExceptionHandler` in webserver mode, preserve all 7 config preference groups in `merge_config_preferences()`, fix `attempt_config_upgrade()`, normalize env precedence and safe numeric parsing.
6. **`OPS-05` + `OPS-06` + `OPS-07`**: Opt-in `ProxyFix`, `RotatingFileHandler`, `gcode_archive` byte quota, decouple `GET /api/snapshot` from disk archival.
7. **`OPS-12` + `OPS-13` + `OPS-14` + `OPS-15`**: Fix Docker `CMD` host override, `.dockerignore`, base-image parity, HA add-on image URL & `full_access`, and release workflow `ref: main` + test gate.

---

## 7. Limitations

- **Live Host Isolation:** Per audit rules, the live Raspberry Pi 3B (`octopi`), `/etc/systemd/system/ankerctl.service`, `/etc/ankerctl.env`, `/etc/caddy/Caddyfile`, and real printers/brokers were not queried directly. Live Pi configuration facts are grounded solely in `docs/operations/authentication-and-sessions.md` and `docs/operations/caddy-and-slicer-access.md`.
- **Docker / QEMU / PyInstaller Execution:** Container builds and PyInstaller freezing were not executed on the audit host; Docker/HA/CI/PyInstaller findings are derived from static inspection of `Dockerfile`, `entrypoint.sh`, `docker-import.sh`, `docker-compose*.yaml`, `hassio-addon/*`, `packaging/pyinstaller/ankerctl.spec`, and `.github/workflows/*`.
- **Pi 3B Memory / Timing Figures:** The 20 MB G-code benchmark (`OPS-02`) was measured directly on the audit workstation (x86_64 i9-10850K, Python 3.11.15 `tracemalloc`); Pi 3B wall-clock stall estimates are extrapolated from $O(N^2)$ copy volume and Cortex-A53 memory bandwidth, while RAM amplification (~6.5×) is architecture-independent (slightly lower pointer overhead on 32-bit `armv7l`, still ~4.5–5.5×).
