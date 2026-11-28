# Fork-Mining Audit: Upstream and Sibling Forks of `doublegate/ankermake-m5-protocol`

- **Target repository:** `doublegate/ankermake-m5-protocol` at commit `2d176d6f8fd99fe448cf745c53fee084c4bcfaf3` (`main`)
- **Audit date:** 2026-11-28
- **Method:** Bare clone of `doublegate/ankermake-m5-protocol` (`2d176d6`) with all 29 discovered/seeded forks fetched as remotes under the scratch directory. Unique commits computed with `git log --cherry-pick --right-only --no-merges main...<remote>/<branch>` and cross-checked against squash-merged upstream commits in `main`. Apply checks (`git cherry-pick --no-commit` and `git apply --check`) were run exclusively inside a separate scratch working clone; the read-only audit worktree was never modified.
- **Claim tags:** Every technical claim is marked **CONFIRMED** (verified directly in diffs, source files, or scratch apply tests) or **SUSPECTED** (inferred from commit metadata, protocol docs, or hardware behavior not directly testable without a live printer).

---

## 1. Fork Coverage Table

Discovery queried GitHub `repos/<owner>/ankermake-m5-protocol/forks?per_page=100` for `Ankermgmt`, `Django1982`, and `anselor`, plus 2nd-level sub-forks of `treitmayr` and `neekolascmd`, keeping all seed repositories and all forks pushed since `2025-06-01` (**CONFIRMED**).

> **Note on Django1982 feature branches:** `Django1982/fix/mqtt-cpu-hotloop` (10 commits) and `Django1982/codex/add-fan-telemetry` (7 commits) appear unmerged by SHA only because `Django1982` squash-merged them into `master` as `e8a894c` (PR #85), `b0f82c5` (PR #89), and `54ee458` (PR #95), all of which are already in `doublegate/main` (**CONFIRMED** — `git diff 54ee458 Django1982/codex/add-fan-telemetry` is empty; `fix/mqtt-cpu-hotloop`'s `Dockerfile` and `.gitignore` additions are present in `main`). They are therefore excluded from missing-commit counts below and listed under Section 3.

| Fork (`owner/repo`) | Parent | Branch(es) with unique commits vs `main` | Unique commits ahead of `main` (excl. parent/squashed) | Last push (UTC) | Reviewed |
|---|---|---|---:|---|---|
| `Django1982/ankermake-m5-protocol` | `Ankermgmt` | `master` (3), `dependabot/github_actions/...` (1), `dependabot/pip/...` (1); (`fix/mqtt-cpu-hotloop`, `codex/add-fan-telemetry`, `fix/forward-to-ha-phantom-complete` already in `main`) | 5 | 2026-11-16 | Yes |
| `ronschaeffer/ankermake-m5-protocol` | `Django1982` | `fix/ha-connected-sensors` (1), `fix/ha-connection-sensors` (2), `fix/keep-ha-online-on-watchdog-restart` (2), `fix/preprint-phantom-finish` (3), `local/ha-fixes-stack` (union of 6) | 8 | 2026-11-27 | Yes |
| `P0k3sm0t/ankermake-m5-protocol` | `Django1982` | `master` (5 net new beyond PR #110), `claude/claude-md-...` (1), `claude/code-review-security-audit-...` (2) | 8 | 2026-11-16 | Yes |
| `meowteusz/ankermake-m5-protocol` | `Django1982` | `ankermake-filament-defaults` (1), `offline-stack-fixes` (3) | 4 | 2026-10-08 | Yes |
| `CrsMthw/ankermake-m5-protocol` | `Django1982` | `dependabot/pip/python-dependencies-88c6c5d3d5` (1, superseded by Django1982's newer `c4a2bb0`) | 1 | 2026-10-12 | Yes |
| `sdb9696/ankermake-m5-protocol` | `Django1982` | `master` (exact mirror of `Django1982/master` `0c34c9e`) | 0 | 2026-09-30 | Yes (skipped: 0 unique) |
| `sabrsorensen/ankermake-m5-protocol` | `Django1982` | `pr/cura-octoprint-compat` (1), `pr/general-fixes` (2), `cura_octoprint_and_other_fixes` (13) | 16 | 2026-06-14 | Yes |
| `boinger/ankermake-m5-protocol` | `Django1982` | `fix/pppp-probe-double-connect` (1); 2 stale Claude doc branches shared with `P0k3sm0t` | 1 | 2026-05-26 | Yes |
| `treitmayr/ankermake-m5-protocol` | `Django1982` | `fix-missing-data-field` (1), `fix-permissions` (1), `fixes` (2) | 3 (deduped) | 2026-03-14 | Yes |
| `josephbreihan/ankermake-m5-protocol` | `treitmayr` | `master` (1) | 1 | 2026-07-05 | Yes |
| `takumasugino0413-boop/ankermake-m5-protocol` | `Django1982` | none | 0 | 2026-03-10 | Yes (skipped: 0 unique) |
| `anselor/ankermake-m5-protocol` | `Ankermgmt` | `abale_print-stability-fix` (2), `exiles` (1), `exiles-1.1-defunct` (17), `parameterize_docker` (1) | 21 | 2025-01-23 | Yes |
| `bigminer/ankermake-m5-protocol` | `anselor` | `main` (107), `windows-anselor-features` (1) | 108 | 2026-11-15 | Yes |
| `neekolascmd/ankermake-m5-protocol` | `anselor` | `main` (39; `first-run-printer-setup` and `agent/release-workflow` are ancestors of `main`) | 39 | 2026-10-09 | Yes |
| `Gentoshi/ankermake-m5-protocol` | `neekolascmd` | `fix/code-review-issues` (37 ahead of `neekolascmd/main`) | 37 | 2026-10-14 | Yes |
| `Seltzer-R/ankermake-m5-protocol` | `neekolascmd` | `main` (5 ahead of `neekolascmd/main`) | 5 | 2026-04-10 | Yes |
| `Weilbyte/ankermake-m5-protocol` | `neekolascmd` | `main` (1 ahead of `neekolascmd/main`) | 1 | 2026-03-16 | Yes |
| `afxok/ankermake-m5-protocol` | `neekolascmd` | none ahead of `neekolascmd` | 0 | 2026-08-08 | Yes (skipped: 0 unique) |
| `garethknowles/ankermake-m5-protocol` | `neekolascmd` | none ahead of `neekolascmd` | 0 | 2026-03-08 | Yes (skipped: 0 unique) |
| `bobbyb/ankermake-m5-protocol` | `anselor` | `exiles` (2 ahead of `anselor/exiles`) | 2 | 2026-08-10 | Yes |
| `ensmartis-hash/ankermake-m5-protocol-windows-v3` | `anselor` | `main` (12; `windows-v3-orca-fixes` is ancestor of `main`) | 12 | 2026-08-25 | Yes |
| `brenolf/ankermake-m5-protocol` | `anselor` | `main` (6) | 6 | 2025-11-02 | Yes |
| `unip1801/ankermake-m5-protocol` | `anselor` | `main` (5) | 5 | 2026-03-21 | Yes |
| `imajes/ankermake-m5-protocol` | `anselor` | none ahead of `anselor/exiles` | 0 | 2026-06-09 | Yes (skipped: 0 unique) |
| `adishy/ankermake-m5-protocol` | `anselor` | `exiles` (1 ahead of `anselor/exiles`) | 1 | 2026-01-04 | Yes |
| `Ankermgmt/ankermake-m5-protocol` | root | `chrivers/docker-autoimport` (2), `chrivers/webserver-debuglog` (1), `chrivers/wifi-signal-strength` (4), `chrivers/wip-pppp-relay-mode` (1), `docker_auto_import` (3), `docker_compose_version` (1), `docker_image_name_fix` (8), `chrivers/webserver-mainsail-rpc` (290) | 310 | 2024-07-11 | Yes (290-commit Mainsail rewrite reviewed at branch/architecture level) |
| `sondregronas/ankermake-m5-protocol` | `Ankermgmt` | `master` (15, archived), `patch-1` (4), `patch-2` (2), `patch-3-crash-on-servicefailure` (2), `patch-exiles-1.1-auto-restart-on-failure` (17), `revert-4-...` (33) | 73 (mostly reverts/2024) | 2026-09-13 | Yes |
| `LibreMake/libremake-m5-protocol` | `Ankermgmt` | none ahead of `Ankermgmt` (exact branch tips) | 0 | 2025-06-16 | Yes (skipped: 0 unique) |
| `billyjbryant/ankermake-m5-protocol` | `Ankermgmt` | `HEAD` (12), `billyjbryant/video-controls` (4), `chrivers/webserver-improvements` (7), `dependabot/pip/pip-5a4a15aca7` (1), `mainsail-rpc-webcams` (2 net over Ankermgmt), `stream-view` (1), `upcoming/v1.0.0` (2) | 29 (net, mostly 2023) | 2025-06-10 | Yes |

---

## 2. Recommended to Adopt (Ranked by Value / Effort)

All forks in this section are distributed under **GNU GPLv3** (verified from each fork's `LICENSE` file, **CONFIRMED**). Adopting any commit must preserve upstream author attribution (`git cherry-pick` or `Co-authored-by:` / commit message credit) and GPLv3 compliance.

### FORK-01 — Keep Home Assistant bridge online across silent-printer watchdog restarts
- **Category:** Bug fix / reliability (Home Assistant integration)
- **Source:** `ronschaeffer/ankermake-m5-protocol` (`fix/keep-ha-online-on-watchdog-restart`):
  - [`5d1f19a`](https://github.com/ronschaeffer/ankermake-m5-protocol/commit/5d1f19a) — *Keep HA bridge online across silent-printer watchdog restarts*
  - [`59209c0`](https://github.com/ronschaeffer/ankermake-m5-protocol/commit/59209c0) — *Tear down the kept HA bridge if the reconnect fails*
- **What it does:** Sets `_watchdog_restart = True` before raising `ServiceRestartSignal` on MQTT silence, skips `self._ha.stop()` in `worker_stop()` when restarting under the watchdog while `self.wanted` is true (reusing the existing HA MQTT client on `worker_start()`), and tears down `self._ha` if `mqtt_open()` raises during the subsequent reconnect (**CONFIRMED**).
- **Evidence this fork lacks it:** `web/service/mqtt.py:907-919` raises `ServiceRestartSignal` without distinguishing watchdog restarts, and `web/service/mqtt.py:949-955` unconditionally calls `self._ha.stop()`, causing every HA entity to flap to `unavailable` and re-appear with stale retained state on every silent-printer holdoff cycle (**CONFIRMED**).
- **Value:** High (eliminates HA entity flapping and spurious automation triggers when a printer is idle/off).
- **Risk:** Low (includes regression tests and failure-path teardown in `59209c0`).
- **Effort:** Trivial (~20 lines in `web/service/mqtt.py` + unit tests).
- **Apply status:** **Clean** on `2d176d6` (`git cherry-pick --no-commit 5d1f19a 59209c0` succeeded with 0 conflicts, **CONFIRMED**).
- **License / attribution:** GPL-3.0; credit Ron (`ronschaeffer`).

### FORK-02 — Fix Home Assistant `mqtt_connected` and `pppp_connected` binary sensors always reading OFF
- **Category:** Bug fix (Home Assistant integration)
- **Source:** `ronschaeffer/ankermake-m5-protocol`:
  - [`08c02ea`](https://github.com/ronschaeffer/ankermake-m5-protocol/commit/08c02ea) (`fix/ha-connected-sensors`) — *Make the HA connected sensors report real link state*
  - **CRITICAL LOCK-ORDERING FIX FROM EARLIER BRANCH:** [`b9bc109`](https://github.com/ronschaeffer/ankermake-m5-protocol/commit/b9bc109) (`fix/ha-connection-sensors`) — *Address review: serialise state replay; count file-transfer PPPP sessions*
- **What it does:**
  1. Updates `HomeAssistantService.update_state()` to always update the cached `self._state` dict even while `self._connected` is `False`, and replays the cached state in `_on_connect()` once the broker link is up (**CONFIRMED**).
  2. Sets `mqtt_connected=True` on the first message received from the printer (`_printer_talking`) instead of immediately after `connect_async()`, accurately reflecting printer reachability rather than broker TCP accept (**CONFIRMED**).
  3. Reports `pppp_connected=True/False` from `PPPPService.worker_start()` / `worker_stop()` (and optionally during `FileTransferService` uploads per `b9bc109`) (**CONFIRMED**).
  4. **Mandatory adaptation:** Do **NOT** adopt `with self._lock: self._publish_state()` inside `_on_connect()` from `08c02ea` verbatim! In our `web/service/homeassistant.py:218-231`, `HomeAssistantService.stop()` holds `self._lock` while calling `self._client.loop_stop()` (which joins paho's network thread executing `_on_connect()`), creating a **CONFIRMED** AB-BA deadlock. Combine `08c02ea` with `b9bc109`'s dedicated `_state_publish_lock` (acquired without `self._lock` in `_on_connect()`) (**CONFIRMED**).
- **Evidence this fork lacks it:**
  - `web/service/homeassistant.py:325-326` returns early when `not self._connected` without caching the update, and `_on_connect()` (`web/service/homeassistant.py:242-278`) never publishes cached state, so `self._ha.update_state(mqtt_connected=True)` at `web/service/mqtt.py:241` is always dropped while `connect_async()` is in flight (**CONFIRMED**).
  - `pppp_connected` is registered in HA discovery (`web/service/homeassistant.py:67,512-515`) but no code anywhere in `web/` ever calls `update_state(pppp_connected=...)` (**CONFIRMED**).
- **Value:** High (fixes two completely broken HA binary sensors).
- **Risk:** Low once `_state_publish_lock` from `b9bc109` is used instead of `self._lock` in `_on_connect()`; **High (deadlock)** if `08c02ea` is cherry-picked blindly without that lock fix (**CONFIRMED**).
- **Effort:** Low (~60 lines + tests).
- **Apply status:** Both `08c02ea` and `e4b9947`+`b9bc109` apply **Clean** independently on `2d176d6` (**CONFIRMED**); manual merge of `08c02ea` + `b9bc109`'s `_state_publish_lock` is straightforward.
- **License / attribution:** GPL-3.0; credit Ron (`ronschaeffer`).

### FORK-03 — Fix offline Mosquitto stack TLS healthcheck and pin broker hosts
- **Category:** Bug fix / security (offline Docker stack)
- **Source:** `meowteusz/ankermake-m5-protocol` (`offline-stack-fixes`):
  - [`00636c6`](https://github.com/meowteusz/ankermake-m5-protocol/commit/00636c6) — *Fix offline stack: healthcheck TLS and pinned broker hosts*
- **What it does:** Adds `--cafile /mosquitto/certs/ca-cert.pem` to `mosquitto_sub` in the Mosquitto container healthcheck (without `--cafile`, `mosquitto_sub` speaks plaintext to TLS port 8789 and always fails), and pins `make-mqtt.ankermake.com` and `make-mqtt-eu.ankermake.com` to `127.0.0.1` via `extra_hosts` so stale host resolvers or Tailscale DNS cannot leak traffic to Anker's real cloud broker (**CONFIRMED**).
- **Evidence this fork lacks it:** `docker-compose_offline.yaml:34-36` invokes `mosquitto_sub -h 127.0.0.1 -p 8789 --insecure` with no `--cafile`, and the `ankerctl` service block (`docker-compose_offline.yaml:42-55`) has no `extra_hosts` entries (**CONFIRMED**).
- **Value:** High for offline-mode users (healthcheck currently always fails, and cloud DNS leakage breaks offline isolation).
- **Risk:** Negligible.
- **Effort:** Trivial (6 lines in `docker-compose_offline.yaml`).
- **Apply status:** **Clean** on `2d176d6` (**CONFIRMED**).
- **License / attribution:** GPL-3.0; credit mateusz (`meowteusz`).

### FORK-04 — Translate leftover German auto-leveling progress label
- **Category:** Bug fix / i18n
- **Source:** `meowteusz/ankermake-m5-protocol` (`offline-stack-fixes`):
  - [`8b93a7e`](https://github.com/meowteusz/ankermake-m5-protocol/commit/8b93a7e) — *Translate leftover German auto-leveling progress label*
  - [`1eba4fa`](https://github.com/meowteusz/ankermake-m5-protocol/commit/1eba4fa) — *Add catalog key for auto-leveling progress label*
- **What it does:** Replaces hardcoded `"Auto-Leveling… Punkt ${escapeHtml(point)} / ${total}"` with English `"Point"` and adds `"setup.autolevel_progress"` to `static/i18n/en_EN.json` (**CONFIRMED**).
- **Evidence this fork lacks it:** `static/ankersrv.js:1670` still renders `Auto-Leveling… Punkt ${escapeHtml(point)} / ${total}` (**CONFIRMED**).
- **Value:** Medium-Low (visible UI bug during every auto-leveling run).
- **Risk:** Negligible.
- **Effort:** Trivial (2 lines).
- **Apply status:** **Clean** on `2d176d6` (`git cherry-pick --no-commit 8b93a7e 1eba4fa`, **CONFIRMED**).
- **License / attribution:** GPL-3.0; credit mateusz (`meowteusz`).

### FORK-05 — Prevent pre-print phantom finish events and preserve pending/pre-print state across MQTT reconnects
- **Category:** Bug fix (MQTT print-state machine)
- **Source:** `ronschaeffer/ankermake-m5-protocol` (`fix/preprint-phantom-finish`):
  - [`bff177b`](https://github.com/ronschaeffer/ankermake-m5-protocol/commit/bff177b) — *Keep a pending/pre-print start across MQTT reconnects*
  - [`71c167e`](https://github.com/ronschaeffer/ankermake-m5-protocol/commit/71c167e) — *Hold a progress-100 finish briefly in case it is the end of pre-print*
  - [`386a24b`](https://github.com/ronschaeffer/ankermake-m5-protocol/commit/386a24b) — *Address review: keep completion hold and stop request across reconnects; handle pause*
- **What it does:**
  1. Snapshots and restores `PREPARING` / `PRE_PRINT` state across transient MQTT reconnects (within `PENDING_START_RECONNECT_KEEP_SEC = 900s`), preventing reconnects during warm-up from dropping job identity and pending archive metadata (**CONFIRMED**).
  2. Holds a `ct=1001` `progress >= 100` completion for `PROGRESS_COMPLETE_GRACE_SEC = 300s` (checked in `worker_run()`) before firing finish events, because the M5 pre-print phase (heating/homing/auto-leveling) reports `progress 0 -> 100` before resetting to `0` for the actual print; `ct=1000 value=0` still completes immediately (**CONFIRMED** in code; M5 firmware behavior **SUSPECTED** from Ron's report, consistent with existing `PRE_PRINT` workarounds in `web/service/mqtt.py`).
  3. Preserves `_pending_progress_completion` and `_stop_requested` across reconnects and suspends the hold timer while `PAUSED` (**CONFIRMED**).
- **Evidence this fork lacks it:**
  - `web/service/mqtt.py:239` calls `self._reset_print_state(preserve_filament_metadata=True)`, which wipes `PREPARING` / `PRE_PRINT` state on any reconnect (**CONFIRMED**).
  - `web/service/mqtt.py:1609-1622` immediately triggers `EVENT_PRINT_FINISHED`, `history.record_finish()`, `timelapse.finish_capture(final=True)`, and `ha.update_state(print_status="complete")` on the very first `progress >= 100` packet (**CONFIRMED**).
- **Value:** High (prevents false Apprise notifications, premature timelapse assembly, and broken print history records).
- **Risk:** Low-Medium (adds a 300s delay before finish *only* when a printer fails to send `ct=1000 value=0`; well-tested with unit tests).
- **Effort:** Low (~130 lines in `web/service/mqtt.py` + tests).
- **Apply status:** **Clean** on `2d176d6` (`git cherry-pick --no-commit bff177b 71c167e 386a24b`, **CONFIRMED**). If stacked with FORK-01/FORK-02, only `tests/test_mqttqueue_service.py` has a trivial append conflict (**CONFIRMED**).
- **License / attribution:** GPL-3.0; credit Ron (`ronschaeffer`).

### FORK-06 — Close PPPP UDP socket on connect failure and disconnect MQTT client cleanly in `worker_stop()`
- **Category:** Bug fix / resource leak
- **Source:** `bigminer/ankermake-m5-protocol`:
  - [`0afd422`](https://github.com/bigminer/ankermake-m5-protocol/commit/0afd422) — *Clean up connection resources on pppp/mqtt service stop and retry*
  - Also independently fixed for PPPP in `P0k3sm0t/ankermake-m5-protocol` [`f060157`](https://github.com/P0k3sm0t/ankermake-m5-protocol/commit/f060157) (`web/service/pppp.py` `finally:` socket close).
- **What it does:**
  1. Adds `AnkerMQTTBaseClient.disconnect()` (`self._mqtt.disconnect()`) in `libflagship/mqttapi.py` and calls it in `MqttQueue.worker_stop()` before `del self.client` (**CONFIRMED**).
  2. Ensures `PPPPService.worker_start()` closes `api.sock` whenever the handshake fails or times out before `self._api = api` is assigned (**CONFIRMED**).
- **Evidence this fork lacks it:**
  - `libflagship/mqttapi.py:13-223` has no `disconnect()` method, and `web/service/mqtt.py:949-955` drops `self.client` via `del self.client` without sending MQTT DISCONNECT or closing the TLS socket (**CONFIRMED**).
  - `web/service/pppp.py:309-375` creates `api = AnkerPPPPAsyncApi.open_lan(...)` and, on timeout (line 346), `ConnectionResetError` (line 364), or `TimeoutError` from `api.recv()`, raises out of `worker_start()` without closing `api.sock`, leaking a UDP socket FD (and holding port `32108` until GC) on every failed reconnect attempt (**CONFIRMED**).
- **Value:** High (eliminates FD leak during offline-printer reconnect loops and ensures clean broker disconnects).
- **Risk:** Very Low.
- **Effort:** Low (~20 lines across 3 files).
- **Apply status:** `libflagship/mqttapi.py` hunk applies **Clean** (`git apply --check`, **CONFIRMED**); `web/service/mqtt.py` and `web/service/pppp.py` conflict on surrounding context because `bigminer` is an `anselor` fork — trivial manual port (**CONFIRMED**).
- **License / attribution:** GPL-3.0; credit gary (`bigminer`) / `P0k3sm0t`.

### FORK-07 — Add socket connect timeout in `_measure_host_connect_time()`
- **Category:** Bug fix / reliability (HTTP region discovery)
- **Source:** `Gentoshi/ankermake-m5-protocol` (`fix/code-review-issues`):
  - [`df086d6`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/df086d6) — *fix(protocol): fix CyclicU16 wrap default, add socket timeout, remove debug print* (**ONLY** the `s.settimeout(timeout)` line in `libflagship/httpapi.py` — **REJECT** the `CyclicU16` hunk in the same commit; see Section 4!)
- **What it does:** Sets `s.settimeout(5)` on the TCP socket used by `_measure_host_connect_time()` when probing AnkerMake cloud endpoints (`us`/`eu`) (**CONFIRMED**).
- **Evidence this fork lacks it:** `libflagship/httpapi.py:238-248` creates `socket.socket(socket.AF_INET, socket.SOCK_STREAM)` and calls `s.connect((host, port))` with no timeout; while `(OSError, TimeoutError)` is already caught at line 244, a silently black-holed regional host will stall login for the OS TCP SYN timeout (~127s on Linux) (**CONFIRMED**).
- **Value:** Medium (prevents multi-minute hang during login/region detection when one regional host drops SYN packets).
- **Risk:** Very Low (5s TCP connect timeout is ample for HTTPS port 443).
- **Effort:** Trivial (1 line in `libflagship/httpapi.py:239`).
- **Apply status:** Full commit conflicts (`libflagship/httpapi.py:147` debug print already removed here, plus `CyclicU16` hunk must be rejected); manual 1-line edit (**CONFIRMED**).
- **License / attribution:** GPL-3.0; credit Joel Patterson (`Gentoshi`).

### FORK-08 — Pass `packet_type` and `packet_num` through in `AnkerMQTTBaseClient.make_mqtt_pkt()`
- **Category:** Bug fix (protocol layer)
- **Source:** `Gentoshi/ankermake-m5-protocol` (`fix/code-review-issues`):
  - [`f920563`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/f920563) — *fix(protocol): remove double null, pass type/packet_num through* (**ONLY** `libflagship/mqttapi.py` hunk — **REJECT** the `filetransfer.py` hunk which Gentoshi later reverted!)
- **What it does:** Uses the `packet_type` and `packet_num` function arguments when constructing `MqttMsg` instead of hardcoding `MqttPktType.Single` and `0` (**CONFIRMED**).
- **Evidence this fork lacks it:** `libflagship/mqttapi.py:116-125` declares `def make_mqtt_pkt(guid, data, packet_type=MqttPktType.Single, packet_num=0):` and then ignores both arguments with `packet_type=MqttPktType.Single, packet_num=0` (**CONFIRMED**).
- **Value:** Low-Medium (fixes a latent protocol-library bug for any caller sending multi-packet or numbered MQTT frames).
- **Risk:** Negligible (defaults remain `MqttPktType.Single` and `0`).
- **Effort:** Trivial (2 lines in `libflagship/mqttapi.py:124-125`).
- **Apply status:** Full commit conflicts (other files differ); manual 2-line edit (**CONFIRMED**).
- **License / attribution:** GPL-3.0; credit Joel Patterson (`Gentoshi`).

### FORK-09 — Fix multi-printer PPPP upload/timelapse collision via per-session UDP ports and peer-IP filtering (Upstream Django1982 PR #110)
- **Category:** Bug fix / protocol (multi-printer PPPP)
- **Source:** `Django1982/ankermake-m5-protocol` (`master`, authored by `P0k3sm0t`):
  - [`0c34c9e`](https://github.com/Django1982/ankermake-m5-protocol/commit/0c34c9e) — *Fix uploads failing while another printer records a timelapse. (#110)*
- **What it does:** Stops binding every PPPP LAN and broadcast discovery socket to shared port `32108` with `SO_REUSEADDR` (where Printer A's video/timelapse socket could steal Printer B's upload reply packets). Instead binds each socket to an ephemeral local port (`local_port=0`), drops `SO_REUSEADDR`, resolves the peer IP up front, and ignores incoming UDP packets in `recv()` whose source IP does not match `self._lan_peer_host` (**CONFIRMED**).
- **Evidence this fork lacks it:** `libflagship/ppppapi.py:32,365,378` still sets `SO_REUSEADDR=1` and binds both `open_lan()` and `open_broadcast()` to fixed `local_port=PPPP_LAN_PORT` (`32108`), and `recv()` (`libflagship/ppppapi.py:484-496`) unconditionally accepts packets from any source IP and overwrites `self.addr` (**CONFIRMED**).
- **Value:** High for multi-printer setups; also keeps `doublegate` synced with `Django1982/master`.
- **Risk:** **Medium — Firewall trade-off!** Binding `local_port=0` reverts the static `ufw allow in proto udp to any port 32108` rule from issue #77 (documented in `README.md:274` and `CHANGELOG.md:164`) because asymmetric printer replies arrive on ephemeral ports; stateful firewalls must instead allow inbound UDP *from the printer's IP* (as documented in `0c34c9e`'s `documentation/issue77_code_fix.md` update) (**CONFIRMED**). Note: `0c34c9e` notes physical-printer testing was pending at merge time (**SUSPECTED** to work based on `P0k3sm0t`'s subsequent Nov 2026 live commits built directly on top of it).
- **Effort:** Low (code + tests + `documentation/issue77_code_fix.md` apply cleanly; update this fork's rewritten `README.md` Networking section).
- **Apply status:** Full commit conflicts **only** on `README.md` (because `doublegate` rewrote `README.md`); excluding `README.md`, `libflagship/ppppapi.py`, `tests/test_protocol_pppp.py`, and `documentation/issue77_code_fix.md` apply **Clean** (`git apply --3way`, **CONFIRMED**).
- **License / attribution:** GPL-3.0; credit `P0k3sm0t` and `Django1982` (PR #110).

### FORK-10 — Upstream Python dependency and GitHub Actions bumps (Django1982 PR #111, #112 + Dependabot)
- **Category:** Packaging / CI / maintenance
- **Source:** `Django1982/ankermake-m5-protocol`:
  - [`3f5ed1b`](https://github.com/Django1982/ankermake-m5-protocol/commit/3f5ed1b) (`master`, PR #111) — Python deps (`platformdirs`, `requests`, `tqdm`)
  - [`f5f0c26`](https://github.com/Django1982/ankermake-m5-protocol/commit/f5f0c26) (`master`, PR #112) — GitHub Actions in `.github/workflows/build-and-publish.yml`
  - [`c55d0eb`](https://github.com/Django1982/ankermake-m5-protocol/commit/c55d0eb) (`dependabot/github_actions/...`) — bump `docker/login-action`
  - [`c4a2bb0`](https://github.com/Django1982/ankermake-m5-protocol/commit/c4a2bb0) (`dependabot/pip/...`) — bump 7 Python packages (`paho_mqtt` 2.1.0->2.2.0, `pip` 26.2.1->26.3, `pycryptodomex` 3.23.0->3.24.2, `click` 8.5.0->8.5.1, `platformdirs` 4.11.10->4.12.4, `setuptools` 84.0.0->84.2.1, `pytest` 9.1.1->9.2.0)
- **What it does:** Keeps pinned runtime/dev dependencies and workflow actions up to date (**CONFIRMED**).
- **Evidence this fork lacks it:** `requirements.txt` and `.github/workflows/build-and-publish.yml` are still at the pre-Sep-30 versions from before PR #111/#112 (**CONFIRMED**).
- **Value:** Medium (security hygiene and upstream parity, especially `pycryptodomex`, `requests`, `paho-mqtt`).
- **Risk:** Low (`paho-mqtt` 2.2.0 should be verified against `make check`, **SUSPECTED** compatible).
- **Effort:** Trivial.
- **Apply status:** `3f5ed1b`, `f5f0c26`, and `c55d0eb` apply **Clean** on `2d176d6`; `3f5ed1b` + `c4a2bb0` stacked also applies **Clean** (**CONFIRMED**).
- **License / attribution:** GPL-3.0; Dependabot via `Django1982`.

### FORK-11 — Fix WebSocket stream thread leak on quiet disconnect & add PPPP interface-broadcast fallback + `"connecting"` state
- **Category:** Bug fix / reliability (WebSockets & PPPP)
- **Source:** `P0k3sm0t/ankermake-m5-protocol` (`master`):
  - [`f060157`](https://github.com/P0k3sm0t/ankermake-m5-protocol/commit/f060157) — *Add multi-printer camera pop-out and LAN discovery fallback* (extract the `keep_streaming` WebSocket fix + `open_lan(..., broadcast=True)` fallback + `PPPPService._connect_lan()` socket cleanup)
  - [`d41e6e4`](https://github.com/P0k3sm0t/ankermake-m5-protocol/commit/d41e6e4) — *Fix connection badges and printer upload discovery* (`keep_streaming` on `/ws/mqtt`, `while getattr(sock, "connected", True):` on `/ws/pppp-state`, `"connecting"` badge state, and alternating direct/broadcast in `cli.pppp.pppp_open`)
- **What it does:**
  1. Adds optional `keep_streaming` callback to `ServiceManager.stream()` so `/ws/video` and `/ws/mqtt` exit within 1s when a client disconnects during quiet periods instead of hanging until the next message arrives (which otherwise leaks the thread and keeps `vq.viewer_connected()` reference count elevated) (**CONFIRMED**).
  2. Guards `/ws/pppp-state` loop with `getattr(sock, "connected", True)` and exposes `"connecting"` while PPPP attempts its first handshake (**CONFIRMED**).
  3. Adds interface-routed broadcast fallback (`255.255.255.255` bound to the interface routed toward the printer IP, filtering `PktPunchPkt` by `msg.duid == self.duid`) when directed unicast `PktLanSearch` times out (**CONFIRMED**).
- **Evidence this fork lacks it:**
  - `web/lib/service.py:631-642` loops `while svc.state == RunState.Running:` without checking client socket liveness (**CONFIRMED**).
  - `web/__init__.py:2462` (`/ws/video`), `web/__init__.py:2382` (`/ws/mqtt`), and `web/__init__.py:2540` (`/ws/pppp-state`) have no `keep_streaming` / `sock.connected` check (**CONFIRMED**).
  - `libflagship/ppppapi.py:362-368` and `cli/pppp.py:39-89` only try directed unicast `PktLanSearch`, never falling back to interface-bound broadcast (**CONFIRMED**).
- **Value:** High (fixes real WS/viewer-refcount leaks and improves LAN connection reliability on multi-homed hosts or picky routers).
- **Risk:** Low for the WS `keep_streaming` fix (independent of FORK-09); Low-Medium for the broadcast fallback (depends on FORK-09).
- **Effort:** Low-Medium (if extracting only WS + PPPP fixes without the `/cameras` pop-out page; Medium if taking full commits).
- **Apply status:** Both `f060157` and `d41e6e4` apply **Clean** on top of `0c34c9e` (excluding `README.md`, **CONFIRMED**).
- **License / attribution:** GPL-3.0; credit `P0k3sm0t`.

### FORK-12 — Add 5 AnkerMake PLA+ default filament profiles with schema v2 migration
- **Category:** Feature (Filament Store)
- **Source:** `meowteusz/ankermake-m5-protocol` (`ankermake-filament-defaults`):
  - [`4cb08e7`](https://github.com/meowteusz/ankermake-m5-protocol/commit/4cb08e7) — *Add AnkerMake PLA+ filament profiles to the default filament store*
- **What it does:** Seeds 5 AnkerMake/eufyMake Studio PLA+ profiles (Basic, Matte, Metallic, Silk, Glitter for 0.4 mm brass nozzle) into `web/service/filament.py` with a one-time SQLite `PRAGMA user_version` v1->v2 migration that respects user deletions and includes unit tests (**CONFIRMED**).
- **Evidence this fork lacks it:** `web/service/filament.py:21,131-280` is at `_CURRENT_SCHEMA_VERSION = 1` with only the 4 generic profiles (PLA, PETG, ABS, TPU) (**CONFIRMED**).
- **Value:** Medium (useful out-of-the-box profiles with proper non-destructive schema migration).
- **Risk:** Very Low (schema migration tested for existing DBs and post-deletion persistence).
- **Effort:** Low.
- **Apply status:** Full commit conflicts **only** on `CLAUDE.md` (which is a symlink to `AGENTS.md` in `doublegate`); `web/service/filament.py` and `tests/test_filament_store.py` apply **Clean** (`git apply --check`, **CONFIRMED**).
- **License / attribution:** GPL-3.0; credit mateusz (`meowteusz`).

### FORK-13 — Handle IPv6 literal hosts in `app_root()` `request.host` parsing
- **Category:** Bug fix (Web UI / networking)
- **Source:** `Gentoshi/ankermake-m5-protocol` (`fix/code-review-issues`):
  - [`f353274`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/f353274) — *fix(web): handle IPv6 host, fix version string, allow stable secret_key* (**ONLY** the `request.host` IPv6 parsing concept — **REJECT** the `/api/version` hunk; `secret_key` is already handled via `FLASK_SECRET_KEY`!)
- **What it does:** Prevents `request.host.split(":", 1)` from splitting an IPv6 literal like `[::1]:4470` into `request_host="["` and `request_port=":1]:4470"` (**CONFIRMED**).
  - **Note on bug in Gentoshi's patch:** Gentoshi wrote `request_host = request_host[1:] + "]"` which strips `[` while keeping `]` (producing `::1]`)! Adopt cleanly using `urllib.parse.urlsplit(f"//{request.host}")` or proper bracket handling (including bare `[::1]` without port) (**CONFIRMED**).
- **Evidence this fork lacks it:** `web/__init__.py:2911-2915` still executes `if ":" in request.host: request_host, request_port = request.host.split(":", 1)` (**CONFIRMED**).
- **Value:** Low-Medium (fixes broken slicer/instructions host display when accessed over IPv6).
- **Risk:** Negligible.
- **Effort:** Trivial (~6 lines + unit test).
- **Apply status:** Full commit conflicts on `web/__init__.py` (different ancestry) and has the bracket typo; clean manual fix (**CONFIRMED**).
- **License / attribution:** GPL-3.0; credit Joel Patterson (`Gentoshi`) for identifying the bug.

### FORK-14 — Add `M73 P0 R<minutes>` fallback and `;LAYER_COUNT:` injection to `patch_gcode_time()`
- **Category:** Feature / slicer compatibility
- **Source:** `ensmartis-hash/ankermake-m5-protocol-windows-v3` (`main`):
  - [`5ab8186`](https://github.com/ensmartis-hash/ankermake-m5-protocol-windows-v3/commit/5ab8186) — *Inject ;TIME: so M5/eufyMake ETA matches Orca.* (`cli/gcode_meta.py`)
- **What it does:** When `; estimated printing time = ...` is absent, falls back to parsing `M73 P0 R<minutes>` (`* 60`) for `;TIME:<seconds>`, and also injects `;LAYER_COUNT:<n>` from `; total layer number: <n>` before `G28` when missing (**CONFIRMED**).
- **Evidence this fork lacks it:** Our `cli/util.py:206-255` (`patch_gcode_time`) already injects `;TIME:<seconds>` from `; estimated printing time ... = ...` (already covering the main OrcaSlicer case), but does **not** fall back to `M73 P0 R<minutes>` and does **not** inject `;LAYER_COUNT:` into G-code (only extracts layer count in `extract_layer_count()` for MQTT override) (**CONFIRMED**).
- **Value:** Low-Medium (handles slicers/profiles emitting `M73` without a human footer comment and populates printer LCD layer count).
- **Risk:** Low (idempotent; skips if `;TIME:` / `;LAYER_COUNT:` already exist).
- **Effort:** Low (~25 lines in `cli/util.py` + unit tests in `tests/test_cli_util.py`).
- **Apply status:** Conflicts (different ancestry / file layout); trivial manual addition to `cli/util.py:217-255` (**CONFIRMED**).
- **License / attribution:** GPL-3.0; credit `andreasqwerty` / `ensmartis-hash`.

---

## 3. Already Covered Here

These upstream/sibling commits solve problems that `doublegate/ankermake-m5-protocol` (`2d176d6`) already addresses (**CONFIRMED** across all entries):

| Source fork & commit(s) | What the fork commit does | How this fork already covers it (`file:line`) |
|---|---|---|
| `Django1982/fix/mqtt-cpu-hotloop` (10 commits, tip `e2be753`) | MQTT 90s silence watchdog, exponential backoff, PPPP probe cap, Reconnect button, PPPP 10ms floor removal, `GIT_COMMIT` Dockerfile label | Already squash-merged into `main` as `e8a894c` (PR #85) and `b0f82c5` (PR #89); verified in `web/service/mqtt.py:905-920`, `web/service/pppp.py:128`, `Dockerfile:29-31`, `.gitignore:36` (**CONFIRMED**). |
| `Django1982/codex/add-fan-telemetry` (7 commits, tip `8265d72`) | Fan speed telemetry, All-Metal Hotend 300°C setting, tasks #4-18 security/stability pass, PPPP upload hardening | Already squash-merged into `main` as `54ee458` (PR #95); `git diff 54ee458 Django1982/codex/add-fan-telemetry` is literally empty (**CONFIRMED**). |
| `Django1982/fix/forward-to-ha-phantom-complete` | Fix phantom completion forwarding to HA | 0 commits ahead of `main`; already merged (**CONFIRMED**). |
| `boinger` [`0c8afd6`](https://github.com/boinger/ankermake-m5-protocol/commit/0c8afd6) | Avoid PPPP double-connect in `probe_pppp()`; use lightweight `PktLanSearch`/`PktPunchPkt` ping | `web/service/pppp.py:99-120` delegates directly to `cli.pppp.probe_printer_ip()` (lightweight `PktLanSearch`/`PktPunchPkt` with multi-attempt loop in `cli/pppp.py:99-135`) without opening a second session (**CONFIRMED**). |
| `treitmayr` [`a042745`](https://github.com/treitmayr/ankermake-m5-protocol/commit/a042745) | Fix `KeyError` in `Serialize.from_dict()` when optional dataclass keys are missing | `cli/model.py:129-146` already checks `v.default is not MISSING` and `v.default_factory is not MISSING` (**CONFIRMED**). |
| `treitmayr` [`a65fddb`](https://github.com/treitmayr/ankermake-m5-protocol/commit/a65fddb) / `5573aec` | Fix `/logs` directory permissions via Docker entrypoint | `Dockerfile:44-59` and `entrypoint.sh:1-15` already fix `/captures` and `/logs` ownership and drop privileges cleanly via `exec gosu ankerctl "$@"` (safer than `treitmayr`'s `exec su ankerctl -c "$*"`) (**CONFIRMED**). |
| `treitmayr` [`910359f`](https://github.com/treitmayr/ankermake-m5-protocol/commit/910359f) | Handle intermittently missing `targetTemp` on M5C and plot unrounded temps | `static/ankersrv.js:1615-1653` already guards `data.hasOwnProperty("targetTemp")` and calls `pushTempData(..., getTemp(...))` (**CONFIRMED**). |
| `bigminer` [`bc000ae`](https://github.com/bigminer/ankermake-m5-protocol/commit/bc000ae) | Add transport-level DRW ACK timeout to `Channel.write()` | `libflagship/ppppapi.py:282-315` already implements `timeout=None` in `Channel.write()` raising `TimeoutError` (**CONFIRMED**). |
| `bigminer` [`b01a97f`](https://github.com/bigminer/ankermake-m5-protocol/commit/b01a97f) | Save config file with owner-only permissions | `cli/config.py:41` (`0o700` on dir) and `cli/config.py:97` (`0o600` on atomic temp file before replace) already enforce owner-only permissions (**CONFIRMED**). |
| `bigminer` [`342e20a`](https://github.com/bigminer/ankermake-m5-protocol/commit/342e20a) | Fix thread-unsafe `await_response()` in `/ws/ctrl` | `web/__init__.py:2748-2811` no longer calls `await_response()` on the shared MQTT client from `/ws/ctrl` at all (**CONFIRMED**). |
| `bigminer` [`29f0395`](https://github.com/bigminer/ankermake-m5-protocol/commit/29f0395), [`b7ec2e0`](https://github.com/bigminer/ankermake-m5-protocol/commit/b7ec2e0) | Pause/resume/stop via `PRINT_CONTROL` MQTT payloads | Already implemented via `POST /api/printer/control` (`web/__init__.py:3865`) and stop-button reliability fixes (`CHANGELOG.md:110`, commit `0ad02b5`) (**CONFIRMED**). |
| `Gentoshi` [`50f836d`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/50f836d) | Allow bare bytes in `FileSizeType` | `cli/util.py:57-83` already accepts bare byte integers via `re.fullmatch(r"(\d+)([kmgt])?b?", value)` (**CONFIRMED**). |
| `Gentoshi` [`f920563`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/f920563) (`ppppapi.py` hunk) | Pass `type=type` in `FileUploadInfo.from_file()` | `libflagship/ppppapi.py:94-97` already passes `type=type` (**CONFIRMED**). |
| `Gentoshi` [`5c89cf5`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/5c89cf5) | Close file handles in `cli/config.py` (`with path.open()`) | `cli/config.py:82,311` already use `with path.open() as f:` (**CONFIRMED**). |
| `Gentoshi` [`da37429`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/da37429) | Avoid double-reading file in `pppp print-file` | `ankerctl.py:431-433` already reads once and calls `FileUploadInfo.from_data(...)` (**CONFIRMED**). |
| `Gentoshi` [`961e022`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/961e022) | Replace `multiprocessing.Queue` with `queue.Queue` | `web/lib/service.py:10` already uses `queue.Queue` (**CONFIRMED**). |
| `ensmartis-hash` [`5ab8186`](https://github.com/ensmartis-hash/ankermake-m5-protocol-windows-v3/commit/5ab8186) (primary `;TIME:` injection) | Inject `;TIME:<seconds>` before `G28` for OrcaSlicer ETA | `cli/util.py:217-255` (`patch_gcode_time`), wired into both `ankerctl.py:431` and `web/service/filetransfer.py:70` (only `M73` fallback and `;LAYER_COUNT:` are missing; see FORK-14) (**CONFIRMED**). |
| `sabrsorensen` [`7a87c93`](https://github.com/sabrsorensen/ankermake-m5-protocol/commit/7a87c93), [`1f5126e`](https://github.com/sabrsorensen/ankermake-m5-protocol/commit/1f5126e), [`a43ff7f`](https://github.com/sabrsorensen/ankermake-m5-protocol/commit/a43ff7f) | Avoid PPPP upload conflicts with live video | Already solved via `web/service/pppp.py:45-96` (`reserve_session` lock + `PktClose` teardown) and `web/service/filetransfer.py` (**CONFIRMED**). |
| `neekolascmd` [`98f2a39`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/98f2a39) (auto IP discovery), [`2fe1ec5`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/2fe1ec5), [`475ae88`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/475ae88), [`6f3c431`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/6f3c431) | Automatic LAN IP discovery, G-code validation, temp clamps, preheat checks | Covered by `cli/pppp.py:pppp_resolve_printer_ip`, `cli/util.py:normalize_gcode_lines`, `web/service/filament.py` + `web/__init__.py` server-side hotend bounds (`260°C` / `300°C`) (**CONFIRMED**). |
| `anselor` [`91eafbe`](https://github.com/anselor/ankermake-m5-protocol/commit/91eafbe) | NaN guards in JS telemetry formatting | `static/ankersrv.js:100-136` (`normalizeTimeSeconds`, `getTime`, `getTemp`) already guards non-finite / NaN values (**CONFIRMED**). |
| `Ankermgmt` [`bb11668`](https://github.com/Ankermgmt/ankermake-m5-protocol/commit/bb11668) | Use `SIGINT` for Docker shutdown | `Dockerfile:57` already sets `STOPSIGNAL SIGINT` at the image level (**CONFIRMED**). |

---

## 4. Rejected Commits

| Source fork & commit(s) | Summary | Rejection reason |
|---|---|---|
| `Gentoshi` [`df086d6`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/df086d6) (`libflagship/cyclic.py` hunk) | Changes `CyclicU16.__init__(self, k, wrap=0x100)` to `wrap=0x8000` | **Regression (math bug) — CONFIRMED:** With `libflagship/cyclic.py:67-68` (`if (self ^ other) & 0x8000: return trunc(self - wrap) < trunc(other - wrap)`), setting `wrap=0x8000` makes `CyclicU16(0x7FFF) < CyclicU16(0x8000)` compute `0xFFFF < 0x0000 == False`, breaking DRW packet ordering whenever a 16-bit counter crosses `32767 -> 32768`. Also breaks existing unit tests at `libflagship/cyclic.py:107,122`. |
| `bigminer` [`0595a83`](https://github.com/bigminer/ankermake-m5-protocol/commit/0595a83) & `ensmartis-hash` [`68ef445`](https://github.com/ensmartis-hash/ankermake-m5-protocol-windows-v3/commit/68ef445) | Divides MQTT `commandType 1001` `time` field by `1000` (claiming units are ms) | **Regression / misdiagnosis — CONFIRMED:** In `bigminer`'s own live capture (`0595a83:documentation/captures/2026-08-01-live-print-1001-fields.jsonl`, lines 160-175), `time` decrements by exactly `-3` every `3.00s` (`9423565 -> 9423562 -> 9423559`), i.e., **1 unit per second**, not 1000/s. The huge ~9.4M initial value was caused by `bigminer` lacking `patch_gcode_time()` (`;TIME:` injection for OrcaSlicer). Blindly dividing `1001.time` by 1000 in this fork (which *does* inject `;TIME:` via `cli/util.py:217`) would break normal remaining-time display (`3600s` -> `00:00:03`) and existing tests (`tests/test_mqttqueue_service.py:77,1019`). |
| `P0k3sm0t` [`9c39072`](https://github.com/P0k3sm0t/ankermake-m5-protocol/commit/9c39072) | Changes `webserver run --host` default from `127.0.0.1` to `0.0.0.0` | **Security regression — CONFIRMED:** Exposes unauthenticated printer control to the entire LAN by default when `ANKERCTL_API_KEY` is unset, contradicting `ankerctl.py:797` and `README.md:194,227-229`. |
| `sabrsorensen` [`7f0a86c`](https://github.com/sabrsorensen/ankermake-m5-protocol/commit/7f0a86c) (specifically `/plugin/appkeys/request`, `print="true"` default, and `_clamp_command_line` on `/api/printer/gcode`) | Auto-approving OctoPrint AppKeys, changing upload default, clamping raw G-code | **Critical security flaw + design conflicts — CONFIRMED:** `POST /plugin/appkeys/request` + `GET /plugin/appkeys/request/<id>` hands out `app.config["api_key"]` to any unauthenticated LAN caller with zero user approval, completely defeating API-key auth! Also `_clamp_command_line` hardcodes `260°C` (breaking All-Metal Hotend `300°C` and conflicting with `AGENTS.md`'s explicit design that `/api/printer/gcode` is the unclamped expert escape hatch), and changing `print` default from `"false"` to `"true"` alters OctoPrint upload semantics. (The safe read-only Cura/OctoPrint endpoints are separated into Section 5.) |
| `sabrsorensen` [`863da35`](https://github.com/sabrsorensen/ankermake-m5-protocol/commit/863da35) | Always overwrites cloud printer IPs with previously saved IPs; silently falls back from `32108` to ephemeral port on `OSError` | **Design conflict — CONFIRMED:** Blindly restoring an old local IP over a fresh cloud IP breaks DHCP lease changes; silently swallowing `EADDRINUSE` masks duplicate `ankerctl` instances. If multi-printer port isolation is desired, adopt FORK-09 (`0c34c9e`) cleanly instead. |
| `Gentoshi` [`f920563`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/f920563) (`filetransfer.py` hunk) & [`f353274`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/f353274) (`/api/version` hunk) | Removed trailing `b"\x00"` on `FileTransfer.BEGIN`; changed `/api/version` text to `"ankerctl 1.0.0"` | **Regressions — CONFIRMED:** Both broke real printers/slicers and were subsequently reverted by Gentoshi himself in `bb3ac4a` and `f1c5538`. |
| `neekolascmd` [`0da175b`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/0da175b), [`e8f3311`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/e8f3311), [`608e919`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/608e919), [`2c462cd`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/2c462cd), [`5c68a21`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/5c68a21) | Removed `login.json`/slicer import, deleted `.github/` CI, removed Legal/GPL section from `README.md`, committed PyInstaller `build/` artifacts | **Regressions / licensing hazard — CONFIRMED:** Removes core functionality, CI, and GPL attribution notices; commits build artifacts. |
| `bigminer` [`12f726c`](https://github.com/bigminer/ankermake-m5-protocol/commit/12f726c), [`22c8bd3`](https://github.com/bigminer/ankermake-m5-protocol/commit/22c8bd3) | Hard-blocks all Z homing and `MOVE_ZERO` at the web boundary | **Too restrictive / superseded — CONFIRMED:** Reaction to M5C raw-G28 probing on the older `anselor` tree; our fork already uses official app MQTT homing payloads (`CHANGELOG.md:111`). *(Worth keeping in mind as a **SUSPECTED** M5C safety note if raw G28 is ever exposed.)* |
| `anselor` [`8f6be21`](https://github.com/anselor/ankermake-m5-protocol/commit/8f6be21) (`abale_print-stability-fix`) | Rewrites PPPP/file transfer while deleting video streaming | **Obsolete / regression — CONFIRMED:** Removes video streaming entirely; superseded by Django1982's rate-limited transfer and `reserve_session` architecture. |
| `sondregronas` [`e9da33e`](https://github.com/sondregronas/ankermake-m5-protocol/commit/e9da33e), `patch-1`, `exiles-1.1`, `master` | Hard-crashes server after 10 service start failures; incomplete 2024 WebRTC PoC | **Obsolete / conflicts with design — CONFIRMED:** Fork is archived (2026-09-13); crashing the whole server on one offline printer breaks multi-printer operation and is superseded by exponential backoff in `web/lib/service.py`. |
| `brenolf` [`81bde75`](https://github.com/brenolf/ankermake-m5-protocol/commit/81bde75), [`ec9fcbf`](https://github.com/brenolf/ankermake-m5-protocol/commit/ec9fcbf) | Commits personal `default.json` via `git-crypt` and copies it into Docker image | **Security / personal deployment — CONFIRMED.** |
| `Seltzer-R` [`b798f64`](https://github.com/Seltzer-R/ankermake-m5-protocol/commit/b798f64) | Removes `network_mode: host` from `docker-compose.yaml` | **Regression — CONFIRMED:** Breaks PPPP asymmetric UDP on Linux Docker hosts (`AGENTS.md`, `README.md:97`). |
| `Weilbyte` [`465028e`](https://github.com/Weilbyte/ankermake-m5-protocol/commit/465028e) | Deletes `.docker-os-detect` check from `Dockerfile` | **Obsolete — CONFIRMED:** Only needed to work around `neekolascmd`'s accidental deletion of `.docker-os-detect` (`86d8b36`). |
| `unip1801` [`4494751`](https://github.com/unip1801/ankermake-m5-protocol/commit/4494751), [`b9cdd5c`](https://github.com/unip1801/ankermake-m5-protocol/commit/b9cdd5c), [`9eb9e57`](https://github.com/unip1801/ankermake-m5-protocol/commit/9eb9e57) | Unfinished extrude/retract UI buttons ("Not yet functional"), tracked `.env` | **Obsolete / WIP — CONFIRMED:** Superseded by our full guided filament swap wizard (`web/service/filament.py`). |
| `adishy` [`75fd9a5`](https://github.com/adishy/ankermake-m5-protocol/commit/75fd9a5) | Adds secrets rules to `.gitignore` | **Obsolete — CONFIRMED:** Our `.gitignore` already covers `.env`, `login.json`, `secrets/`, etc. |
| `P0k3sm0t` [`e733005`](https://github.com/P0k3sm0t/ankermake-m5-protocol/commit/e733005), [`d3e646a`](https://github.com/P0k3sm0t/ankermake-m5-protocol/commit/d3e646a), `6dd0e54` | Static Feb 2026 Claude audit markdown docs + old `CLAUDE.md` | **Obsolete — CONFIRMED:** Written before Django1982's April–July 2026 security passes and `doublegate`'s Master-Claude `AGENTS.md` consolidation. |
| `Ankermgmt` 2023 branches (`docker_auto_import`, `docker_image_name_fix`, `docker_compose_version`, `wip-pppp-relay-mode`, `webserver-debuglog`) & `billyjbryant` 2023 UI branches | Early 2023 Docker/Bootstrap experiments, stashed WIP relay code | **Obsolete — CONFIRMED:** Predates 3 years of `Django1982` development; `wip-pppp-relay-mode` (`514ca86`) is an unfinished stash. |

---

## 5. Notable Fork-Only Features Requiring Design Work

These are substantial capabilities that cannot be cherry-picked directly without architectural design, security review, or UI alignment (**CONFIRMED** from diffs; effort estimates are engineering estimates):

1. **Multi-printer camera wall (`/cameras` pop-out view + live print status overlay)** — `P0k3sm0t/ankermake-m5-protocol` [`f060157`](https://github.com/P0k3sm0t/ankermake-m5-protocol/commit/f060157) + [`1d94bde`](https://github.com/P0k3sm0t/ankermake-m5-protocol/commit/1d94bde)
   - Dedicated `/cameras` page showing all configured printer and external cameras simultaneously with live print status/progress/remaining-time overlays (adds `remaining_seconds` and `telemetry.age_seconds` to `MqttQueue.get_state()`).
   - *Design needed:* Align `/cameras` auth with `_PROTECTED_GET_PATHS` and our HMAC session binding, verify multi-stream resource limits (concurrent PPPP/ffmpeg streams), and adopt on top of FORK-09 + FORK-11.
   - *Effort:* **1–2 days**.

2. **Cura & OctoPrint REST API compatibility (`/api/printer`, `/api/job`, `/api/settings`, `/api/currentuser`, `/api/login`, `/webcam/`, `Authorization: Bearer`)** — `sabrsorensen/ankermake-m5-protocol` [`7f0a86c`](https://github.com/sabrsorensen/ankermake-m5-protocol/commit/7f0a86c) + [`5e2987a`](https://github.com/sabrsorensen/ankermake-m5-protocol/commit/5e2987a)
   - Enables Cura's OctoPrint plugin and third-party OctoPrint monitors/apps (including MJPEG `/webcam/?action=stream|snapshot` reusing `web.camera.open_printer_mjpeg_stream()`).
   - *Design needed:* Strip the unsafe unauthenticated `/plugin/appkeys/request` key-leak (replace with either manual API key entry or an authenticated web-UI approval flow), keep `/api/printer/gcode` unclamped (or respect All-Metal Hotend 300°C), integrate `Authorization: Bearer` cleanly with `web/__init__.py`'s HMAC session validation (`2d176d6`), and support multi-printer query routing.
   - *Effort:* **2–3 days**.

3. **Windows Firewall self-setup helper & reachability tester** — `P0k3sm0t/ankermake-m5-protocol` [`3b25ed4`](https://github.com/P0k3sm0t/ankermake-m5-protocol/commit/3b25ed4)
   - Generates a host-bound `.cmd`/PowerShell helper scoped to the printer IP, adapter, and executable path, plus a Setup tab reachability test button (`POST /api/settings/windows-firewall/<download|test>`).
   - *Design needed:* Security review of generated PowerShell UAC-elevation script (strict IP/path/hostname validation, no injection), and decide whether to target FORK-09's ephemeral-port model.
   - *Effort:* **1 day**.

4. **Zero-cloud manual printer config (`ankerctl config manual`) & full Linux/macOS local-broker stack** — `bigminer/ankermake-m5-protocol` [`3546ef9`](https://github.com/bigminer/ankermake-m5-protocol/commit/3546ef9), [`32105bb`](https://github.com/bigminer/ankermake-m5-protocol/commit/32105bb), [`348f419`](https://github.com/bigminer/ankermake-m5-protocol/commit/348f419)
   - Allows running `ankerctl` without any Anker cloud login by entering printer SN, `mqtt_key`, `p2p_duid`, and LAN IP directly, paired with a complete Linux (NetworkManager AP + `dnsmasq` + `chrony` + `mosquitto` + `systemd`) and macOS local-broker deployment kit.
   - *Design needed:* Integrates nicely with our existing `docker-compose_offline.yaml` + `--mqtt-ca-cert`; `config manual` alone is ~0.5 day, while harmonizing the full Linux/macOS host-level DNS/NTP/MQTT stack is larger.
   - *Effort:* **0.5 day** (`config manual` CLI) / **3–5 days** (full host local-broker stack).

5. **Browser-native HLS / WebRTC (`go2rtc` / `camera-streamer`) external camera playback** — `josephbreihan/ankermake-m5-protocol` [`e838ec8`](https://github.com/josephbreihan/ankermake-m5-protocol/commit/e838ec8)
   - Client-side `static/external-camera.js` supporting direct browser playback for MJPEG, snapshot polling, HLS (via Apache-2.0 `hls.min.js`), JMuxer, and LAN WebRTC (`go2rtc`/`camera-streamer`), pausing streams automatically when the Home tab is hidden.
   - *Design needed:* Wire into `web/camera.py` and Setup UI alongside existing server-side ffmpeg external camera support, review CSP/CORS headers and Apache-2.0 attribution for `hls.min.js`.
   - *Effort:* **1–2 days**.

6. **Wi-Fi signal strength reporting via PPPP channel-2 sidechannel** — `Ankermgmt/ankermake-m5-protocol` (`chrivers/wifi-signal-strength`: `6056479`..`c838f62`)
   - Decodes `P2PCmdType.APP_CMD_WIFI_CONFIG` (`struct.unpack("<Q", msg.data)[0]`) on PPPP channel 2 and displays Wi-Fi signal strength in the UI.
   - *Design needed:* Verify on live M5/M5C firmware whether `APP_CMD_WIFI_CONFIG` is still emitted (**SUSPECTED**, untested since 2023), and fold into existing `PPPPService` / `MqttQueue` telemetry instead of adding a new `VideoControl` service.
   - *Effort:* **0.5–1 day** (plus live verification).

7. **Native macOS menu-bar wrapper app & parent-PID watchdog** — `neekolascmd/ankermake-m5-protocol` [`84032d7`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/84032d7), [`98f2a39`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/98f2a39)
   - SwiftUI menu-bar app bundling `ankerctl` via PyInstaller, with macOS Local Network permission UX and `ANKERCTL_PARENT_PID` watchdog so the Python server exits if the Swift wrapper crashes.
   - *Design needed:* macOS signing/notarization pipeline and maintenance overhead.
   - *Effort:* **3–5 days** (the 15-line `ANKERCTL_PARENT_PID` watchdog alone is trivial if desired).

8. **Native Home Assistant HACS integration (`custom_components/ankermake`)** — `neekolascmd` [`3ef5167`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/3ef5167), [`b796052`](https://github.com/neekolascmd/ankermake-m5-protocol/commit/b796052) + `Gentoshi` [`c870604`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/c870604), [`f0f141d`](https://github.com/Gentoshi/ankermake-m5-protocol/commit/f0f141d)
   - Direct HA custom component bypassing Mosquitto; largely redundant given `doublegate`/`Django1982`'s mature HA MQTT Discovery + `hassio-addon/` packaging.
   - *Effort:* **3–5 days** (low priority).

9. **Protocol capture / MITM research tooling & M5C firmware findings** — `bobbyb` [`78b4547`](https://github.com/bobbyb/ankermake-m5-protocol/commit/78b4547), [`0f48bf2`](https://github.com/bobbyb/ankermake-m5-protocol/commit/0f48bf2); `bigminer` `examples/decode-pppp-pcap.py`, `documentation/printer-findings.md`
   - Not production runtime code, but high-value reference material for future protocol work (notably `bobbyb`'s discovery of the `Gtoken: md5(user_id)` gateway header for `/v1/slicer/*` and `bigminer`'s M5C firmware-verified MQTT/PPPP reference).
   - *Effort:* **0.5 day** to link/adapt select developer docs if desired.

10. **Moonraker / Mainsail JSON-RPC bridge** — `Ankermgmt/chrivers/webserver-mainsail-rpc` (290 commits) + `billyjbryant/mainsail-rpc-webcams`
    - Abandoned 2023 architectural rewrite replacing the Bootstrap web UI with a Moonraker RPC backend for Mainsail.
    - *Effort:* **2+ weeks** (not recommended unless intentionally switching frontends).

---

## 6. Limitations

1. **Public GitHub visibility & date window:** Discovery covered the 6 seed repos plus all public GitHub forks of `Ankermgmt`, `Django1982`, `anselor`, `treitmayr`, and `neekolascmd` with `pushed_at >= 2025-06-01` (29 total forks). Private forks, off-GitHub mirrors, or forks with older timestamps outside the seed list were not inspected (**CONFIRMED**).
2. **No live hardware or network testing:** Per audit constraints, no printer, AnkerMake cloud endpoint, MQTT broker, or LAN host was contacted. Claims about live printer/firmware behavior (M5 pre-print `progress=100` grace period, multi-printer PPPP reply routing, `APP_CMD_WIFI_CONFIG` emission, M5C Z-homing) are grounded in fork diffs, unit tests, and captured logs rather than live execution and are marked **SUSPECTED** where appropriate.
3. **Static apply verification only:** `git cherry-pick --no-commit` / `git apply --check` confirmed merge cleanliness on `2d176d6`, but `pytest` was not executed on applied patches (read-only research audit).
4. **290-commit legacy branch:** `Ankermgmt/chrivers/webserver-mainsail-rpc` (2023) was reviewed at the architectural/summary level rather than inspecting all 290 individual diffs, as it is a superseded full rewrite.
