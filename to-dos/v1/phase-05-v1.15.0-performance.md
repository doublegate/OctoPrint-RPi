# Phase 5: v1.15.0, performance

**Release:** v1.15.0 (minor)
**Goal:** make ankerctl light on a Pi 3B: low idle CPU, smooth video, fast pages. Every change is
measured before and after, against the audit's baselines.
**Entry criteria:** v1.14.0 released (dependencies current, so measurements stay valid).

## Sources

- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md),
  Viewpoint 4 and Appendix A (benchmarks and profiling).
- [`viewpoints/performance.md`](../../docs/reviews/agy-audit/viewpoints/performance.md): PERF-03 to
  PERF-14, with methods, x86 numbers and expected Pi 3B factors.
- [`evidence/performance/`](../../docs/reviews/agy-audit/evidence/performance/): benchmark
  scripts (`bench_*.py`), `hyperfine` JSON, import-time logs, profiles. Re-run these unchanged
  for the before numbers.
- [`viewpoints/adversarial-review.md`](../../docs/reviews/agy-audit/viewpoints/adversarial-review.md):
  PERF-04, 06, 07 High → Medium and PERF-05 High → Low, with the reasons.
- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-05, FEAT-06.

## Method

1. Re-run the audit's benchmark for the ticket on the workstation and on the Pi; record both.
2. Change only the measured hot path.
3. Re-run; record the after numbers in the ticket and in `docs/reference/performance.md`.
4. Add a regression guard where practical (a benchmark with a threshold in CI, or a test of the
   algorithmic shape, such as no re-parsing per packet).

## Sprint 5.1: PPPP and video hot path

- [x] **T-05.1-01** PERF-03: stop re-parsing and formatting every packet when debug logging is
      off; poll only active channels. *Target:* the audit measured 85–100% of one Pi core at
      720p video; aim for under 40%.
      Done: [fork #20](https://github.com/doublegate/ankermake-m5-protocol/pull/20); stream CPU per packet 40.5 -> 18.1 µs on a workstation; the Pi figure comes with the staging run.
- [x] **T-05.1-02** PERF-09: `deque` for `backlog`/`txqueue`, set membership for acks.
      Done: [fork #20](https://github.com/doublegate/ankermake-m5-protocol/pull/20); 50 MiB backlog drain 489 -> 201 ms; also fixed a retransmission burst after a stall.
- [x] **T-05.1-03** PERF-08: build the CRC function once.
      Done in v1.14.0: crcmod was replaced by `binascii.crc_hqx`, which has no per-call setup.
- [x] **T-05.1-04** PERF-14: protocol and crypto micro-costs (`xor_bytes`, per-packet `AES.new`,
      CRC concatenation). Only where measured.
      Closed without change: measured at a few µs per MQTT message at 2 to 10 messages a second, under 0.05% CPU even on the Pi.

## Sprint 5.2: web request path

- [x] **T-05.2-01** PERF-04: cache `BaseConfigManager.load()` with invalidation on save; no
      throwaway `Config()` defaults per request.
      Done: [fork #21](https://github.com/doublegate/ankermake-m5-protocol/pull/21); steady-state requests read `default.json` 0 times (were 1 to 2).
- [x] **T-05.2-02** PERF-11: remove repeated per-request work on `GET /`; make idle console-log
      polling cheap (or push it over the event stream).
      Done: [fork #21](https://github.com/doublegate/ankermake-m5-protocol/pull/21); idle console poll 50 -> 1 µs, ffmpeg lookup and country codes cached.
- [x] **T-05.2-03** PERF-05: drop the unused `user_agents` import (about 30% of `import web`)
      and defer heavy imports in the CLI.
      Done: `user_agents` left in v1.14.0; [fork #21](https://github.com/doublegate/ankermake-m5-protocol/pull/21) keeps Flask out of CLI commands (`--help` ~0.28 -> ~0.22 s).
- [x] **T-05.2-04** PERF-12: throttle front-end polling when the tab is hidden; non-allocating
      `escapeHtml`.
      Done: [fork #21](https://github.com/doublegate/ankermake-m5-protocol/pull/21); a hidden tab makes no requests and the chart redraws only for new samples. The non-allocating `escapeHtml` arrives with v1.12.0.
- [x] **T-05.2-05** Release the upload buffer when a transfer fails. Measured on the Pi with
      1.11.2: after a 45 MiB upload that could not reach the printer, the service kept ~45 MB
      until the next request (the exception path still references the buffer). Bounded, not a
      leak. *Accept:* `memory.stat` anon returns to baseline right after a failed upload.
      Done: [fork #21](https://github.com/doublegate/ankermake-m5-protocol/pull/21); a failed 20 MB upload leaves 0.4 MB behind (was 21.3 MB until the next GC).

## Sprint 5.3: storage

- [x] **T-05.3-01** PERF-06: remove the `os.path.realpath()` syscall storm in history
      decoration (55–89% of `/api/history` latency).
      Done: [fork #22](https://github.com/doublegate/ankermake-m5-protocol/pull/22); one `lstat()` per archive.
- [x] **T-05.3-02** PERF-07: SQLite indexes for the sort, drop the redundant index, scoped
      `_prune()` queries, and throttle prune threads to one at a time.
      Done: [fork #22](https://github.com/doublegate/ankermake-m5-protocol/pull/22); pages flat at ~0.3 ms up to 5,000 rows, one snapshot per page, prune cut-off by index seek, one prune at a time.

## Sprint 5.4: threads, cameras and timelapse

- [x] **T-05.4-01** PERF-10: fewer idle wake-ups (event waits instead of polling loops); share
      websocket fan-out per tab.
      Done: [fork #23](https://github.com/doublegate/ankermake-m5-protocol/pull/23); stopped services sleep until started, PPPP loop spin guard. Merging the per-tab websockets is deferred (a protocol change).
- [x] **T-05.4-02** PERF-13 + FEAT-06: one shared MJPEG broadcaster per camera with a short-TTL
      frame cache, instead of an `ffmpeg` transcode per client; stream caps for the Pi.
      Done: [fork #23](https://github.com/doublegate/ankermake-m5-protocol/pull/23); one ffmpeg per camera stream for any number of viewers. No frame cache for snapshots yet.
- [x] **T-05.4-03** OPS-17 + FEAT-05 (encoding part): Pi-friendly timelapse assembly (capped
      threads, faster preset or hardware encoder where available, no 120 s timeout failures).
      Done: [fork #23](https://github.com/doublegate/ankermake-m5-protocol/pull/23); x264 `veryfast`, 2 threads, 600 s, all configurable. The snapshot-listing `stat()` cache was left out (the Snapshots tab polls only while visible now).

- [ ] **T-05.4-04** *(After v1.15.0; measure first.)* During a print the timelapse keeps the
      printer's camera feed open the whole time: on the Pi 3B about 430 KB/s in and about 35 % of
      a core (v1.14.0-rc.1, 2026-12-11) for one frame every ~34 s. Opening the feed per frame
      would save most of that but waits for a keyframe (a snapshot took about 10 s); measure that
      wait, and the frame timing it would cost, before changing anything.

## Sprint 5.5: release v1.15.0

- [x] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
      *(Release candidate [v1.15.0-rc.1](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.15.0-rc.1)
      published 2026-12-09.)* Done 2026-12-11:
      [ankerctl v1.15.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.15.0)
      (fork #44 to #47; Latest, Docker `latest` and the add-on's stable version moved), installed
      on the Pi at 19:28 (history schema 3, no errors). The printer-on staging run was waived by
      the maintainer; upstream has no 1.15.0, so ADR 0009 has nothing to carry.
- [x] Publish the before and after numbers in the release notes and in
      `docs/reference/performance.md`. *(Workstation and Pi benchmark numbers published, in the
      rc.1 notes and [on the Pi](../../docs/reference/performance.md#on-the-pi); the printer-on
      "before" numbers from 2026-12-11 are published, and the printer-on "after" comparison moved
      to T-07.4-04's soak.)*
