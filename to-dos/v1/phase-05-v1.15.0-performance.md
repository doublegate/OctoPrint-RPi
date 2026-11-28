# Phase 5: v1.15.0, performance

**Release:** v1.15.0 (minor)
**Goal:** make ankerctl light on a Pi 3B: low idle CPU, smooth video, fast pages. Every change is
measured before and after, against the audit's baselines.
**Entry criteria:** v1.14.0 released (dependencies current, so measurements stay valid).

## Sources

- **Original report** (maintainer-only): `private/reviews/agy-audit/original/report-as-written.md`,
  Viewpoint 4 and Appendix A (benchmarks and profiling).
- `private/reviews/agy-audit/viewpoints/performance.md` (maintainer-only): PERF-03 to
  PERF-14, with methods, x86 numbers and expected Pi 3B factors.
- `private/reviews/agy-audit/evidence/performance/` (maintainer-only): benchmark
  scripts (`bench_*.py`), `hyperfine` JSON, import-time logs, profiles. Re-run these unchanged
  for the before numbers.
- `private/reviews/agy-audit/viewpoints/adversarial-review.md` (maintainer-only):
  PERF-04, 06, 07 High → Medium and PERF-05 High → Low, with the reasons.
- `private/reviews/agy-audit/viewpoints/features.md` (maintainer-only): FEAT-05, FEAT-06.

## Method

1. Re-run the audit's benchmark for the ticket on the workstation and on the Pi; record both.
2. Change only the measured hot path.
3. Re-run; record the after numbers in the ticket and in `docs/reference/performance.md`.
4. Add a regression guard where practical (a benchmark with a threshold in CI, or a test of the
   algorithmic shape, such as no re-parsing per packet).

## Sprint 5.1: PPPP and video hot path

- [ ] **T-05.1-01** PERF-03: stop re-parsing and formatting every packet when debug logging is
      off; poll only active channels. *Target:* the audit measured 85–100% of one Pi core at
      720p video; aim for under 40%.
- [ ] **T-05.1-02** PERF-09: `deque` for `backlog`/`txqueue`, set membership for acks.
- [ ] **T-05.1-03** PERF-08: build the CRC function once.
- [ ] **T-05.1-04** PERF-14: protocol and crypto micro-costs (`xor_bytes`, per-packet `AES.new`,
      CRC concatenation). Only where measured.

## Sprint 5.2: web request path

- [ ] **T-05.2-01** PERF-04: cache `BaseConfigManager.load()` with invalidation on save; no
      throwaway `Config()` defaults per request.
- [ ] **T-05.2-02** PERF-11: remove repeated per-request work on `GET /`; make idle console-log
      polling cheap (or push it over the event stream).
- [ ] **T-05.2-03** PERF-05: drop the unused `user_agents` import (about 30% of `import web`)
      and defer heavy imports in the CLI.
- [ ] **T-05.2-04** PERF-12: throttle front-end polling when the tab is hidden; non-allocating
      `escapeHtml`.
- [ ] **T-05.2-05** Release the upload buffer when a transfer fails. Measured on the Pi with
      1.11.2: after a 45 MiB upload that could not reach the printer, the service kept ~45 MB
      until the next request (the exception path still references the buffer). Bounded, not a
      leak. *Accept:* `memory.stat` anon returns to baseline right after a failed upload.

## Sprint 5.3: storage

- [ ] **T-05.3-01** PERF-06: remove the `os.path.realpath()` syscall storm in history
      decoration (55–89% of `/api/history` latency).
- [ ] **T-05.3-02** PERF-07: SQLite indexes for the sort, drop the redundant index, scoped
      `_prune()` queries, and throttle prune threads to one at a time.

## Sprint 5.4: threads, cameras and timelapse

- [ ] **T-05.4-01** PERF-10: fewer idle wake-ups (event waits instead of polling loops); share
      websocket fan-out per tab.
- [ ] **T-05.4-02** PERF-13 + FEAT-06: one shared MJPEG broadcaster per camera with a short-TTL
      frame cache, instead of an `ffmpeg` transcode per client; stream caps for the Pi.
- [ ] **T-05.4-03** OPS-17 + FEAT-05 (encoding part): Pi-friendly timelapse assembly (capped
      threads, faster preset or hardware encoder where available, no 120 s timeout failures).

## Sprint 5.5: release v1.15.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [ ] Publish the before and after numbers in the release notes and in
      `docs/reference/performance.md`.
