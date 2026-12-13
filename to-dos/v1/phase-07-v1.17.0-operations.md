# Phase 7: v1.17.0, operations and deployment

**Release:** v1.17.0 (minor)
**Goal:** production-grade operation on the Pi (clean shutdown, a real WSGI server, bounded
disk use, health checks, working packaging and release automation), on the trixie Pi rebuilt
in phase 4 (ADR 0007).
**Entry criteria:** v1.16.0 released.

## Sources

- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md),
  Viewpoint 6 and the zero-code Pi 3B mitigations in its summary.
- [`viewpoints/operations.md`](../../docs/reviews/agy-audit/viewpoints/operations.md): OPS-03, 05, 06, 12
  to 15, 17, 18, 20, 23 (deployment matrix, environment-variable matrix, disk-growth vectors).
- [`viewpoints/architecture.md`](../../docs/reviews/agy-audit/viewpoints/architecture.md): ARCH-04
  (release automation, Home Assistant image pin, Compose mismatch).
- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-03, 05, 11, 13.
- [`evidence/operations/`](../../docs/reviews/agy-audit/evidence/operations/): environment and
  log-sensitivity scans.
- Runbook from phase 4: `docs/operations/rebuild-on-trixie.md`.

## Sprint 7.1: process and server

- [x] **T-07.1-01** OPS-03: handle `SIGTERM` (graceful `ServiceManager` shutdown); ship
      `KillSignal` and `TimeoutStopSec` in the unit.
      Done: [fork #90](https://github.com/doublegate/ankermake-m5-protocol/pull/90), [fork #92](https://github.com/doublegate/ankermake-m5-protocol/pull/92); SIGTERM and SIGINT stop the services (PPPP last, at most 10 s) under gunicorn and the development server; the unit ships `KillSignal=SIGTERM`, `KillMode=mixed`, `TimeoutStopSec=30`.
- [x] **T-07.1-02** OPS-05: run under a production WSGI server suitable for websockets on a Pi
      (evaluate waitress, gunicorn with threads, or similar against the websocket needs), behind
      Caddy with `ProxyFix` from T-02.2-02.
      Done: [fork #90](https://github.com/doublegate/ankermake-m5-protocol/pull/90); gunicorn with one `gthread` worker and 32 threads (`--server`, `ANKERCTL_WEB_THREADS`), no access log, `ProxyFix` alone decides on forwarded headers; waitress (no websockets) and gevent (no armv7 PyPI wheel, monkey-patching) rejected in the fork's ADR 0001.
- [x] **T-07.1-03** FEAT-13 + OPS-18 (unit part): ship the systemd unit, `logrotate` config and
      a clean `.env.example` in the fork (`packaging/linux/`).
      Done: [fork #90](https://github.com/doublegate/ankermake-m5-protocol/pull/90); `packaging/linux/` (unit, logrotate file, README), `.env.example` generated from `cli/env_registry.py`.
- [x] **T-07.1-04** Memory and CPU limits in the unit, re-sized from phase 5's measurements.
      `KillSignal=SIGINT`, `MemoryHigh=448M` and `MemoryMax=640M` are already deployed (2026-11-28),
      but Raspberry Pi firmware boots with `cgroup_disable=memory`, so memory limits are only
      enforced once `cgroup_enable=memory cgroup_memory=1` is on the kernel command line. The
      provisioning script must manage that flag (and say a reboot is needed); verify with
      `/sys/fs/cgroup/cgroup.controllers` containing `memory`.
      Done: [fork #90](https://github.com/doublegate/ankermake-m5-protocol/pull/90); `MemoryHigh=448M`, `MemoryMax=640M` kept, `CPUQuota=300%`, `TasksMax=256`; the `cgroup` task manages the kernel flag (it already did).

## Sprint 7.2: storage and health

- [x] **T-07.2-01** OPS-06 + FEAT-05 (quota part): byte-size quotas for the G-code archive,
      timelapses and logs; refuse new writes below a free-space floor; rotate logs.
      Done: [fork #96](https://github.com/doublegate/ankermake-m5-protocol/pull/96); `PRINT_HISTORY_MAX_ARCHIVE_MB`, `TIMELAPSE_MAX_STORAGE_MB` (off by default), `ANKERCTL_MIN_FREE_MB` (64), `TIMELAPSE_KEEP_RAW_FRAMES`, own log rotation (`ANKERCTL_LOG_MAX_MB`, `ANKERCTL_LOG_BACKUPS`).
- [x] **T-07.2-02** FEAT-11: `/api/health/details` readiness endpoint and Prometheus `/metrics`
      (auth rules from phase 2).
      Done: [fork #97](https://github.com/doublegate/ankermake-m5-protocol/pull/97); `/api/health/details` and `/metrics` need the API key when one is set; no Caddy exemption ([Monitoring](../../docs/operations/monitoring.md)).
- [x] **T-07.2-03** OPS-20: configuration surface clean-up (document all variables, remove the
      dead `ANKERCTL_PRINT_CONTROLS`, consistent booleans).
      Done: [fork #94](https://github.com/doublegate/ankermake-m5-protocol/pull/94); every boolean takes `1/true/yes/on` and `0/false/no/off`.

## Sprint 7.3: packaging and releases

- [x] **T-07.3-01** OPS-13 + ARCH-04: release workflow builds the right branch, runs the full
      test gate before publishing, and the Home Assistant add-on pulls this fork's images.
      Done: [fork #88](https://github.com/doublegate/ankermake-m5-protocol/pull/88); the tag must spell the version and a final tag must be on `main`; the release gates on all of CI (tests on 3.13 to 3.15, lint, mypy, coverage floor, lock check) and dry-runs on pull requests; the add-on image comes from this fork.
- [x] **T-07.3-02** OPS-12: the container image honours the configured network binding; for
      v1.x, warn on an unsafe effective configuration and change the default in v2.0.0
      (phase 12). Fix `docker-import.sh`.
      Done: [fork #91](https://github.com/doublegate/ankermake-m5-protocol/pull/91); a startup warning when listening beyond loopback without an API key; the default changes in v2.0.0 (T-12.1-04). `docker-import.sh` streams the file in as `ankerctl`.
- [x] **T-07.3-03** OPS-14: Home Assistant add-on with least privilege, masked secrets, the
      watchdog on the configured port, no startup `chown -R`.
      Done: [fork #91](https://github.com/doublegate/ankermake-m5-protocol/pull/91); no `full_access`, no privileged capabilities, ownership changed only where needed, `options.json` left to root.
- [x] **T-07.3-07** Home Assistant's 2026 apps platform (add-ons are now "apps",
      [ADR 0010](../../docs/design/adr/0010-home-assistant-marketplace-and-apps.md)): the app works
      with the reduced default capability set of Supervisor 2026.12 (`NET_RAW`, `MKNOD`,
      `AUDIT_WRITE`, `SETFCAP` dropped; request one under `privileged:` only if a test fails),
      without the deprecated multicast plugin (`host_network: true` for PPPP's UDP broadcast LAN
      search), and builds without the retired `home-assistant/builder` (`build.yaml` folded into
      the Dockerfile, explicit `io.hass.*` labels, the generic multi-arch `image:` name).
      Done: [fork #91](https://github.com/doublegate/ankermake-m5-protocol/pull/91); works with the reduced default capabilities (none requested), `host_network: true` kept for PPPP's broadcast, explicit `io.hass.*` labels, BuildKit through `docker/build-push-action` (no `build.yaml`, no retired builder).
- [x] **T-07.3-04** OPS-23: PyInstaller packaging gaps; keep the Windows binary out of the
      source archives.
      Done: [fork #88](https://github.com/doublegate/ankermake-m5-protocol/pull/88); source archives from `git ls-files` refuse any compiled binary, and the bundle smoke test starts the web server (`/api/health`, `/api/version`, `/`); new `linux-arm64` bundle.
- [x] **T-07.3-05** SEC-15 residual: hash-verified installs. `requirements.lock` with hashes and
      `pip install --require-hashes` in CI, the Docker build and the Pi's install task (hashes
      for the piwheels wheels included), and the add-on Dockerfile's default `BUILD_FROM`
      pinned to a release instead of `:latest`.
      ([write-up](../../docs/reviews/agy-audit/sec-15-resolution.md))
      Done: [fork #93](https://github.com/doublegate/ankermake-m5-protocol/pull/93) (hashes, piwheels wheels included), [fork #91](https://github.com/doublegate/ankermake-m5-protocol/pull/91) (`BUILD_FROM` pinned to the release); the Pi's install task follows in T-07.4-01.
- [x] **T-07.3-06** SEC-15 residual: the container starts as the `ankerctl` user where the
      config volume's ownership allows; the root `chown` and `gosu` path stays only as a
      fallback for existing volumes, with the migration documented.
      Done: [fork #91](https://github.com/doublegate/ankermake-m5-protocol/pull/91); `USER ankerctl`, root only as a fallback for foreign-owned volumes; migration in the fork's `documentation/install-from-docker.md`.

## Sprint 7.4: fold operations into the provisioning script (OctoPrint-RPi)

- [x] **T-07.4-01** Fold every operations change of this phase into
      `deploy/provision_ankerctl_host.py` and the templates in `deploy/`, then run the drift
      check against the live Pi.
      Done: [#34](https://github.com/doublegate/OctoPrint-RPi/pull/34); the unit follows the
      checkout's version (1.17+: gunicorn, `SIGTERM`, `KillMode=mixed`, 30 s; earlier: the
      development server and `SIGINT`), `CPUQuota`, `TasksMax`, `UMask`, `ProtectKernelModules`
      and `LockPersonality` for every release; hash-checked, wheels-only install from a hashed
      lock; opt-in disk limits kept across runs; logs stay in the journal (no logrotate file).
      Drift check 2026-12-12: the live unit differs from the rendered 1.16 unit only by these
      additions and comments; both rendered units pass `systemd-analyze verify` on the Pi.
- **T-07.4-02** Moved to [T-04.4-04](phase-04-v1.14.0-modernization.md) (ADR 0007).
- **T-07.4-03** Moved to [T-04.4-05](phase-04-v1.14.0-modernization.md) (ADR 0007).
- [ ] **T-07.4-04** 24-hour soak (shortened from one week by the maintainer, 2026-12-13) on the reference Pi with real prints, recording CPU, memory,
      temperature, open files and SD writes per day. Moved from T-04.4-05, which was cut short
      on 2026-12-11 after 2 days 17 hours on v1.14.0-rc.1 (no errors, no restarts) and a print
      day, when v1.14.0 and v1.15.0 were released without the full week. Run it with this
      phase's release, or earlier if a release changes the Pi's runtime. During it, measure
      v1.15's printer-on numbers against the 2026-12-11 baseline in
      [Performance](../../docs/reference/performance.md#with-the-printer-on-v1140-rc1-2026-12-11):
      camera CPU with one and three viewers, timelapse assembly time and memory, SD writes per day.
      Open: the maintainer schedules it with the v1.17.0 staging run (gunicorn's memory with the
      printer on and a 50 MiB upload through Caddy belong in it too).

## Sprint 7.6: carried over from phase 6

- [x] **T-07.6-01** Split `PPPPService.worker_run` (cyclomatic complexity 31), the PPPP hot path
      tuned in sprint 5.1: run `benchmarks/bench_pppp_hotpath.py` before and after.
      Done: [fork #89](https://github.com/doublegate/ankermake-m5-protocol/pull/89); `PPPPService.worker_run` split, pinned by tests and benchmarked before and after.
- [x] **T-07.6-02** The remaining grade-D functions (complexity 21 to 29), then a ruff `C901`
      ceiling once no per-function exemptions are needed.
      Done: [fork #95](https://github.com/doublegate/ankermake-m5-protocol/pull/95), [fork #98](https://github.com/doublegate/ankermake-m5-protocol/pull/98); the grade-D functions split; ruff `C901` ceiling 20.
- [x] **T-07.6-03** `wait_for_z_offset_target()` sends its first status query only after its first
      0.5 s wait slice: query first, so a confirmation is not delayed (a behaviour change).
      Done: [fork #87](https://github.com/doublegate/ankermake-m5-protocol/pull/87).
- [x] **T-07.6-04** Annotate the Flask views in `web/routes/` and the CLI commands in `ankerctl.py`
      (the public interfaces are done); type `Config.account` as `Account | None`.
      Done: [fork #99](https://github.com/doublegate/ankermake-m5-protocol/pull/99); `Config.account` is `Account | None`.
- [x] **T-07.6-05** Reject an upload without a filename in the route instead of failing in
      `FileUploadInfo.from_data`.
      Done: [fork #87](https://github.com/doublegate/ankermake-m5-protocol/pull/87).

## Sprint 7.5: release v1.17.0

- [x] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint),
      with the staging run on the trixie Pi.
      Done 2026-12-12: [ankerctl v1.17.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.17.0), 14 PRs (#87 to #100) into `dev/v1.17` and #101
      into `main`, each merged with green CI (Python 3.13-3.15, armv7, lint, coverage floor, mypy,
      lock check, the release dry run), a Codex review of its latest commit and no open review
      thread. Upstream has no 1.17.0 (ADR 0009 has nothing to carry). Installed on the Pi on
      2026-12-12 13:27 with the provisioning script from OctoPrint-RPi #34 (gunicorn unit, hash-checked
      install); staging checks passed (service, limits, health and metrics endpoints with and
      without the key, footer, Tailscale and LAN sites). The 24-hour soak T-07.4-04 is still to
      be scheduled by the maintainer.
