# Phase 1: v1.11.2, critical fixes

**Release:** v1.11.2 (patch; no behavior changes beyond the fixes)
**Goal:** remove the three critical root causes the audit confirmed: an upload path that can
OOM-kill the service on the Pi 3B, database "recovery" that deletes valid data, and a shared UDP
port that silently steals PPPP traffic.
**Entry criteria:** none; this is the first phase.
**Interim mitigation already live on the Pi:** `UPLOAD_MAX_MB=50` (verified: a 51 MB upload
returns 413). Raised to 100 MB with v1.11.2 (see T-01.1-04).

## Sources

- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md),
  Executive Summary items 1–3 and the BUG-01, BUG-02, OPS-01, PERF-01/02 sections.
- **Upload path:** [`viewpoints/correctness.md`](../../docs/reviews/agy-audit/viewpoints/correctness.md)
  (BUG-02), [`viewpoints/performance.md`](../../docs/reviews/agy-audit/viewpoints/performance.md)
  (PERF-01, PERF-02: measured numbers and the benchmark method),
  [`viewpoints/operations.md`](../../docs/reviews/agy-audit/viewpoints/operations.md) (OPS-02: Pi 3B
  memory headroom). Benchmark scripts: [`evidence/performance/`](../../docs/reviews/agy-audit/evidence/performance/).
- **Database deletion:** [`viewpoints/operations.md`](../../docs/reviews/agy-audit/viewpoints/operations.md)
  (OPS-01), [`viewpoints/correctness.md`](../../docs/reviews/agy-audit/viewpoints/correctness.md) (BUG-06).
- **UDP port:** [`viewpoints/correctness.md`](../../docs/reviews/agy-audit/viewpoints/correctness.md)
  (BUG-01, with the two-socket reproduction), [`fork-survey`](../../docs/reviews/fork-survey/index.md)
  (FORK-09: upstream PR #110 apply status).
- **Calibration:** [`viewpoints/adversarial-review.md`](../../docs/reviews/agy-audit/viewpoints/adversarial-review.md)
  records which of these claims were challenged and upheld.

## Sprint 1.1: upload path (BUG-02, PERF-01, PERF-02, OPS-02)

**Outcome:** fork `15d38b3`: `read_upload`, `_iter_gcode_lines`, `iter_chunks`, copy-free
archive with a 64 MiB reserve. Workstation 50 MiB: peak 7.41× → 1.03×, 16.6 s → 2.5 s. Pi 3B 45
MiB: +71 MB (1.5×). Cap raised to 100 MB. 45 tests against a v1.11.1 oracle. Follow-up:
T-05.2-05.

One root cause, reported from four viewpoints: `cli.util.split_chunks()` is quadratic
(about 40 GiB of copying for a 50 MiB upload) and the upload path holds about 6.9× the file size in
memory (a 50 MiB upload peaked at 400 MiB RSS).

- [x] **T-01.1-01** BUG-02 + PERF-01: replace the quadratic chunking with a linear generator over a
      `memoryview` or file object. *Accept:* benchmark at 10/20/50 MiB shows linear time;
      the audit's `bench_split_chunks` numbers recorded before and after.
- [x] **T-01.1-02** PERF-02 + OPS-02: stream uploads: spool the request body to a temporary file and stream it
      to the printer and the archive without whole-file copies. *Accept:* peak RSS for a 50 MiB
      upload under 1.5× the file size (from 6.89×); a test asserts the bound with `tracemalloc`.
- [x] **T-01.1-03** Make the G-code archive copy streaming and size-checked against free disk
      space (pairs with OPS-06 in phase 7). *Accept:* archive write uses constant memory.
- [ ] **T-01.1-04** Re-measure on the Pi: time and peak RSS for 20 and 50 MiB uploads. Record
      them in `docs/operations/caddy-and-slicer-access.md`. Raise `UPLOAD_MAX_MB` only as far as
      measured memory allows. *Partial:* peak memory measured for 20 and 45 MiB with the printer
      offline (read, patch and archive path); the cap went to 100 MB. End to end with the printer
      on (2026-12-11, v1.14.0-rc.1, Pi on Wi-Fi): 20 MiB in 57 s (peak RSS 71 MB), 50 MiB in
      140 s (99 MB). Still to do: a 100 MB upload with a retry after a failure.

## Sprint 1.2: database integrity (OPS-01, BUG-06)

**Outcome:** fork `f049cba`, `6997f2b`: `web/lib/sqlite_recovery.py`; transient errors re-raised
untouched, corruption quarantined to `<name>.corrupt-<ts>`; `FilamentStore._connect()` locked.
18 tests.

- [x] **T-01.2-01** OPS-01: in `PrintHistory._init_db()` and `FilamentStore._init_db()`, recreate the
      database only for genuine corruption (`sqlite3.DatabaseError` whose message or
      `PRAGMA integrity_check` says so), never for `OperationalError` (locked, read-only, disk
      full). *Accept:* tests for each transient error leave the file intact.
- [x] **T-01.2-02** Before any recreation, move the old database and its `-wal`/`-shm` files
      to a timestamped `.corrupt-<ts>` backup; log the path. *Accept:* test asserts the backup.
- [x] **T-01.2-03** BUG-06: `FilamentStore._connect()` takes its lock, as `PrintHistory` does since
      fork commit `1856632` (BUG-06; same race class). *Accept:* the serialization test pattern
      from `test_print_history.py` applied to `FilamentStore`.

## Sprint 1.3: PPPP UDP port (BUG-01, FORK-09)

**Outcome:** upstream had merged PR #110 (2026-09-30); merged `django/master` into the release
(`78b95a8`). Firewall: the provisioning script now allows UDP from each printer (source 32108)
to the ephemeral range only.

Binding every PPPP socket to the fixed `0.0.0.0:32108` with `SO_REUSEADDR` lets a newer socket
receive all of an older socket's unicast traffic, which breaks multiple printers, LAN search and
uploads during video.

- [x] **T-01.3-00** Check upstream first: Django1982's README now calls the fixed-port approach
      "historical context" (`documentation/issue77_code_fix.md`), so upstream `master` may already
      carry this fix. Diff upstream's PPPP socket code against the fork before writing anything.
- [x] **T-01.3-01** BUG-01 + FORK-09: evaluate upstream Django1982 PR #110 (fork survey FORK-09: per-session
      ephemeral UDP ports and peer-IP filtering) and adopt it, or the same design, with
      attribution. *Accept:* the audit's two-socket reproduction delivers each packet to the
      right socket; LAN search works while streaming.
- [x] **T-01.3-02** Document the firewall trade-off (fixed vs ephemeral ports, upstream issue
      #77) in the fork README and in `docs/infrastructure/`.

## Sprint 1.4: release v1.11.2

- [x] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [x] This is also the **first GitHub release** on the fork. Set up the release notes template
      and confirm the release workflow first. If OPS-13 (the workflow builds the wrong branch
      and skips tests) blocks it, cut this release manually and fix the workflow in phase 7.
- [x] Deploy to the Pi (staged 2026-11-28; printer-side verification pending, see T-01.1-04).
