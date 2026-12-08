# Viewpoint 3: Security Audit — Adversarial Defensive Review (`SEC-`)

**Target:** `doublegate/ankermake-m5-protocol` (`ankerctl`) at commit `2d176d6f8fd99fe448cf745c53fee084c4bcfaf3`  
**Audit Date:** 2026-11-28  
**Deployment Context Reviewed:** Raspberry Pi 3B (1 GB RAM, ARMv7l, Python 3.11.2), `127.0.0.1:4470` behind Caddy HTTPS on Tailscale (`https://<pi-host>.<tailnet>.ts.net`), Caddy `basic_auth` exempting `/api/version` and `/api/files/local` (`docs/operations/authentication-and-sessions.md`, `docs/operations/caddy-and-slicer-access.md`).  
**Scope & Method:** Read-only source analysis, local Flask `test_client()` verification against mocked services (zero live printer/cloud traffic), plus automated SAST/SCA/secret/shell scans (`osv-scanner`, `pip-audit`, `bandit`, `semgrep`, `gitleaks`, `shellcheck`).

---

## Executive Summary

The fork has made genuine security progress since upstream baseline adoption — notably session-cookie binding to the active API key via HMAC-SHA256 (`2d176d6`), open-redirect hardening in `_safe_same_site_redirect_target`, constant-time key comparisons (`secrets.compare_digest` / `hmac.compare_digest`), parameterized SQLite queries, and explicit `_PROTECTED_GET_PATHS` coverage for 26 sensitive GET endpoints.

However, this audit identified **17 actionable security findings** (**1 Critical**, **6 High**, **8 Medium**, **2 Low**) plus **1 Informational** protocol-constraint summary. The highest-impact exposures cluster around five systemic issues:

1. **Stored & Reflected DOM XSS with Key Escalation (`SEC-01`, Critical):** `web/service/filament.py` stores arbitrary HTML strings in unvalidated numeric columns (`filament_diameter`) rendered raw into `tr.innerHTML`; `static/ankersrv.js:escapeHtml()` omits quote escaping (`"`/`'`) across multiple attribute sinks (`p.color`, printer filenames, history names); proxied thumbnails reflect arbitrary upstream `Content-Type` (`text/html`, `image/svg+xml`); CSP permits `script-src 'self' 'unsafe-inline'`; and `GET /api/settings/camera` hands back the plaintext `ANKERCTL_API_KEY`.
2. **Same-Site CSRF & CSWSH Across Tailscale Siblings (`SEC-02`, High):** The Public Suffix List lists `ts.net` (not `*.ts.net`), making `<tailnet>.ts.net` the eTLD+1 site. Sibling tailnet hosts (`*.<tailnet>.ts.net`) are **same-site** to `<pi-host>.<tailnet>.ts.net`, so browsers attach the 365-day `SameSite=Strict` session cookie to cross-origin form POSTs — including Caddy-exempt `POST /api/files/local` (`multipart/form-data`, starts physical prints) — and to all 5 WebSockets (`/ws/*`), which perform zero `Origin` validation.
3. **Multi-Vector SSRF & Local File Read (`SEC-03`, High) + Arbitrary Timelapse Directory Targeting (`SEC-04`, High):** Four outbound fetchers (`_fetch_remote_image`, external camera `ffmpeg` lacking `-protocol_whitelist`, Home Assistant `urllib.request.urlopen` allowing `file://`, and `AppriseClient`) lack private/loopback/metadata IP blocking and redirect restrictions. Separately, `POST /api/settings/timelapse` accepts any filesystem path for `output_dir`, which is subsequently targeted by file reads, writes, and recursive `shutil.rmtree()`.
4. **Unauthenticated Metadata Disclosure & Active Printer Probing (`SEC-05`, High):** Despite `_PROTECTED_GET_PATHS` shielding `/api/printers` and `/api/settings/camera`, unauthenticated `GET /` renders account email, partial tokens, printer serial numbers, LAN IPs, Wi-Fi MACs, P2P DUIDs, hosts, and `ankerctl_root` directly into HTML. Additionally, `GET /api/files/printer` (live MQTT printer storage probe) and `GET /api/printer/alerts` are absent from `_PROTECTED_GET_PATHS`.
5. **Pre-Auth 10 GB Socket-Drain DoS on Caddy-Exempt `POST /api/files/local` (`SEC-06`, High) & Windows `.bat` Command Injection (`SEC-07`, High):** Running Flask's development server (`app.run()`) exposes Werkzeug's `WSGIRequestHandler.run_wsgi` `finally:` loop, which drains up to 10 GB per unauthenticated rejected request in 10 MB RAM chunks with no socket read timeout and unbounded thread-per-connection — enabling OOM on the 1 GB Pi 3B without Caddy `basic_auth`. In parallel, `_build_windows_launcher_bat` emits unquoted `echo %ANKERCTL_DIR%`, enabling `cmd.exe` command injection.

| Severity | Count | IDs |
|---|---|---|
| Critical | 1 | `SEC-01` |
| High | 6 | `SEC-02`, `SEC-03`, `SEC-04`, `SEC-05`, `SEC-06`, `SEC-07` |
| Medium | 8 | `SEC-08`, `SEC-09`, `SEC-10`, `SEC-11`, `SEC-12`, `SEC-13`, `SEC-14`, `SEC-15` |
| Low | 2 | `SEC-16`, `SEC-17` |
| Info | 1 | `SEC-18` |

---

## 1. Complete Route & WebSocket AuthN/AuthZ Matrix

Enumerated programmatically from `web.app.url_map` with `ANKERCTL_DEV_MODE=true` (**93 total URL rules**: 87 HTTP app routes, 5 WebSocket routes, 1 Flask `/static/` route) and verified with unauthenticated Flask `test_client()` probes while `ANKERCTL_API_KEY` was configured and a supported printer was loaded.

**Global Hook Order (`web/__init__.py`):**
1. `_require_printer_for_control()` (`L6052`) — returns `503` on `/api/printer/`, `/api/files/`, `/api/filaments*` if `login` is False (**runs before auth**).
2. `_block_unsupported_device()` (`L6064`) — returns `503` on the same prefixes if requested printer is unsupported (**runs before auth**).
3. `_check_api_key()` (`L6111`) — enforces auth on all non-`GET`/`HEAD`/`OPTIONS` methods, exact matches in `_PROTECTED_GET_PATHS` (`L6001-6037`), `/api/debug/*`, `/api/timelapse/*`, `/api/timelapse-snapshot/*`, and `/api/history/*/thumbnail`.

**Path Normalization / Trailing-Slash Verification:** All tested trailing-slash variants (`/api/printers/`, `/api/timelapses/`, `/api/history/1/thumbnail/`, `/api/ankerctl/server/reload/`) returned `404` under Flask/Werkzeug's default `strict_slashes=True`; `/api/debug/state/` returned `401` (prefix-matched). No trailing-slash bypass exists.

| Route | Methods | Auth Enforcement | Protected When Key Set? | Unauth Probe Status | Notes / Gaps |
|---|---|---|---|---|---|
| `/` | `GET` | None (exempt GET) | **No** | `200` | **GAP (`SEC-05`):** Renders `anker_config` (email, partial tokens, SN, IP, MAC, DUID, hosts) & `ankerctl_root` in HTML |
| `/static/<path:filename>` | `GET` | None (static exempt) | No | `200`/`404` | Intended; serves vendored JS + `.map` sourcemaps (`SEC-15`) |
| `/video` | `GET` | Inline in handler (`L2821`) | Yes | `401` | Also accepts `?apikey=`; leaks key in Werkzeug logs (`SEC-08`) |
| `/api/health` | `GET` | None (exempt GET) | No | `200` | Intended liveness probe (`{"status":"ok"}`) |
| `/api/version` | `GET` | None (exempt GET) | No | `200` | **GAP (`SEC-10`):** Caddy-exempt; `?apikey=` acts as oracle & mints 365-day session cookie |
| `/api/files/printer` | `GET` | **None (missing from set)** | **No** | **`200`** | **GAP (`SEC-05`):** Omitted from `_PROTECTED_GET_PATHS`; triggers live MQTT probe & leaks stored filenames |
| `/api/printer/alerts` | `GET` | **None (missing from set)** | **No** | **`200`** | **GAP (`SEC-05`):** Omitted from `_PROTECTED_GET_PATHS`; leaks live printer alerts & printer names |
| `/api/ankerctl/config/import-slicer` | `POST` | `_check_api_key` (write) | Yes | `401` | Form POST; same-site CSRF risk (`SEC-02`) |
| `/api/ankerctl/config/login` | `POST` | `_check_api_key` (write) | Yes | `401` | Form POST; same-site CSRF (`SEC-02`); `log.critical` crash path (`SEC-17`) |
| `/api/ankerctl/config/upload` | `POST` | `_check_api_key` (write) | Yes | `401` | Multipart buffers up to 512 MB before 8 MB check (`SEC-06`); same-site CSRF (`SEC-02`) |
| `/api/ankerctl/config/upload-rate` | `POST` | `_check_api_key` (write) | Yes | `401` | Form POST; same-site CSRF (`SEC-02`) |
| `/api/ankerctl/server/reload` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | **GAP (`SEC-12`):** State-changing `GET` (restarts all services); same-site CSRF |
| `/api/camera/frame` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Invokes `ffmpeg` (`SEC-03`, `SEC-08`); leaks `str(exc)` (`SEC-17`) |
| `/api/camera/stream` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Invokes `ffmpeg` without `-protocol_whitelist` (`SEC-03`, `SEC-08`) |
| `/api/console/logs` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | **GAP (`SEC-08`):** Exposes unredacted `?apikey=` from Werkzeug access logs |
| `/api/debug/bed-leveling` | `GET` | Prefix `/api/debug/` | Yes | `401` | Dev mode only (`ANKERCTL_DEV_MODE=true`); sends `M420 V` |
| `/api/debug/config` | `POST` | `_check_api_key` (write) | Yes | `401` | Dev mode only; toggles verbose MQTT payload logging |
| `/api/debug/logs` | `GET` | `_PROTECTED_GET_PATHS` + prefix | Yes | `401` | Dev mode only; lists `*.log` in `_log_dir` |
| `/api/debug/logs/<filename>` | `GET` | Prefix `/api/debug/` | Yes | `401` | **GAP (`SEC-17`):** No `.log` suffix check; leaks `str(e)` on 500; exposes `?apikey=` in `ankerctl.log` |
| `/api/debug/printer-report/<name>` | `GET` | Prefix `/api/debug/` | Yes | `401` | Dev mode only; allowlisted report names; leaks `str(exc)` |
| `/api/debug/services` | `GET` | `_PROTECTED_GET_PATHS` + prefix | Yes | `401` | Dev mode only |
| `/api/debug/services/<name>/restart` | `POST` | `_check_api_key` (write) | Yes | `401` | Dev mode only |
| `/api/debug/services/<name>/test` | `POST` | `_check_api_key` (write) | Yes | `401` | Dev mode only |
| `/api/debug/simulate` | `POST` | `_check_api_key` (write) | Yes | `401` | Dev mode only; injects fake MQTT/history/Apprise events |
| `/api/debug/state` | `GET` | `_PROTECTED_GET_PATHS` + prefix | Yes | `401` | Dev mode only |
| `/api/filaments` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Pre-auth `503` leak (`SEC-12`) |
| `/api/filaments` | `POST` | `_check_api_key` (write) | Yes | `401` | **GAP (`SEC-01`):** Stores unsanitized `filament_diameter` & unquoted `color` (Stored XSS) |
| `/api/filaments/<int:profile_id>` | `PUT` | `_check_api_key` (write) | Yes | `401` | Same Stored XSS injection surface (`SEC-01`) |
| `/api/filaments/<int:profile_id>` | `DELETE` | `_check_api_key` (write) | Yes | `401` | Pre-auth `503` leak (`SEC-12`) |
| `/api/filaments/<int:profile_id>/apply` | `POST` | `_check_api_key` (write) | Yes | `401` | Clamps nozzle/bed temp server-side (good) |
| `/api/filaments/<int:profile_id>/duplicate` | `POST` | `_check_api_key` (write) | Yes | `401` | Pre-auth `503` leak (`SEC-12`) |
| `/api/filaments/service/move` | `POST` | `_check_api_key` (write) | Yes | `401` | Clamps temp & length (good) |
| `/api/filaments/service/preheat` | `POST` | `_check_api_key` (write) | Yes | `401` | Clamps nozzle temp (good) |
| `/api/filaments/service/swap` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Exposes active swap token |
| `/api/filaments/service/swap/cancel` | `POST` | `_check_api_key` (write) | Yes | `401` | Token check optional if omitted (`L5426`) |
| `/api/filaments/service/swap/confirm` | `POST` | `_check_api_key` (write) | Yes | `401` | Token check optional if omitted (`L5351`) |
| `/api/filaments/service/swap/start` | `POST` | `_check_api_key` (write) | Yes | `401` | Clamps temp & lengths |
| `/api/files/local` | `POST` | `_check_api_key` (write) | Yes | `401` | **GAPS (`SEC-02`, `SEC-06`, `SEC-10`):** Caddy-exempt; pre-auth 10 GB Werkzeug drain DoS; same-site CSRF print-start; 512 MB RAM amplification |
| `/api/files/printer/print` | `POST` | `_check_api_key` (write) | Yes | `401` | Validates `/tmp/udisk/` or `/usr/data/local/model/` prefix |
| `/api/files/printer/thumbnail` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | **GAPS (`SEC-01`, `SEC-03`):** SSRF + redirects + unbounded read + arbitrary `Content-Type` XSS |
| `/api/history` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Protected |
| `/api/history` | `DELETE` | `_check_api_key` (write) | Yes | `401` | Protected |
| `/api/history/<int:entry_id>/reprint` | `POST` | `_check_api_key` (write) | Yes | `401` | Archive path `realpath`-checked (good) |
| `/api/history/<int:entry_id>/thumbnail` | `GET` | Prefix+suffix (`L6163`) | Yes | `401` | **GAPS (`SEC-01`, `SEC-03`):** Fallback `preview_url` triggers SSRF + arbitrary `Content-Type` XSS |
| `/api/history/delete` | `POST` | `_check_api_key` (write) | Yes | `401` | Protected |
| `/api/mqtt/reconnect` | `POST` | `_check_api_key` (write) | Yes | `401` | Redundant `_check_api_key()` call in body ignores return value (`L3904`, `SEC-12`) |
| `/api/notifications/settings` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Returns plaintext Apprise `key` (`SEC-14`) |
| `/api/notifications/settings` | `POST` | `_check_api_key` (write) | Yes | `401` | Unvalidated `server_url` SSRF (`SEC-03`); template `format_map` (`SEC-14`) |
| `/api/notifications/test` | `POST` | `_check_api_key` (write) | Yes | `401` | **GAP (`SEC-03`):** Immediate SSRF with unsaved `server_url` + response error oracle |
| `/api/printer/autolevel` | `POST` | `_check_api_key` (write) | Yes | `401` | Blocked while printing |
| `/api/printer/bed-leveling` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Leaks `str(exc)` on MQTT failure (`SEC-17`) |
| `/api/printer/bed-leveling/last` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Integer `printer_index` safe |
| `/api/printer/control` | `POST` | `_check_api_key` (write) | Yes | `401` | Allowlists `{0, 2, 3, 4}` |
| `/api/printer/gcode` | `POST` | `_check_api_key` (write) | Yes | `401` | **GAP (`SEC-13`):** Mid-print motion filter bypassed by `G00`, `G01`, `G1X10`, `N10 G28`, `M112`, `M502` |
| `/api/printer/home` | `POST` | `_check_api_key` (write) | Yes | `401` | Allowlists `{"all", "xy", "z"}` |
| `/api/printer/runtime-state` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Protected |
| `/api/printer/settings-summary` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Leaks `str(exc)` on timeout/conn error |
| `/api/printer/z-offset` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Protected |
| `/api/printer/z-offset` | `POST` | `_check_api_key` (write) | Yes | `401` | Clamped to ±2.0 mm (good) |
| `/api/printer/z-offset/nudge` | `POST` | `_check_api_key` (write) | Yes | `401` | Clamped to ±2.0 mm (good) |
| `/api/printer/z-offset/refresh` | `POST` | `_check_api_key` (write) | Yes | `401` | Protected |
| `/api/printers` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Protected, but same data leaked on `GET /` (`SEC-05`) |
| `/api/printers/active` | `POST` | `_check_api_key` (write) | Yes | `401` | Serialized by `printer_switch_lock` |
| `/api/printers/lan-search` | `POST` | `_check_api_key` (write) | Yes | `401` | Broadcasts UDP LAN search & persists IPs |
| `/api/settings/camera` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | **GAP (`SEC-08`):** Returns plaintext `ANKERCTL_API_KEY` in integration URLs |
| `/api/settings/camera` | `POST` | `_check_api_key` (write) | Yes | `401` | **GAP (`SEC-03`):** Only checks scheme; no IP/SSRF block or `-protocol_whitelist`; echoes plaintext key |
| `/api/settings/filament-service` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Protected |
| `/api/settings/filament-service` | `POST` | `_check_api_key` (write) | Yes | `401` | Validates bounds |
| `/api/settings/filament-service/advanced` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Exposes local filesystem `path` |
| `/api/settings/filament-service/advanced/open` | `POST` | `_check_api_key` (write) | Yes | `401` | **GAP (`SEC-11`):** Spawns server-side `xdg-open`/`open`/`os.startfile` |
| `/api/settings/launcher-bat` | `POST` | `_check_api_key` (write) | Yes | `401` | **GAP (`SEC-07`):** Unquoted `%ANKERCTL_DIR%` command injection in generated `.bat` |
| `/api/settings/mqtt` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Returns plaintext `mqtt_password` & `ha_token` (`SEC-14`) |
| `/api/settings/mqtt` | `POST` | `_check_api_key` (write) | Yes | `401` | **GAP (`SEC-03`):** Arbitrary `ha_base_url` allows `file://`/SSRF & `HA_TOKEN` exfiltration |
| `/api/settings/timelapse` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Protected |
| `/api/settings/timelapse` | `POST` | `_check_api_key` (write) | Yes | `401` | **GAP (`SEC-04`):** Unvalidated `output_dir` enables arbitrary directory targeting |
| `/api/snapshot` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Side-effect: writes manual snapshot to disk on GET; `ffmpeg` key in argv (`SEC-08`) |
| `/api/timelapse-snapshot/<collection_id>` | `DELETE` | `_check_api_key` (write) | Yes | `401` | `shutil.rmtree` inside user-configurable `output_dir` (`SEC-04`) |
| `/api/timelapse-snapshot/<collection_id>/<filename>` | `GET` | Prefix `/api/timelapse-snapshot/` | Yes | `401` | `realpath`-checked within `output_dir` (`SEC-04`) |
| `/api/timelapse-snapshot/<collection_id>/<filename>` | `DELETE` | `_check_api_key` (write) | Yes | `401` | Deletes JPG inside `output_dir` (`SEC-04`) |
| `/api/timelapse-snapshots` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Lists collections inside `output_dir` |
| `/api/timelapse/<filename>` | `GET` | Prefix `/api/timelapse/` | Yes | `401` | `realpath`-checked within `output_dir` (`SEC-04`) |
| `/api/timelapse/<filename>` | `DELETE` | `_check_api_key` (write) | Yes | `401` | Deletes MP4 + linked snapshot collection (`SEC-04`) |
| `/api/timelapse/current/dismiss` | `POST` | `_check_api_key` (write) | Yes | `401` | Protected |
| `/api/timelapse/current/pause` | `POST` | `_check_api_key` (write) | Yes | `401` | Protected |
| `/api/timelapse/current/resume` | `POST` | `_check_api_key` (write) | Yes | `401` | Protected |
| `/api/timelapse/current/start` | `POST` | `_check_api_key` (write) | Yes | `401` | Protected |
| `/api/timelapse/current/stop` | `POST` | `_check_api_key` (write) | Yes | `401` | Protected |
| `/api/timelapses` | `GET` | `_PROTECTED_GET_PATHS` | Yes | `401` | Lists MP4s in `output_dir` |
| `/ws/ctrl` | `GET` (WS) | `_validate_ws_auth` (`L2758`) | Yes (post-101) | WS close | **GAPS (`SEC-02`, `SEC-17`):** Completes HTTP 101 before auth; **no `Origin` check** (CSWSH); `isinstance(True, int)` bug on `quality` |
| `/ws/mqtt` | `GET` (WS) | `_validate_ws_auth` (`L2416`) | Yes (post-101) | WS close | **GAP (`SEC-02`):** Post-101 auth; **no `Origin` check** (CSWSH) |
| `/ws/pppp-state` | `GET` (WS) | `_validate_ws_auth` (`L2592`) | Yes (post-101) | WS close | **GAP (`SEC-02`):** Post-101 auth; **no `Origin` check** (CSWSH) |
| `/ws/upload` | `GET` (WS) | `_validate_ws_auth` (`L2733`) | Yes (post-101) | WS close | **GAP (`SEC-02`):** Post-101 auth; **no `Origin` check** (CSWSH) |
| `/ws/video` | `GET` (WS) | `_validate_ws_auth` (`L2453`) | Yes (post-101) | WS close | **GAP (`SEC-02`):** Post-101 auth; **no `Origin` check** (CSWSH) |

---

## 2. Automated Scanner Summary Table

All scanner artifacts were saved under `$SCRATCH/vp3/`. Zero files in `$WT` were modified (`git status --short` verified empty).

| Scanner | Target | Total Findings | Triage Summary | Key True Positives |
|---|---|---|---|---|
| `osv-scanner` | `$WT` (`requirements*.txt`, `static/vendor/`) | 6 hits (3 unique pkgs) | **1 pinned true positive**, 2 unpinned transitive alerts (already patched in venv) | `setuptools==84.0.0` (`GHSA-xmj3-9gf7-h52w`, CVSS 1.0, fix `84.1.0`); unpinned transitive `certifi` (`GHSA-6q48-6c7w-9gw2`, CVSS 9.1, fix `>=2026.10.18`; venv has `2026.11.20`) and `idna` (`GHSA-65pc-fj4g-8rjx`, CVSS 6.9, fix `>=3.15`; venv has `3.20`) |
| `pip-audit` | `requirements.txt` & venv `site-packages` | 1 pkg vulnerable (1 skipped) | **1 true positive**; local submodule `transwarp 0.12.0` skipped | `setuptools==84.0.0` (`GHSA-xmj3-9gf7-h52w`, fix `84.1.0`) |
| `bandit` | `ankerctl.py`, `cli/`, `libflagship/`, `web/` | 78 (5H / 30M / 43L) | **8 true positives / partials**, 28 false positives, 42 low/hygiene | **TP:** `B310` (`web/__init__.py:4194`, `homeassistant.py:623` — SSRF/`file://`), `B606`/`B603` (`web/__init__.py:1541,1546` `xdg-open`; `camera.py:269,331,359` & `timelapse.py:1289` `ffmpeg`). **Protocol-bound:** 5 `B324` MD5. **FP:** 17 `B608` (parameterized SQL), 7 `B104` (`0.0.0.0` checks/placeholders), 4 `B108` (remote `/tmp/udisk/` path check) |
| `semgrep` (`p/python`, `p/flask`, 151 rules) | 42 Python files | 6 warnings | 5 protocol-bound MD5, **1 false positive** | `cli/config.py:41` (`os.chmod(..., 0o700)` flagged as "more permissive than 0o644" — inverted for a secret directory) |
| `gitleaks` (`--no-git`) | Full `$WT` | 45 (`generic-api-key`) | **0 production secrets**; 45 synthetic test fixtures across 8 `tests/*.py` files | All in `tests/`: `test_settings_and_notifications_api.py` (32), `test_cli_config.py` (4), `test_web_helpers_and_api.py` (4), `test_filament_api.py` (1), `test_printer_media_history_api.py` (1), `test_reports_video_and_webserver.py` (1), `test_security_validation.py` (1), `test_websockets_and_debug.py` (1) |
| `shellcheck` | 4 `.sh` scripts | 13 (10W / 3I) | **13 valid shell hygiene warnings** (plus manual security findings) | `docker-import.sh:34,35,37` (3× `SC2086` unquoted `${CONTAINER}`); `hassio-addon/run.sh:55,56,70,73,76,77,84,95,96,97` (10× `SC2155` declare+assign) |

---

## 3. Caddy / Tailnet Threat Model & Exposure Analysis

Per `docs/operations/caddy-and-slicer-access.md` and `docs/operations/authentication-and-sessions.md`, the Raspberry Pi 3B binds `ankerctl` to `127.0.0.1:4470` behind Caddy HTTPS on `https://<pi-host>.<tailnet>.ts.net`, applying `basic_auth` to everything except:
```caddyfile
@protected not path /api/version /api/files/local
```

### 3.1 Threat Actor A: Unauthenticated Tailnet Peer (No Caddy `basic_auth`, No API Key)
Only `/api/version` and `/api/files/local` reach `ankerctl` without Caddy credentials:
- **Pre-Auth OOM & Thread-Exhaustion DoS (`SEC-06`):** `POST /api/files/local` has no Caddy `request_body { max_size ... }` limit. Although Flask's `_check_api_key()` rejects unauthenticated requests with `401` before reading `request.stream`, Werkzeug's `WSGIRequestHandler.run_wsgi()` `finally:` block drains up to **10 GB** per connection in **10 MB RAM chunks** (`self.rfile.read(10_000_000)`) with no socket read timeout and unbounded thread-per-connection. Approximately 30–50 concurrent streaming or slow POSTs can exhaust RAM (1 GB) or worker threads on the Pi 3B.
- **Unthrottled API-Key Verification Oracle & Session Minting (`SEC-10`):** Both `POST /api/files/local` (`401` vs `400`) and `GET /api/version?apikey=<candidate>` (`Set-Cookie` absent vs present) can be queried without Caddy `basic_auth` and with zero rate limiting. While a 144-bit random key resists brute force, any key leaked via logs/clipboard/camera URLs can be validated and converted into a 365-day browser session cookie directly via `GET /api/version?apikey=<KEY>` (though Caddy `basic_auth` still blocks subsequent browser navigation to other paths unless Basic Auth is also supplied).
- **Path Normalization Check:** Caddy's `path` matcher normalizes `..` segments before matching (verified in `slicer-access-caddy.md`: `/api/version/../` -> `401` from Caddy), and Flask `strict_slashes=True` blocks trailing-slash bypasses. No path-matching discrepancy was found.
- **Information Disclosure:** `GET /api/version` returns only the static OctoPrint banner (`{"api":"0.1","server":"1.9.0","text":"OctoPrint 1.9.0"}`). `GET /api/files/local` returns `405`.

### 3.2 Threat Actor B: Browser on Tailnet Visiting a Sibling Tailnet App or External Site
- **Sibling Tailnet Host (`https://<other-node>.<tailnet>.ts.net`) — Same-Site CSRF & CSWSH (`SEC-02`):** Because Mozilla's Public Suffix List contains `ts.net` (and `*.c.ts.net`, not `*.ts.net`), `<tailnet>.ts.net` is the single registrable site (eTLD+1). Every other web service on the same tailnet is **same-site** to `<pi-host>.<tailnet>.ts.net`. Consequently, the user's browser attaches the 365-day `SameSite=Strict` `session` cookie to:
  - Cross-origin `multipart/form-data` `<form>` submissions to Caddy-exempt **`POST /api/files/local`** (no CORS preflight, no Caddy `basic_auth` prompt, no CSRF token, no `Origin` check) -> **unauthorized GCode upload and physical print start**.
  - Cross-origin form POSTs (`/api/ankerctl/config/upload`, `config/login`, `upload-rate`), `GET /api/ankerctl/server/reload`, and WebSocket upgrades (`/ws/ctrl`, `/ws/mqtt`, `/ws/video`) if the browser already has cached Caddy `basic_auth` for the origin (or in any deployment without Caddy `basic_auth`).
- **External Malicious Website (`https://evil.example`):** Blocked from sending `SameSite=Strict` cookies on cross-site requests and WebSockets in modern browsers. However, if `ankerctl` is deployed without `ANKERCTL_API_KEY` (the default LAN/Docker configuration), any external website visited by a LAN user can execute Cross-Site WebSocket Hijacking (CSWSH) against `/ws/ctrl`, `/ws/mqtt`, and `/ws/video` and send CSRF form POSTs because neither `Origin` nor CSRF tokens are verified.
- **Missing `Secure` Cookie Flag (`SEC-09`):** Because `SESSION_COOKIE_SECURE` is `False` on the Pi deployment, the 365-day persistent session cookie lacks the `Secure` attribute. Any accidental plain-HTTP request to `http://<pi-host>.<tailnet>.ts.net` (or LAN hostname if ever aliased) would transmit the session cookie in cleartext.

### 3.3 Commits `a8910f2` & `2d176d6` Review
- **Strengths:** `_mark_session_authenticated()` (`web/__init__.py:631-644`) and `_api_key_fingerprint()` (`L646-666`) properly store only a 128-bit truncated HMAC-SHA256 of the API key (`hmac.compare_digest`), keeping the plaintext key out of Flask's signed-but-readable cookie and immediately invalidating all browser sessions when `ANKERCTL_API_KEY` rotates.
- **Remaining Gaps:**
  1. 365-day sliding expiry amplifies the impact of stolen cookies, XSS (`SEC-01`), missing `Secure` flag (`SEC-09`), and sibling-tailnet CSRF (`SEC-02`); there is no UI logout button or per-session revocation without rotating the global key/secret.
  2. `_api_key_fingerprint` reuses `app.secret_key` directly without a domain separation prefix (e.g., `b"ankerctl:api-key-fp:v1:"`), sharing key material with Flask's `itsdangerous` cookie signer.
  3. `_mark_session_authenticated()` does not call `session.clear()` before setting `authenticated`/`api_key_fp`, preserving any pre-existing session keys across authentication transitions.
  4. `GET /api/version?apikey=` still mints a 365-day cookie on a Caddy-exempt endpoint (`SEC-10`).

---

## 4. Detailed Findings

### SEC-01 — Stored & Reflected DOM XSS with Plaintext API-Key Escalation
- **Severity:** Critical
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/service/filament.py:15-29, 464-518`
  - `static/ankersrv.js:224-229, 3001, 3760-3764, 4456-4479, 5868-5878, 6031, 6753-6767`
  - `web/__init__.py:4184-4214, 5988-5995, 3517`
- **Evidence:**
  1. **Raw HTML insertion of unvalidated numeric column:** `FilamentStore.create()`/`update()` (`web/service/filament.py:466-471`) only applies `_sanitize_text()` to `_TEXT_FIELDS` (`name`, `brand`, `notes`, `material`, `color`, `seam_position`) and only type-checks temperatures in `_TEMP_BOUNDS`. `filament_diameter` has neither type validation nor sanitization. Because SQLite uses dynamic typing, storing a string in the `REAL` column succeeds verbatim (verified via Python against `FilamentStore(":memory:")`: `Stored filament_diameter: '<img src=x onerror=y()>'`). `static/ankersrv.js:6767` then injects `${p.filament_diameter}` **unescaped** directly into `tr.innerHTML`.
  2. **Broken `escapeHtml()` attribute-breakout XSS:** `static/ankersrv.js:224-229` implements `escapeHtml(str)` via `div.appendChild(document.createTextNode(String(str))); return div.innerHTML;`. Browser `innerHTML` serialization escapes `<`, `>`, and `&` **but never escapes `"` or `'`**. Every double-quoted HTML attribute interpolated with `escapeHtml()` is vulnerable to attribute breakout:
     - `static/ankersrv.js:6757-6758`: `style="...background:${dotColor};..."` where `p.color` is only stripped of `<[^>]{0,1000}>` (verified `Stored color: 'red" onmouseover="x()'`).
     - `static/ankersrv.js:3763`: `<img src="${safeUrl}" alt="${safeAlt}" ... onerror="this.remove()">` — populated from untrusted printer storage filenames (`GET /api/files/printer`) and print history filenames (`GET /api/history`).
     - `static/ankersrv.js:4461, 4468, 4474`: `aria-label="Select ${safeFilename}"`, `data-history-name="${safeFilename}"`, `title="${safeFilename}"` — populated from MQTT/uploaded GCode filenames.
     - `static/ankersrv.js:3001, 5868, 5875, 5878, 6031`: `data-snap-id`, `data-svc-name`, `<option value>`.
  3. **Regex length bypass in `filament.py:18`:** `_SANITIZE_RE = re.compile(r'<[^>]{0,1000}>')` leaves any HTML tag exceeding 1000 characters intact (verified: 1007-char `<aaa...>` stored verbatim).
  4. **Proxied Thumbnail `Content-Type` XSS (`web/__init__.py:4196, 4212`):** `_proxy_preview_image_response()` returns `Response(data, mimetype=content_type)` using whatever MIME type the upstream preview URL returns (e.g., `text/html` or `image/svg+xml`). Navigating directly to `/api/history/<id>/thumbnail` or `/api/files/printer/thumbnail` executes script on the `ankerctl` origin.
  5. **Permissive CSP (`web/__init__.py:5988-5995`):** `script-src 'self' 'unsafe-inline'` allows inline event handlers (`onerror`, `onmouseover`) to execute freely, and `object-src`, `base-uri`, and `frame-ancestors` are omitted.
- **Impact:** Arbitrary JavaScript execution in the victim's authenticated browser session on the `ankerctl` origin. From JS, an attacker can call `GET /api/settings/camera` to steal the plaintext `ANKERCTL_API_KEY`, `GET /api/settings/mqtt` for HA credentials, `GET /api/notifications/settings` for Apprise keys, and `POST /api/printer/gcode` to command physical heating/motion on the 3D printer.
- **Remediation:**
  1. Fix `escapeHtml()` in `static/ankersrv.js` to escape all five HTML-significant characters (`&`, `<`, `>`, `"`, `'`), and replace `.innerHTML` template concatenation in `_renderFilaments`, `loadHistory`, and `buildGCodeThumbnail` with DOM node creation (`document.createElement`, `.textContent`, `.setAttribute`) plus event listeners instead of inline `onerror="this.remove()"`.
  2. Enforce strict server-side validation in `web/service/filament.py`: validate numeric fields (`float`/`int` with `math.isfinite`), restrict `color` to `^#[0-9a-fA-F]{6}$`, and remove reliance on regex HTML stripping.
  3. In `_proxy_preview_image_response()` (`web/__init__.py:4204`), allowlist only `{"image/png", "image/jpeg", "image/webp", "image/gif"}`, verify magic bytes, and add `Content-Security-Policy: default-src 'none'; sandbox`.
  4. Remove `'unsafe-inline'` from `script-src` in `add_security_headers()` (templates already contain zero inline `<script>` tags once line 3763's `onerror=` is converted to `addEventListener`), and add `object-src 'none'; base-uri 'self'; frame-ancestors 'self'`.

---

### SEC-02 — Same-Site CSRF & Cross-Site WebSocket Hijacking (CSWSH) Across Tailnet Siblings
- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:622, 2373-2404, 2406, 2439, 2567, 2726, 2748, 3260, 6111-6182`
  - `docs/operations/caddy-and-slicer-access.md:30-36`
- **Evidence:**
  - Mozilla's Public Suffix List specifies `ts.net` and `*.c.ts.net` (not `*.ts.net`), so `<tailnet>.ts.net` is the registrable eTLD+1 site. Any sibling service hosted at `https://<other-host>.<tailnet>.ts.net` is **same-site** with `https://<pi-host>.<tailnet>.ts.net`, causing browsers to send `SameSite=Strict` cookies automatically on cross-origin form POSTs and WebSocket handshakes.
  - Flask `test_client()` verification confirmed: a `POST /api/files/local` (`multipart/form-data`, CORS-safelisted) carrying ONLY the session cookie and a cross-origin header `Origin: https://<pi-host>.<tailnet>.ts.net` bypassed `_check_api_key()` and reached the handler (`HTTP 400` missing file rather than `401`). Because `/api/files/local` is exempt from Caddy `basic_auth`, this requires zero Caddy credentials.
  - Inspection of `flask_sock.Sock.route` and `simple_websocket.ws.Server` confirmed zero `Origin` header validation on any of the 5 WebSocket endpoints (`/ws/ctrl`, `/ws/mqtt`, `/ws/video`, `/ws/upload`, `/ws/pppp-state`). Furthermore, `flask_sock` completes the HTTP `101 Switching Protocols` handshake *before* calling `_validate_ws_auth(sock)`. When `ANKERCTL_API_KEY` is unset (default LAN/Docker installs), any external website can hijack all 5 WebSockets (CSWSH).
- **Impact:** Any compromised or untrusted web UI on a sibling tailnet host can silently upload GCode and start physical prints via Caddy-exempt `POST /api/files/local`, control printer lighting/video via `/ws/ctrl`, read telemetry/camera feeds via `/ws/mqtt` and `/ws/video`, or reload services via `GET /api/ankerctl/server/reload`. Without an API key, any internet website visited by a LAN user can do the same via CSWSH/CSRF.
- **Remediation:**
  1. Add strict `Origin` / `Sec-Fetch-Site` validation in `_check_api_key()` (for cookie-authenticated state-changing requests) and in a pre-upgrade `before_request` guard for `/ws/*`: when `Origin` is present, require `urlparse(origin).netloc == request.host` (and matching scheme, honoring `X-Forwarded-Proto` via Werkzeug `ProxyFix` when behind Caddy); reject `Sec-Fetch-Site: cross-site` and cross-origin same-site mismatches.
  2. Reject unauthenticated `/ws/*` connections in `@app.before_request` with HTTP `401`/`403` *before* `flask_sock` performs the `101` WebSocket upgrade.
  3. On `POST /api/files/local`, consider requiring `X-Api-Key` (or a CSRF token header like `X-Requested-With` / double-submit token for browser uploads) so bare cookie-authenticated cross-origin HTML `<form>` posts cannot start prints.

---

### SEC-03 — Multi-Vector SSRF, `file://` Scheme Abuse, and `ffmpeg` Local File Read
- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:4184-4202` (`_fetch_remote_image`, called by `/api/files/printer/thumbnail` & `/api/history/<id>/thumbnail`)
  - `web/camera.py:32-42, 252-284, 311-338` (external camera `ffmpeg` commands)
  - `web/service/homeassistant.py:141, 609-631, 682` (`_ha_rest_request`, `POST /api/settings/mqtt`)
  - `libflagship/notifications/apprise_client.py:215-299` (`_post`, `_post_with_attachments`, `POST /api/notifications/test`)
- **Evidence:**
  1. **Thumbnail proxy SSRF (`web/__init__.py:4184-4202`, Bandit `B310`):** Only checks `preview_url.startswith(("http://", "https://"))`. Uses `urllib.request.urlopen()` with default redirect following (allowing 302 redirects to `127.0.0.1`, RFC1918, Tailscale `100.64.0.0/10`, cloud metadata `169.254.169.254`, or `ftp://`) and calls unbounded `remote.read()` into memory. `preview_url` originates from external MQTT payloads stored in SQLite.
  2. **`ffmpeg` SSRF & `file://` local file read (`web/camera.py:252-284, 311-338`):** `_validate_camera_url()` only checks scheme ∈ `{http, https, rtsp, rtmp}` at save time (not before `subprocess.run`/`Popen`), allows loopback/private/metadata targets, and omits `-protocol_whitelist`. Without `-protocol_whitelist`, an attacker-controlled HTTP server returning an HLS playlist (`.m3u8`) or concat manifest referencing `file:///etc/passwd` or `file:///home/pi/.config/ankerctl/default.json` causes `ffmpeg` to read local files.
  3. **Home Assistant `urlopen` `file://` & Bearer Token Exfiltration (`web/service/homeassistant.py:609-631`, Bandit `B310`):** `POST /api/settings/mqtt` accepts arbitrary `ha_base_url` with **zero scheme or host validation**. `_ha_rest_request()` passes `f"{ha_base_url}{path}"` directly to `urllib.request.urlopen()` (which natively supports `file://` and `ftp://`) along with `Authorization: Bearer <ha_token>`. If `HA_TOKEN` is set in the environment while `HA_BASE_URL` is unset, updating `ha_base_url` via API sends the server's `HA_TOKEN` to an attacker-controlled endpoint. Line 682 also hardcodes `"verify_ssl": False`.
  4. **Apprise SSRF & Local-File Attachment Codepath (`libflagship/notifications/apprise_client.py:240, 257-298`):** `POST /api/notifications/test` immediately POSTs to an arbitrary user-supplied `server_url` without saving or validating scheme/IP, and returns upstream error details. `_post_with_attachments()` downloads `http://`/`https://` attachments via `requests.get(item, stream=True)` with default redirect following and **no file size cap** (disk exhaustion in `/tmp`), and opens any non-HTTP attachment string as a local file via `os.path.expanduser(item)` (`L282-288`, currently mitigated for MQTT `preview_url` by `_extract_preview_url`'s `http(s)://` prefix check in `web/service/mqtt.py:1061`, but unsafe in the library boundary).
- **Impact:** Internal network/tailnet port and service scanning, access to localhost-only services on the Pi (OctoPrint, Caddy admin API `127.0.0.1:2019` if enabled, local MQTT), `HA_TOKEN` credential exfiltration, potential local file disclosure via `ffmpeg` playlist handling, and memory/disk exhaustion.
- **Remediation:**
  1. Build a shared URL validator (`validate_outbound_url(url, *, allow_private=False, allowed_schemes={"http", "https"})`) that resolves DNS, rejects loopback/link-local/unspecified/multicast/metadata IPs (and private IPs for untrusted `preview_url`, where hostnames should be allowlisted to Anker CDN domains), and validates every redirect hop (or disables redirects with `allow_redirects=False` / custom `HTTPRedirectHandler`).
  2. Cap response reads in `_fetch_remote_image()` and `AppriseClient._post_with_attachments()` (e.g., 5 MB max via chunked read).
  3. Pass `-protocol_whitelist file,pipe,http,https,tcp,tls,rtsp,rtmp` (strictly excluding `file` for external URLs: `-protocol_whitelist http,https,tcp,tls,rtsp,rtmp,udp,rtp`) to `ffmpeg` in `web/camera.py`, and re-validate `input_url` right before execution.
  4. Validate `ha_base_url` and `apprise.server_url` to `http://`/`https://` only; do not allow web API writes to override `ha_base_url` when `HA_TOKEN` comes from the environment; restrict `AppriseClient` local-file attachments to an explicit temp-file allowlist directory.

---

### SEC-04 — Arbitrary Filesystem Directory Targeting via Unvalidated Timelapse `output_dir`
- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:3598-3628` (`POST /api/settings/timelapse`)
  - `web/timelapse_settings.py:48-65, 90-116`
  - `web/service/timelapse.py:104-122, 167-168, 1438-1531`
- **Evidence:**
  - `normalize_timelapse_settings()` (`web/timelapse_settings.py:51-53`) accepts any non-empty `output_dir` string with zero path containment or allowlist check. Verified programmatically: `update_timelapse_settings(cfg, 0, {"output_dir": "/etc"})` returned `output_dir == "/etc"` with no error.
  - `TimelapseService.reload_config()` (`web/service/timelapse.py:167-168`) calls `_apply_captures_dir(cfg.get("output_dir"))` whenever `captures_dir` wasn't explicitly passed to `__init__` (which is true in production — `web/service/mqtt.py:134` calls `TimelapseService(app.config["config"], printer_index=...)`), running `os.path.abspath(os.path.expanduser(raw_path))` and `os.makedirs(target, exist_ok=True)`.
  - All subsequent timelapse operations (`GET /api/timelapses`, `GET/DELETE /api/timelapse/<filename>`, `GET/DELETE /api/timelapse-snapshot/<collection_id>/<filename>`, and `DELETE /api/timelapse-snapshot/<collection_id>` which calls **`shutil.rmtree(dir_path)`** at line 1529) operate relative to `self._captures_dir`.
- **Impact:** An authenticated attacker (or XSS/CSRF pivot) can redirect `output_dir` to arbitrary writable host directories (e.g., `/home/pi`, `/tmp`), creating directories/files outside the intended captures folder, downloading any `*.mp4`/`*.jpg` files in those directories, and deleting subdirectories under `<output_dir>/snapshots/` via `shutil.rmtree()`.
- **Remediation:**
  - Treat `TIMELAPSE_CAPTURES_DIR` as an administrator-only environment setting (remove writable `output_dir` from `POST /api/settings/timelapse`), or strictly constrain `output_dir` via `os.path.realpath()` to stay beneath an allowed base root (e.g., `config_root / "captures"` or `TIMELAPSE_CAPTURES_DIR`).

---

### SEC-05 — Unauthenticated Sensitive Metadata Leak on `GET /` & Missing Auth on `/api/files/printer` and `/api/printer/alerts`
- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:2863-2946, 3311-3348, 4467-4473, 6001-6037`
  - `web/config.py:47-87`
  - `static/tabs/setup.html:87, 176, 193, 697`
- **Evidence:**
  - Verified with unauthenticated Flask `test_client()` probes while `ANKERCTL_API_KEY` was configured:
    - **`GET /` -> `HTTP 200`**: Rendered HTML contained **all 8 tested sensitive fields**: account email (`<email>`), full printer serial (`V8111SYNTHETIC01`), LAN IP (`192.0.2.50`), Wi-Fi MAC (`AA:BB:CC:DD:EE:FF`), P2P DUID (`EUPRAKM-SYNTHETIC-DUID`), first 10 chars of `user_id`/`auth_token`, Anker API/P2P hostnames, and server installation directory (`ankerctl_root`). This directly undermines `_PROTECTED_GET_PATHS` lines `6016-6019`, which explicitly protected `/api/printers` and `/api/settings/camera` to conceal serials, IPs, and MACs.
    - **`GET /api/files/printer` -> `HTTP 200`**: Omitted from `_PROTECTED_GET_PATHS`. An unauthenticated GET triggers `_probe_printer_storage_files()` — opening a live MQTT connection to Anker's cloud broker, querying the printer's onboard/USB storage, and returning the full list of stored `.gcode` filenames, paths, and timestamps.
    - **`GET /api/printer/alerts` -> `HTTP 200`**: Omitted from `_PROTECTED_GET_PATHS`. Returns buffered printer alerts, titles, messages, and printer names without authentication.
- **Impact:** In any deployment without an outer reverse-proxy auth wall (e.g., LAN `0.0.0.0`, Docker `network_mode: host`, or if Caddy `basic_auth` is bypassed/misconfigured), unauthenticated callers harvest account email, hardware identifiers (SN, MAC, P2P DUID — note `seccode.py` derives check codes from SN + MAC!), internal LAN IPs, server filesystem paths, stored GCode filenames, and alerts, and can repeatedly force outbound MQTT broker logins via `GET /api/files/printer`.
- **Remediation:**
  1. Add `"/api/files/printer"` and `"/api/printer/alerts"` to `_PROTECTED_GET_PATHS` in `web/__init__.py:6001`.
  2. In `app_root()` (`web/__init__.py:2863`), check whether `api_key` is configured and the request is unauthenticated (`api_key and not _session_is_authenticated()`): if so, omit `anker_config`, `config_existing_email`, `ankerctl_root`, `login_file_path`, and printer serials/IPs/MACs from the rendered template (render a locked/login prompt until `?apikey=` or session auth succeeds, or load Setup details lazily via authenticated API calls).

---

### SEC-06 — Pre-Auth 10 GB Body-Drain DoS on Caddy-Exempt `POST /api/files/local` & Post-Auth 512 MB Upload OOM
- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:552-564, 3116-3139, 3260-3308, 5836`
  - `web/service/filetransfer.py:47-71`
  - `cli/util.py:217-255`
  - `werkzeug/serving.py` (`WSGIRequestHandler.run_wsgi` L93–117 in Werkzeug `3.1.9`)
  - `docs/operations/caddy-and-slicer-access.md:30-36`
- **Evidence:**
  1. **Pre-Auth Werkzeug Socket-Drain DoS:** Inspection of installed Werkzeug `3.1.9` (`WSGIRequestHandler.run_wsgi`) confirmed that even when Flask's `_check_api_key` returns `401` with `0` bytes read (verified via `TrackingBytesIO`), Werkzeug's `finally:` block executes:
     ```python
     while selector.select(timeout=0.01):
         data = self.rfile.read(10_000_000)
         total_size += len(data)
         total_reads += 1
         if not data or total_size >= 10_000_000_000 or total_reads > 1000:
             break
     ```
     Because `ankerctl` runs Flask's development server (`app.run(host=host, port=port)` at `web/__init__.py:5836`, which is Werkzeug `ThreadedWSGIServer` with unbounded threads and no socket read timeout), and Caddy exempts `POST /api/files/local` from `basic_auth` with no `request_body { max_size ... }` directive, an unauthenticated tailnet client can open dozens of concurrent streaming/slow POSTs to `/api/files/local`. Each thread allocates a 10 MB read buffer and drains up to 10 GB past `MAX_CONTENT_LENGTH`, rapidly triggering OOM or thread exhaustion on the 1 GB Pi 3B.
  2. **Post-Auth 512 MB Upload RAM Amplification:** `MAX_CONTENT_LENGTH` defaults to `512 MB` (`web/__init__.py:555-559`). On an accepted upload, `FileTransferService.send_file()` (`web/service/filetransfer.py:48`) calls `raw = fd.read()` (loading up to 512 MB into RAM), then `patch_gcode_time(raw)` (`cli/util.py:227-255`) decodes the entire buffer to a Python `str`, calls `splitlines(keepends=True)`, and re-encodes — peaking at **1.5–2.0 GB+ RAM**, guaranteeing OOM on a 1 GB Pi 3B.
  3. **Multipart Pre-Buffering on `config/upload`:** `POST /api/ankerctl/config/upload` relies on `web/config.py:108` (`MAX_LOGIN_FILE_BYTES = 8 MB`), but Werkzeug parses the multipart upload up to `MAX_CONTENT_LENGTH` (512 MB) into a `SpooledTemporaryFile` before the route executes.
- **Impact:** Trivial unauthenticated denial of service crashing `ankerctl` (and potentially co-hosted services via Linux OOM-killer) on the Raspberry Pi 3B from any tailnet peer without Caddy credentials.
- **Remediation:**
  1. **Immediate Caddy hardening (`/etc/caddy/Caddyfile`):** Wrap `/api/files/local` with `request_body { max_size 150MB }` (appropriate for M5 GCode files on a 1 GB Pi) and add Caddy connection/header timeouts (or require Caddy `X-Api-Key` header presence via `@has_key header X-Api-Key *` before forwarding `/api/files/local`!).
  2. **Replace Werkzeug dev server in production:** Serve `ankerctl` behind a bounded WSGI server (e.g., `gunicorn` with `--worker-class gthread --threads 8 --timeout 60` or `waitress`, verifying `flask-sock` compatibility with `simple-websocket`'s Werkzeug/Gunicorn modes) and set `UPLOAD_MAX_MB=128` on 1 GB hosts.
  3. **Stream GCode header inspection:** Modify `patch_gcode_time()`, `extract_layer_count()`, and `extract_filament_info()` to scan only the header/prefix (e.g., first 256 KB) instead of decoding the entire multi-hundred-MB file into UTF-8 `str` + line lists. Check `request.content_length` against `MAX_LOGIN_FILE_BYTES` at the top of `app_api_ankerctl_config_upload()`.

---

### SEC-07 — Windows `.bat` Launcher Command Injection
- **Severity:** High
- **Status:** `CONFIRMED`
- **Locations:** `web/__init__.py:518-549, 3563-3581` (`_build_windows_launcher_bat`, `POST /api/settings/launcher-bat`)
- **Evidence:**
  - `_build_windows_launcher_bat(install_dir)` rejects only `"`, `\r`, `\n`, `\x00`, doubles `%` -> `%%`, and emits:
    ```bat
    set "ANKERCTL_DIR=C:\ankerctl & whoami"
    cd /d "%ANKERCTL_DIR%" || (
        echo Could not open the Ankerctl folder:
        echo %ANKERCTL_DIR%
        pause
        exit /b 1
    )
    ```
  - Verified directly via Python: `web._build_windows_launcher_bat(r"C:\ankerctl & whoami")` produced `echo %ANKERCTL_DIR%` on line 6. Because `%ANKERCTL_DIR%` is expanded unquoted inside `echo` within a `cmd.exe` parenthesized block, any `cmd.exe` metacharacter (`&`, `|`, `>`, `<`, `)`, `^`, `!`) executes arbitrary commands when the user runs the downloaded `ankerctl-launcher.bat` (even on a non-existent path, which enters the `|| (` branch immediately!).
- **Impact:** Arbitrary Windows command execution on the operator's workstation if `install_dir` is influenced via XSS (`SEC-01`), CSRF, or social engineering.
- **Remediation:**
  - Reject any `cmd.exe` metacharacters in `install_dir` (`&`, `|`, `<`, `>`, `^`, `(`, `)`, `!`, `%`, `;`, `\r`, `\n`, `\x00`, `"`) via strict path allowlist regex (e.g., `^[A-Za-z]:\\[^"&|<>^()!%;\r\n\x00]+$`), AND use `setlocal EnableDelayedExpansion` with `echo(!ANKERCTL_DIR!` instead of unquoted `echo %ANKERCTL_DIR%`.

---

### SEC-08 — Plaintext `ANKERCTL_API_KEY` Leakage in Console Logs, Server Logs, Camera Settings API, and `ffmpeg` Process Arguments
- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:49-70, 567-588, 3511-3526, 4549, 4667`
  - `cli/logfmt.py:45-74`
  - `web/notifications.py:375-384`
  - `web/service/timelapse.py:826`
  - `web/camera.py:228-239, 347-348, 477`
- **Evidence:**
  1. **Werkzeug -> `_ConsoleLogBuffer` & `ankerctl.log` leakage:** Although Caddy was hardened to redact `?apikey=` and `X-Api-Key` (`docs/operations/caddy-and-slicer-access.md:56-60`), `werkzeug` logs full request URLs to the root Python logger, which propagates unredacted to `journalctl -u ankerctl`, `$ANKERCTL_LOG_DIR/ankerctl.log` (readable via `/api/debug/logs/ankerctl.log`), and `_ConsoleLogBuffer` (exposed at `GET /api/console/logs`). Verified via Python: `Console buffer captured apikey?: True`.
  2. **Camera integration API key echo (`web/__init__.py:3517`):** Verified via `test_client()`: `GET /api/settings/camera` returns the plaintext `ANKERCTL_API_KEY` embedded in `stream_url`, `snapshot_url`, `printer_stream_url`, and `external_stream_url` — undermining `2d176d6`'s goal of keeping the key out of browser-accessible storage/cookies.
  3. **`ffmpeg` argv exposure (`/proc/<pid>/cmdline`):** `web/__init__.py:4549, 4667` and `web/service/timelapse.py:826` pass `extra_headers=f"X-Api-Key: {api_key}\r\n"` to `ffmpeg` via `-headers`, while `web/notifications.py:375-384` omits `extra_headers` and puts `?apikey=<KEY>` directly into `-i http://127.0.0.1:4470/video?apikey=<KEY>`. Both expose `ANKERCTL_API_KEY` in `ffmpeg`'s process command line to every local user on the host (`ps aux`, `/proc/<pid>/cmdline`).
- **Impact:** Defeats Caddy log redaction; allows any XSS (`SEC-01`), log reader, or unprivileged local user on the Pi to recover the master `ANKERCTL_API_KEY`.
- **Remediation:**
  1. Install a `logging.Filter` on the root logger and `werkzeug` logger that regex-redacts `([?&]apikey=)[^&\s"]+` -> `\1REDACTED` before records reach stdout, file handlers, or `_ConsoleLogBuffer`.
  2. Stop returning plaintext `ANKERCTL_API_KEY` from `GET /api/settings/camera` (display `<YOUR_API_KEY>` placeholder in UI copy snippets, or require explicit reveal action).
  3. Avoid passing `ANKERCTL_API_KEY` on `ffmpeg`'s argv: feed `/video` H.264 bytes to `ffmpeg` over `stdin` (`pipe:0`) directly from `stream_videoqueue()` inside Python instead of looping back through HTTP + `ffmpeg` `-headers`/`?apikey=`.

---

### SEC-09 — Missing `Secure` Flag on Live HTTPS Session Cookie & Broken `SESSION_COOKIE_SECURE` Documentation
- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:288, 621-628`
  - `documentation/SECURITY_AUDIT.md:253`
  - `docs/operations/authentication-and-sessions.md:47`
- **Evidence:**
  - `docs/operations/authentication-and-sessions.md:47` records the live Pi HTTPS response header: `Set-Cookie: session=...; Expires=<one year ahead>; HttpOnly; Path=/; SameSite=Strict` — missing `Secure`.
  - `documentation/SECURITY_AUDIT.md:253` instructs reverse-proxy operators to set `SESSION_COOKIE_SECURE=True`. Verified against Flask `3.1.3`'s `app.config.from_prefixed_env()`:
    - `SESSION_COOKIE_SECURE=True` -> `app.config['SESSION_COOKIE_SECURE'] == False` (silently ignored!).
    - `FLASK_SESSION_COOKIE_SECURE=True` -> `app.config['SESSION_COOKIE_SECURE'] == 'True'` (non-boolean string because `from_prefixed_env()` parses JSON).
    - Only `FLASK_SESSION_COOKIE_SECURE=true` (lowercase JSON boolean) sets `True`.
- **Impact:** The 365-day persistent session cookie can be transmitted over cleartext HTTP if a user ever visits an `http://` URL for the same hostname (e.g., captive portal, downgrade, or typing `http://` before Caddy redirects).
- **Remediation:**
  1. Set `FLASK_SESSION_COOKIE_SECURE=true` in `/etc/ankerctl.env` on the Pi and restart `ankerctl`.
  2. Add explicit env parsing in `web/__init__.py` (supporting `SESSION_COOKIE_SECURE` / `FLASK_SESSION_COOKIE_SECURE` with case-insensitive boolean parsing) and auto-set `Secure` when `X-Forwarded-Proto: https` is observed behind a trusted reverse proxy.
  3. Update `documentation/SECURITY_AUDIT.md` AR5 and `README.md`.

---

### SEC-10 — Caddy-Exempt `GET /api/version?apikey=` Session Minting & Unthrottled API-Key Oracle
- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:** `web/__init__.py:3074-3082, 6138-6146`; `docs/operations/caddy-and-slicer-access.md:30-36`
- **Evidence:**
  - Verified with `test_client()`:
    - `GET /api/version?apikey=wrong` -> `HTTP 200`, `Set-Cookie: None`.
    - `GET /api/version?apikey=<VALID>` -> `HTTP 200`, `Set-Cookie: session=...; Expires=+365d; HttpOnly; Path=/; SameSite=Strict`, and that cookie subsequently authorized `GET /api/printers` (`HTTP 200`).
  - Because Caddy exempts `/api/version` and `/api/files/local` from `basic_auth`, both endpoints allow unthrottled verification of candidate keys (`Set-Cookie` presence on `/api/version`, `401` vs `400` on `/api/files/local`), and `/api/version?apikey=` mints a persistent browser session without passing Caddy `basic_auth`.
- **Impact:** Unintended session-minting path on a public/Caddy-exempt banner route; widens the pre-Caddy-auth surface and allows silent key-validity probing.
- **Remediation:**
  - Do NOT call `_mark_session_authenticated()` for `/api/*` requests authenticated via `?apikey=` (programmatic clients don't need browser session cookies, and `GET /api/version` needs no auth at all); restrict `?apikey=` session bootstrapping strictly to browser HTML page loads (`request.path == "/"`).

---

### SEC-11 — Server-Side Desktop File Opener Execution via HTTP (`xdg-open` / `os.startfile`)
- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:** `web/__init__.py:1538-1547, 3771-3790` (`_open_file_with_default_app`, `POST /api/settings/filament-service/advanced/open`)
- **Evidence:**
  - `POST /api/settings/filament-service/advanced/open` creates/reads `filament_swap_commands.json` and executes `subprocess.Popen([opener, str(path)])` (`xdg-open` / `open`) or `os.startfile(str(path))` on the server host (Bandit `B606`/`B603`). On headless Linux servers, it returns `{"error": "No system file opener found. Edit this file manually: <full_server_path>"}` (`500`).
- **Impact:** Remote HTTP caller can spawn desktop GUI processes on the server host (if running on a desktop session) or probe local filesystem paths/installed openers.
- **Remediation:**
  - Gate `POST /api/settings/filament-service/advanced/open` behind `request.remote_addr in ("127.0.0.1", "::1")` with no `X-Forwarded-For` header (or remove server-side GUI launching and expose a safe read/edit/download API for the JSON config instead).

---

### SEC-12 — State-Changing `GET /api/ankerctl/server/reload`, Pre-Auth `503` Ordering Leak, and Ignored Auth Return Value
- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:** `web/__init__.py:3213-3258, 3901-3911, 6052-6087, 6111`
- **Evidence:**
  1. `GET /api/ankerctl/server/reload` executes `app.svc.restart_all(await_ready=False)` on an HTTP `GET` request. Any same-site navigation, `<img>`, or browser prefetch can restart all printer MQTT/PPPP/video services.
  2. `_require_printer_for_control` (`L6052`) and `_block_unsupported_device` (`L6064`) register `@app.before_request` *before* `_check_api_key` (`L6111`). Verified with `test_client()`: unauthenticated `POST /api/printer/gcode` returns `503 {"error": "No printer configured..."}` or `503 {"error": "Active device is not supported..."}` instead of `401`.
  3. `app_api_mqtt_reconnect()` (`L3904`) calls `_check_api_key()` directly inside the view function and discards its return value (currently harmless only because the `@app.before_request` hook already ran).
- **Impact:** Disrupted print monitoring/video/timelapse via GET reload; unauthenticated configuration-state reconnaissance; misleading inline auth call.
- **Remediation:**
  1. Change `/api/ankerctl/server/reload` to `POST` (updating `static/tabs/setup.html` and `static/ankersrv.js` to POST via `fetch`).
  2. Register `_check_api_key` *first* among `@app.before_request` hooks so unauthenticated requests always receive `401` before leaking printer state.
  3. Remove the dead `_check_api_key()` call on line 3904 (or check its return value).

---

### SEC-13 — GCode Mid-Print Motion Safety Guard Bypass
- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:** `web/__init__.py:3794-3812, 3840-3844` (`_gcode_unsafe_while_printing`)
- **Evidence:**
  - `_gcode_unsafe_while_printing()` splits on whitespace and checks only exact token membership in `{"G0", "G1", "G2", "G3", "G28", "G29", "G90", "G91", "G92", "M18", "M84"}` plus `M420 S0`.
  - Verified programmatically: `G00 X10`, `G01 X10`, `G1X10` (no space — valid Marlin syntax), `N10 G28` (line-numbered), `M420 S0.0`, `M112` (emergency halt), and `M502` (factory EEPROM reset) all returned `blocked=False` while printing!
- **Impact:** Authenticated users, scripts, or XSS/CSRF callers can bypass the mid-print motion safety interlock, crashing the print head into an active print or resetting printer EEPROM.
- **Remediation:**
  - Parse GCode lines with a canonical regex stripping optional `N\d+` line numbers and `*checksum` suffixes, extracting the command letter + integer code (`^([GM])0*(\d+)`), and blocking motion/homing/disable/reset codes (`G0–G3, G28, G29, G90–G92, M18, M84, M112, M502`, plus `M420` with `S0`/`S0.0`) regardless of zero-padding or missing whitespace.

---

### SEC-14 — Apprise `format_map` Template Injection/DoS, Plaintext HA MQTT Transport, and Unmasked Credential Reads
- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `libflagship/notifications/apprise_client.py:166-172`
  - `web/service/homeassistant.py:181-203`
  - `web/__init__.py:3438-3446, 3630-3640`
- **Evidence:**
  1. `AppriseClient.render_template()` calls `template.format_map(SafeDict(data))` on user-configurable notification templates. Verified: `{filename.__class__.__name__}` evaluated to `'str'`. While current payload values are primitives, Python format width specifiers (e.g., `{filename:999999999}`) allocate gigabytes of padded whitespace in RAM (DoS on 1 GB Pi), and adding any object to `payload` in the future would leak globals/secrets.
  2. `HomeAssistantService.start()` (`web/service/homeassistant.py:181-203`) connects to the HA MQTT broker over plaintext TCP (`connect_async` without `tls_set()`), transmitting `mqtt_username` and `mqtt_password` in cleartext.
  3. `GET /api/settings/mqtt` (`L3640`) and `GET /api/notifications/settings` (`L3446`) return full plaintext `mqtt_password`, `ha_token`, and Apprise `key` in JSON responses.
- **Impact:** Memory-exhaustion DoS via notification template width specifiers; cleartext MQTT credential sniffing on LAN; secret exfiltration via XSS or browser inspection.
- **Remediation:**
  1. Replace `template.format_map(...)` with simple regex token substitution (`re.sub(r"\{([a-zA-Z0-9_]+)\}", lambda m: str(data.get(m.group(1), m.group(0))), template)`), eliminating attribute traversal and format-specifier DoS.
  2. Add optional TLS (`mqtt_tls`, `mqtt_ca_cert`) support to `HomeAssistantService`.
  3. Mask write-only secrets (`mqtt_password`, `ha_token`, Apprise `key`) on `GET` responses (e.g., return `"***"` + boolean `*_set` flag) and preserve existing secrets on `POST` when the placeholder is submitted unchanged.

---

### SEC-15 — Dependency CVEs, Outdated Pre-Release Bootstrap, and Container Hardening Gaps
- **Severity:** Medium
- **Status:** `CONFIRMED`
- **Locations:**
  - `requirements.txt:10` (`setuptools==84.0.0`), unpinned transitive `certifi`/`idna`
  - `static/vendor/bootstrap-5.3.0-alpha3-dist/`
  - `Dockerfile:2, 21, 62-63`, `docker-compose.yaml:3`, `hassio-addon/Dockerfile:1`
- **Evidence:**
  1. **Python Dependencies (`osv-scanner` + `pip-audit`):**
     - `setuptools==84.0.0` is pinned in `requirements.txt` and installed in the venv: affected by **`GHSA-xmj3-9gf7-h52w`** (CVSS 1.0 Low, Windows wheel `namespace_packages.txt` path escape, fixed in `84.1.0`).
     - `osv-scanner` also flagged transitive `certifi` (`PYSEC-2026-4320` / `GHSA-6q48-6c7w-9gw2`, CVSS 9.1 Critical, revoked emSign ECC Root CA - G3, fixed `2026.10.18`) and `idna` (`PYSEC-2026-215` / `GHSA-65pc-fj4g-8rjx` / `CVE-2026-45409`, CVSS 6.9 Medium, `idna.encode()` ReDoS, fixed `3.15`). The active venv already has fixed versions (`certifi==2026.11.20`, `idna==3.20`), so the runtime venv is unaffected today, but `requirements.txt` lacks minimum-version pins to prevent vulnerable installs on fresh deployments.
  2. **Vendored Frontend Libraries:** `static/vendor/bootstrap-5.3.0-alpha3-dist/` ships an April 2023 pre-release alpha (`v5.3.0-alpha3`) flagged for **`CVE-2024-6485`** (Button plugin `data-loading-text` XSS; note `CVE-2024-6484` was withdrawn in Sept 2025) along with `.map` sourcemaps. `cash.min.js` and `jmuxer.min.js` have no version headers (`chart.umd.min.js` is `chart.js@4.4.4`).
  3. **Container & Add-on Posture:**
     - `Dockerfile` uses EOL Debian 11 (`python:3.11-bullseye`) in stage 1 and an unpinned floating tag (`python:3.11-slim`, no digest) in stage 2 (risk of glibc/ABI drift and unverified base image updates).
     - `Dockerfile` has no `USER ankerctl` instruction — the container starts as `root` and relies on `entrypoint.sh` (`chown -R` + `gosu`) to drop privileges; default `CMD` binds `0.0.0.0` with `network_mode: host` and no API key.
     - `docker-compose.yaml:3` references `django01982/ankerctl:local` (upstream typo).
     - `hassio-addon/Dockerfile:1` pulls unpinned `ghcr.io/django1982/ankermake-m5-protocol:latest` — tracking mutable upstream `:latest` and missing all `doublegate` fork security fixes (`a8910f2`, `2d176d6`).
- **Impact:** Supply-chain drift, stale pre-release frontend dependencies, root container startup surface, and HA add-on builds silently missing fork security fixes.
- **Remediation:**
  1. Bump `setuptools>=84.1.0` and add transitive floors `certifi>=2026.10.18` and `idna>=3.15` (or generate a pinned lockfile with hashes).
  2. Upgrade vendored Bootstrap to the latest stable `5.3.x` release, remove `.map` files from `static/vendor/`, and document exact versions/checksums of `cash.min.js` and `jmuxer.min.js`.
  3. Align `Dockerfile` builder & runtime stages on a pinned Debian Bookworm digest (`python:3.11-slim-bookworm@sha256:...`), retarget `hassio-addon/Dockerfile` to a pinned `doublegate` release tag/digest, and fix `docker-compose.yaml`.

---

### SEC-16 — Secret File TOCTOU Permissions, Thread-Unsafe Config Save, World-Readable Offline TLS Key, and `docker-import.sh` Hygiene
- **Severity:** Low
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:5775-5781` (`flask_secret.key`)
  - `cli/config.py:93-98` (`BaseConfigManager.save`)
  - `offline/setup-certs.sh:32`
  - `docker-import.sh:34-37`
- **Evidence:**
  1. Both `flask_secret.key` (`web/__init__.py:5778-5779`) and `BaseConfigManager.save` (`cli/config.py:96-97`) write secret material via `.write_text()` (inheriting default umask `0644`) *before* calling `.chmod(0o600)`. Additionally, existing `flask_secret.key` files with looser permissions are never re-`chmod`ed. (Mitigated on Linux by the `0o700` parent directory at `cli/config.py:41`.)
  2. `cli/config.py:95` writes to `f"{path.name}.tmp-{os.getpid()}"`. Concurrent Flask request threads share the same PID and can race on the same temp file during parallel `config.modify()` calls.
  3. `offline/setup-certs.sh:32` executes `chmod 644 server-cert.pem server-key.pem ca-cert.pem`, making the TLS private key (`server-key.pem`) world-readable.
  4. `docker-import.sh:34-35` copies sensitive `login.json` / `user_info` into `/tmp` inside the container without ever deleting it, passes `-k` (`--insecure`, disabling TLS verification) unconditionally, and has 3 unquoted `${CONTAINER}` expansions (`ShellCheck SC2086`).
- **Impact:** Local race/permission weakness on multi-user systems, potential config corruption under concurrent writes, world-readable offline broker private key, and leftover plaintext credentials in container `/tmp`.
- **Remediation:**
  1. Create secret/config files atomically with mode `0o600` using `os.open(..., os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)` or `tempfile.NamedTemporaryFile(dir=path.parent, delete=False)` (which creates `0o600` with a unique filename per thread) followed by `os.replace()`.
  2. In `offline/setup-certs.sh`, set `chmod 600 ca-key.pem` and `chmod 640 server-key.pem` (owned by group `1883` for Mosquitto).
  3. In `docker-import.sh`, quote `"${CONTAINER}"`, remove `-k`, copy to a `mktemp` file inside container, and `rm -f` it in a cleanup step.

---

### SEC-17 — Log Viewer Missing Extension Restriction, Exception Leakage (`M2` Regression), `ExitOnExceptionHandler` Thread Crash, and Minor Type/Crypto Hygiene
- **Severity:** Low
- **Status:** `CONFIRMED`
- **Locations:**
  - `web/__init__.py:652-655, 2798, 5883-5907` (and 50+ `str(exc)` returns across `web/__init__.py`)
  - `cli/config.py:245, 250, 253` + `cli/logfmt.py:37-42`
- **Evidence:**
  1. `/api/debug/logs/<filename>` (`L5883-5907`) prevents path traversal via `/` `\` `..` + `realpath`, but does not enforce `.log` suffix matching `/api/debug/logs` (`glob("*.log")`), permitting reads of any non-`.log` file in `_log_dir`, and returns raw `{"error": str(e)}` on `500`.
  2. Over 50 error handlers in `web/__init__.py` (e.g., `L3249, 3780, 4017, 4158, 4586, 4761, 5907`) return raw `str(exc)` / `{err}` to HTTP clients, regressing `SECURITY_AUDIT.md` M2.
  3. `cli/logfmt.py:37-42` installs `ExitOnExceptionHandler`, which executes `raise SystemExit(127)` on any `logging.CRITICAL` log record. `cli/config.py:245, 250, 253` emits `log.critical(...)` on config import failure (called from `POST /api/ankerctl/config/upload` and `config/login`); because `SystemExit` is a `BaseException`, `except Exception` in `web/__init__.py:3136` does not catch it, abruptly killing the request worker thread.
  4. `/ws/ctrl` (`web/__init__.py:2798`) checks `isinstance(msg["quality"], int)` without rejecting `bool` (`isinstance(True, int) == True`).
  5. `_api_key_fingerprint()` (`web/__init__.py:655`) keys HMAC-SHA256 directly with `app.secret_key` without a domain-separation label, and `_mark_session_authenticated()` does not clear prior session keys.
- **Impact:** Minor file-read scope broadening in dev mode, internal path/library error disclosure, abrupt request-thread termination on failed config import, and minor defense-in-depth gaps.
- **Remediation:**
  1. Require `filename.endswith(".log")` in `/api/debug/logs/<filename>`.
  2. Log unexpected exceptions with `log.exception(...)` and return generic error messages on `5xx` responses.
  3. Replace `log.critical()` in `cli/config.py` library functions with `log.error()` + raising exceptions (reserve `SystemExit` solely for CLI entrypoints in `ankerctl.py`).
  4. Check `isinstance(msg["quality"], int) and not isinstance(msg["quality"], bool)` in `/ws/ctrl`.
  5. Add a domain separator (`b"ankerctl-api-key-fp-v1:"`) in `_api_key_fingerprint()` and `session.clear()` in `_mark_session_authenticated()`.

---

### SEC-18 — Protocol-Mandated Cryptographic Constraints & Verified Positive Controls
- **Severity:** Info
- **Status:** `CONFIRMED`
- **Protocol-Bound Constraints (Not Fixable Without Breaking Printer/Cloud Compatibility):**
  - Hardcoded AES-256-CBC IV `b"3DPrintAnkerMake"` in `libflagship/megajank.py:25-30` (AnkerMake MQTT wire format).
  - Hardcoded AES-ECB `cachekey` in `libflagship/logincache.py:10, 34-39` (AnkerMake Slicer `login.json` format).
  - MD5 hashing in `libflagship/httpapi.py:103,112` (`Gtoken`), `libflagship/ppppapi.py:104` (file upload MD5), `libflagship/seccode.py:12,64` (v1/v2 check codes) — 5 Bandit/Semgrep alerts; add `usedforsecurity=False` for scanner hygiene.
  - Docker `network_mode: host` required by asymmetric UDP PPPP discovery/streaming.
  - `cli/pppp.py:285` uses `random.getrandbits(64)` for a non-cryptographic transfer handshake ID (Bandit `B311`; trivially replaceable with `secrets.randbits(64)`).
- **Verified Positive Security Controls:**
  - `_safe_same_site_redirect_target()` (`web/__init__.py:6090-6108`) successfully neutralizes `//evil`, `///evil`, `/\evil`, `/\t/evil`, `/\n/evil`, `https://evil`, and `javascript:` redirects.
  - All API-key and fingerprint comparisons use `secrets.compare_digest` / `hmac.compare_digest` (no timing side channel).
  - Zero `pickle`, `yaml.load`, `eval`, `exec`, `tarfile`, `zipfile`, or Jinja `|safe` usage anywhere in the codebase.
  - All 17 Bandit `B608` SQL warnings in `filament.py` and `history.py` are verified false positives (strict column allowlists / hardcoded clauses + bound `?` parameters).
  - `BaseConfigManager._load_json()` restricts `__type__` deserialization to an explicit class allowlist (`Config`, `Account`, `Printer`).
  - `MAX_FORM_MEMORY_SIZE` (512 KB) and `MAX_FORM_PARTS` (20) are configured at startup.
  - Zero real credentials committed in `$WT` (`gitleaks`: 45 synthetic test fixtures only).

---

## 5. Verification of `documentation/SECURITY_AUDIT.md` Claims

Cross-checking the upstream audit document (`documentation/SECURITY_AUDIT.md`, dated 2026-02-17) against commit `2d176d6`:

| Audit ID | Claim in `SECURITY_AUDIT.md` | Current Reality at `2d176d6` | Verdict |
|---|---|---|---|
| **K1** | Optional API key; GET open, POST protected | Mostly superseded: `_PROTECTED_GET_PATHS` now guards 26+ GET routes, **but `GET /`, `GET /api/files/printer`, and `GET /api/printer/alerts` still leak sensitive data** (`SEC-05`). | **Partially Stale / Gap** |
| **K2** | Config directory protected with `0o700` | Verified (`cli/config.py:41`), though `default.json`, `api_key.json`, and `flask_secret.key` have brief write-before-`chmod(0o600)` TOCTOU (`SEC-16`). | **Accurate (Minor Caveat)** |
| **H1** | `seccode.py` uses `secrets.randbelow()` | Verified (`libflagship/seccode.py:58`). | **Verified Fixed** |
| **H2** | `/ws/ctrl` validates input types via `isinstance()` | Verified (`web/__init__.py:2786-2807`), minor `isinstance(True, int)` edge case on `quality` (`SEC-17`). | **Verified Fixed (Minor Caveat)** |
| **M1** | Docker container runs as non-root user `ankerctl` | **Inaccurate:** `Dockerfile` has no `USER` directive; container starts as `root`, runs `chown -R`, then drops privileges via `gosu` (`entrypoint.sh`). | **Partially Inaccurate** |
| **M2** | Error messages do not leak internal details | **Regressed:** 50+ handlers in `web/__init__.py` return raw `str(exc)` / `{err}` to clients (`SEC-17`). | **FALSE / Regressed** |
| **M3** | MQTT checksum mismatch raises `ValueError` | Verified (`libflagship/megajank.py:37`). | **Verified Fixed** |
| **M4** | Configurable upload size limit `UPLOAD_MAX_MB` (512 MB) | Verified (`web/__init__.py:555`), but bypassed by Werkzeug's 10 GB pre-auth socket drain and causes OOM on 1 GB Pi (`SEC-06`). | **Verified (Insufficient on 1 GB Pi)** |
| **M5** | Mutable default `invalid_dsks={}` fixed | Verified (`libflagship/httpapi.py:134-136`). | **Verified Fixed** |
| **N1** | Duplicate login-file detection consolidated | Partially regressed: both `ankerctl.py:528` (`_find_login_file`) and `web/platform.py:55` (`autodetect_login_path`) duplicate the Windows/macOS path search. | **Partially Regressed** |
| **AR1** | WebSocket streams unauthenticated (read-only) | **Outdated:** All 5 WS endpoints now call `_validate_ws_auth(sock)` (`web/__init__.py:2416, 2453, 2592, 2733, 2758`), but none validate `Origin` (`SEC-02`). | **Stale** |
| **AR2** | `?apikey=` only in server-side access logs | **Understated:** Werkzeug propagates `?apikey=` into `_ConsoleLogBuffer` (`GET /api/console/logs`) and `ankerctl.log` even when Caddy redacts it (`SEC-08`). | **Incomplete / Misleading** |
| **AR3** | `SameSite=Strict` blocks CSRF | **False for same-site siblings:** Under PSL `ts.net`, all `*.<tailnet>.ts.net` nodes are same-site and send `SameSite=Strict` cookies on form POSTs (including Caddy-exempt `/api/files/local`) and WebSockets (`SEC-02`). | **Incorrect for Tailnet Deployment** |
| **AR4** | No rate limiting; 144-bit key resists brute force | Entropy rationale holds for generated keys (`token_hex(16)` = 128 bits, not 144 bits as claimed — `ankerctl.py:767`), but unthrottled `/api/files/local` enables pre-auth DoS (`SEC-06`) and `/api/version?apikey=` acts as an oracle (`SEC-10`). | **Partially Inaccurate** |
| **AR5** | Reverse-proxy TLS users set `SESSION_COOKIE_SECURE=True` | **Broken:** `SESSION_COOKIE_SECURE=True` is ignored by Flask's `from_prefixed_env()`; only `FLASK_SESSION_COOKIE_SECURE=true` works, and the live Pi omits `Secure` (`SEC-09`). | **FALSE / Broken Guidance** |

---

## 6. Limitations

1. **No Live Network / Host Testing:** Per audit constraints, no requests were sent to the Raspberry Pi (`<pi-lan-ip>` / `<tailscale-ip>`), live Caddy instance, AnkerMake cloud, MQTT broker, or printer. Live Caddy configuration and `/etc/ankerctl.env` behavior were evaluated from `docs/operations/caddy-and-slicer-access.md` and `docs/operations/authentication-and-sessions.md` rather than inspecting the live Pi host.
2. **Browser Execution Not Run:** DOM XSS vectors (`SEC-01`) and `SameSite=Strict` tailnet sibling CSRF/CSWSH (`SEC-02`) were verified via code-path tracing, SQLite `FilamentStore` tests, Flask `test_client()` probes, and PSL specification rules rather than executing payloads in a live browser.
3. **`transwarp` Submodule Excluded from `pip-audit`:** Local package `transwarp==0.12.0` is not on PyPI and could not be queried against PyPI vulnerability feeds; its generated output files (`libflagship/pppp.py`, `mqtt.py`, `amtypes.py`, `static/libflagship.js`) were scanned by `bandit`/`semgrep`.
4. **External `ffmpeg` Build Capabilities:** Exact `ffmpeg` protocol/demuxer compile-time flags on Raspbian 12 (bookworm) were not probed; standard Debian `ffmpeg` enables `file`, `http`, `hls`, and `concat` protocols by default, making `-protocol_whitelist` enforcement essential regardless of build variance.
