# Phase 7: v1.17.0, operations, deployment and the Pi rebuild

**Release:** v1.17.0 (minor)
**Goal:** production-grade operation on the Pi (clean shutdown, a real WSGI server, bounded
disk use, health checks, working packaging and release automation), then rebuild the Pi on
Raspberry Pi OS trixie.
**Entry criteria:** v1.16.0 released; phase 4's trixie readiness (T-04.4-01 to 03) done.

## Sources

- **Original report** (maintainer-only): `private/reviews/agy-audit/original/report-as-written.md`,
  Viewpoint 6 and the zero-code Pi 3B mitigations in its summary.
- `private/reviews/agy-audit/viewpoints/operations.md` (maintainer-only): OPS-03, 05, 06, 12
  to 15, 17, 18, 20, 23 (deployment matrix, environment-variable matrix, disk-growth vectors).
- `private/reviews/agy-audit/viewpoints/architecture.md` (maintainer-only): ARCH-04
  (release automation, Home Assistant image pin, Compose mismatch).
- `private/reviews/agy-audit/viewpoints/features.md` (maintainer-only): FEAT-03, 05, 11, 13.
- `private/reviews/agy-audit/evidence/operations/` (maintainer-only): environment and
  log-sensitivity scans.
- Runbook from phase 4: `docs/operations/rebuild-on-trixie.md`.

## Sprint 7.1: process and server

- [ ] **T-07.1-01** OPS-03: handle `SIGTERM` (graceful `ServiceManager` shutdown); ship
      `KillSignal` and `TimeoutStopSec` in the unit.
- [ ] **T-07.1-02** OPS-05: run under a production WSGI server suitable for websockets on a Pi
      (evaluate waitress, gunicorn with threads, or similar against the websocket needs), behind
      Caddy with `ProxyFix` from T-02.2-02.
- [ ] **T-07.1-03** FEAT-13 + OPS-18 (unit part): ship the systemd unit, `logrotate` config and
      a clean `.env.example` in the fork (`packaging/linux/`).
- [ ] **T-07.1-04** Memory and CPU limits in the unit, re-sized from phase 5's measurements.
      `KillSignal=SIGINT`, `MemoryHigh=448M` and `MemoryMax=640M` are already deployed (2026-11-28),
      but Raspberry Pi firmware boots with `cgroup_disable=memory`, so memory limits are only
      enforced once `cgroup_enable=memory cgroup_memory=1` is on the kernel command line. The
      provisioning script must manage that flag (and say a reboot is needed); verify with
      `/sys/fs/cgroup/cgroup.controllers` containing `memory`.

## Sprint 7.2: storage and health

- [ ] **T-07.2-01** OPS-06 + FEAT-05 (quota part): byte-size quotas for the G-code archive,
      timelapses and logs; refuse new writes below a free-space floor; rotate logs.
- [ ] **T-07.2-02** FEAT-11: `/api/health/details` readiness endpoint and Prometheus `/metrics`
      (auth rules from phase 2).
- [ ] **T-07.2-03** OPS-20: configuration surface clean-up (document all variables, remove the
      dead `ANKERCTL_PRINT_CONTROLS`, consistent booleans).

## Sprint 7.3: packaging and releases

- [ ] **T-07.3-01** OPS-13 + ARCH-04: release workflow builds the right branch, runs the full
      test gate before publishing, and the Home Assistant add-on pulls this fork's images.
- [ ] **T-07.3-02** OPS-12: the container image honours the configured network binding; for
      v1.x, warn on an unsafe effective configuration and change the default in v2.0.0
      (phase 12). Fix `docker-import.sh`.
- [ ] **T-07.3-03** OPS-14: Home Assistant add-on with least privilege, masked secrets, the
      watchdog on the configured port, no startup `chown -R`.
- [ ] **T-07.3-04** OPS-23: PyInstaller packaging gaps; keep the Windows binary out of the
      source archives.

## Sprint 7.4: rebuild the Pi on trixie (OctoPrint-RPi)

- [ ] **T-07.4-01** Fold every operations change of this phase into
      `deploy/provision_ankerctl_host.py` and the templates in `deploy/`, then run the drift
      check against the live Pi.
- [ ] **T-07.4-02** Rebuild on a **new SD card** with Raspberry Pi OS trixie: provision,
      restore from the phase 3 export, verify (web UI, OrcaSlicer upload, camera, MQTT,
      Tailscale, Caddy). Keep the bookworm card as an instant rollback.
- [ ] **T-07.4-03** One-week soak on trixie before the release sprint; record CPU, memory,
      temperature and disk use.

## Sprint 7.5: release v1.17.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint),
      with the staging run on the rebuilt trixie Pi.
