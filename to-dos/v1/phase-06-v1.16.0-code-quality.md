# Phase 6: v1.16.0, code quality and structure

**Release:** v1.16.0 (minor; no user-visible behavior change)
**Goal:** a codebase that is safe to extend: break up the monoliths, raise test coverage on the
core protocol paths, and clear the lint debt, before the large features of phases 8–11 land on
it.
**Entry criteria:** v1.15.0 released.

## Sources

- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md),
  Viewpoints 1 and 5, including the **17-module Flask Blueprint decomposition plan** for
  `web/__init__.py`.
- [`viewpoints/architecture.md`](../../docs/reviews/agy-audit/viewpoints/architecture.md): ARCH-02 to
  ARCH-10 (module map, import cycles, coverage per module, dead code, doc drift).
- [`viewpoints/quality.md`](../../docs/reviews/agy-audit/viewpoints/quality.md): QUAL-01 to QUAL-16
  (radon complexity and maintainability, ruff counts by rule, duplication, typing).
- [`evidence/architecture/`](../../docs/reviews/agy-audit/evidence/architecture/) (coverage,
  TODO inventory, `transwarp` diffs) and [`evidence/quality/`](../../docs/reviews/agy-audit/evidence/quality/)
  (`radon_*.json`, `ruff_*.json`, test durations).

## Rule for this phase

Pure refactoring: tests stay green after every step, and no behavior changes. Each split is its
own pull request. A behavior bug found along the way gets its own ticket.

## Sprint 6.1: decompose the web layer (ARCH-03, QUAL-02)

- [x] **T-06.1-01** ARCH-03 + QUAL-02: split `web/__init__.py` (6,182 lines, maintainability index 0) into Flask
      Blueprints along the audit's 17-module plan; one Blueprint per pull request, leaves first.
      *Accept:* the 7 circular import cycles are gone; `web/__init__.py` holds only app setup.
      Done: [fork #58](https://github.com/doublegate/ankermake-m5-protocol/pull/58), [fork #59](https://github.com/doublegate/ankermake-m5-protocol/pull/59), [fork #60](https://github.com/doublegate/ankermake-m5-protocol/pull/60), [fork #62](https://github.com/doublegate/ankermake-m5-protocol/pull/62), [fork #63](https://github.com/doublegate/ankermake-m5-protocol/pull/63), [fork #64](https://github.com/doublegate/ankermake-m5-protocol/pull/64), [fork #65](https://github.com/doublegate/ankermake-m5-protocol/pull/65), [fork #66](https://github.com/doublegate/ankermake-m5-protocol/pull/66), [fork #67](https://github.com/doublegate/ankermake-m5-protocol/pull/67), [fork #68](https://github.com/doublegate/ankermake-m5-protocol/pull/68), [fork #69](https://github.com/doublegate/ankermake-m5-protocol/pull/69), [fork #70](https://github.com/doublegate/ankermake-m5-protocol/pull/70); `web/__init__.py` 7,192 → 275 lines (app setup only), routes in `web/routes/*`, shared state in `web/runtime.py`, auth hooks in `web/auth.py`; 88 routes pinned by a route-inventory test; import cycles 11 → 0.
- [x] **T-06.1-02** ARCH-02: handlers call the service layer instead of doing synchronous MQTT
      I/O themselves (and the socket leak that came with it).
      Done: [fork #62](https://github.com/doublegate/ankermake-m5-protocol/pull/62); `web/printer_ops.py` service layer; a guard test forbids direct MQTT calls in `web/__init__.py` and `web/routes/*`. `lan-search` still calls the `cli.pppp` helper.
- [x] **T-06.1-03** Split `static/ankersrv.js` (7,226 lines) into ES modules per tab, loaded
      without a build step (the v2.x UI rebuild replaces it later; keep this proportionate).
      Done: [fork #61](https://github.com/doublegate/ankermake-m5-protocol/pull/61); `static/js/` ES modules (main + core + one per tab), loaded under the unchanged CSP; headless-Chromium comparison of all 24 tabs and 18 actions against the old file.
- [x] **T-06.1-04** QUAL-08: one shared `fetch()` helper (error display was fixed in T-02.6-06).
      Done: [fork #71](https://github.com/doublegate/ankermake-m5-protocol/pull/71); `apiFetch()` in `static/js/core/http.js` for all 61 requests; a test forbids raw `fetch(` elsewhere.

## Sprint 6.2: complexity and duplication

- [x] **T-06.2-01** QUAL-03: break up the cyclomatic-complexity hot spots (one function at
      CC 104, three at grade E), with characterization tests first.
      Done: [fork #75](https://github.com/doublegate/ankermake-m5-protocol/pull/75); the grade-F and three grade-E functions split behind golden traces (`_handle_notification` McCabe 56 → 8). Deferred: `PPPPService.worker_run` (31, hot path; with a benchmark) and the grade-D functions, now [T-07.6-01 and T-07.6-02](phase-07-v1.17.0-operations.md).
- [x] **T-06.2-02** QUAL-04: one shared SQLite store base for `PrintHistory` and
      `FilamentStore` (the duplication that let BUG-06 happen).
      Done: [fork #73](https://github.com/doublegate/ankermake-m5-protocol/pull/73); `web/lib/sqlite_store.py` shared by print history and filament store; 23 tests on both stores.
- [x] **T-06.2-03** QUAL-05: one camera/ffmpeg snapshot module (the duplication behind the
      `api_key` URL exposure and the port divergence).
      Done: [fork #74](https://github.com/doublegate/ankermake-m5-protocol/pull/74); `web/snapshot.py`; fixes timelapse snapshots ignoring `webserver run --port`.

## Sprint 6.3: error handling, configuration code, logging

- [x] **T-06.3-01** QUAL-06: no blanket exception swallowing; preserve exception chains.
      Done: [fork #76](https://github.com/doublegate/ankermake-m5-protocol/pull/76); silent broad handlers 45 → 1 (the log record factory in `cli/redact.py`, which must not log) with an AST guard test; NaN/inf progress and temperature crash fixed.
- [x] **T-06.3-02** QUAL-07: one typed environment-parsing helper (the bugs were fixed in
      T-02.4-04; this removes the duplicated code).
      Done: [fork #78](https://github.com/doublegate/ankermake-m5-protocol/pull/78); typed helpers in `cli/env.py`, 25 parsing sites migrated, 194-case table test.
- [x] **T-06.3-03** QUAL-09 (logging part): module loggers instead of the root logger; no
      `log.warn`.
      Done: [fork #77](https://github.com/doublegate/ankermake-m5-protocol/pull/77); 9 modules on named loggers; console log capture and `-q` verified by tests.
- [x] **T-06.3-04** QUAL-01: the unbound exception variable in the `ankerctl.py` login error
      handler, if T-02.5-09 has not already covered it.
      Done: already fixed in T-02.5-09 (regression test in `tests/test_ankerctl_cli.py`); ruff `F821` guards it.

## Sprint 6.4: tests and coverage (ARCH-05, QUAL-11)

- [x] **T-06.4-01** ARCH-05: coverage for the core protocol and notification paths; turn the
      15 permanently skipped security stubs into real tests or delete them with a reason.
      Done: [fork #48](https://github.com/doublegate/ankermake-m5-protocol/pull/48); loopback PPPP sessions, an in-memory MQTT broker with real encryption, Apprise against a local server; coverage 81% → 84% (protocol modules 79-85% → 88-99%).
- [x] **T-06.4-02** QUAL-11: remove tautological mock tests, repeated module reloads and sleeps.
      Done: [fork #49](https://github.com/doublegate/ankermake-m5-protocol/pull/49); mock-only and placeholder tests replaced or removed, module reloads 12 → 2, a `fake_clock` fixture; suite 61 s → 44 s.
- [x] **T-06.4-03** Coverage floor enforced in CI (set from the measured value after this
      sprint).
      Done: [fork #50](https://github.com/doublegate/ankermake-m5-protocol/pull/50); CI "Coverage floor" job, `--fail-under=83` (`make coverage`).

## Sprint 6.5: hygiene

- [x] **T-06.5-01** ARCH-06: name the magic `commandType` literals from the `.stf` spec; remove
      the dead generated `static/libflagship.js`.
      Done: [fork #80](https://github.com/doublegate/ankermake-m5-protocol/pull/80); three command types added to `specification/mqtt.stf`, Python and JS constants generated, bare numbers removed; a test checks spec, Python and JS agree.
- [x] **T-06.5-02** ARCH-10, QUAL-13: dead functions, the embedded `unittest.TestCase`, file
      handle hygiene, mutable class defaults, unused variables.
      Done: [fork #79](https://github.com/doublegate/ankermake-m5-protocol/pull/79); dead functions removed, `TestCyclic` moved to the suite, handle hygiene.
- [x] **T-06.5-03** ARCH-08, QUAL-15: untrack binary build artifacts and scratch files;
      out-of-order imports.
      Done: [fork #79](https://github.com/doublegate/ankermake-m5-protocol/pull/79); about 1.4 MB of build outputs untracked, `.gitignore` and a repo-hygiene test.
- [x] **T-06.5-04** ARCH-07, ARCH-09, QUAL-14: one source of truth for environment variable
      docs (generated from code), stale working docs removed, version drift across manifests
      checked in CI, German comments translated.
      Done: [fork #81](https://github.com/doublegate/ankermake-m5-protocol/pull/81), [fork #82](https://github.com/doublegate/ankermake-m5-protocol/pull/82); `cli/env_registry.py` (76 variables) generates the configuration reference, the README table and `.env.example`; a test fails on an unregistered read. The maintainer regenerates `.env.example` (agents may not write env files).
- [x] **T-06.5-05** QUAL-12: type annotations for public interfaces; `isinstance` instead of
      `type ==`.
      Done: [fork #83](https://github.com/doublegate/ankermake-m5-protocol/pull/83); 488 of 488 public functions annotated in scope; mypy pinned, blocking CI job "Type check (mypy)"; `Serialize` fixed under postponed annotations.
- [x] **T-06.5-06** QUAL-16: exclude generated `libflagship/` modules from lint, or fix the
      templates that produce `import *`.
      Done: [fork #51](https://github.com/doublegate/ankermake-m5-protocol/pull/51); generated modules stay excluded (byte-for-byte codegen test), with a guard test on the exclusion list.
- [x] **T-06.5-07** QUAL-10 follow-up *(the v1.12.0/v1.13.0 condition is met since 2026-12-08;
      it stays in phase 6 because reformatting the whole tree would conflict with every open
      branch, `dev/v1.15` and the upstream PRs, and phase 6 rewrites `web/__init__.py` anyway.
      Baseline 2026-12-09: 600 findings, 86 unformatted files, down from 624 and 90)*: run `ruff format` and the safe `ruff --fix` across the
      fork, fix the remaining findings, and shrink `ruff-baseline.json` to empty. Regenerate
      upstream PR #132 from the result.
      Done: [fork #52](https://github.com/doublegate/ankermake-m5-protocol/pull/52), [fork #53](https://github.com/doublegate/ankermake-m5-protocol/pull/53), [fork #54](https://github.com/doublegate/ankermake-m5-protocol/pull/54), [fork #55](https://github.com/doublegate/ankermake-m5-protocol/pull/55), [fork #56](https://github.com/doublegate/ankermake-m5-protocol/pull/56), [fork #57](https://github.com/doublegate/ankermake-m5-protocol/pull/57); 589 → 0 findings, 85 → 0 unformatted files; the ratchet replaced by a blocking `make lint` gate; formatting commit in `.git-blame-ignore-revs`. Regenerating upstream PR #132 is left to the maintainer.

## Sprint 6.6: release v1.16.0

- [x] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
      Done 2026-12-12: [ankerctl v1.16.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.16.0),
      36 PRs (#48 to #83) into `dev/v1.16`, each merged with green CI (Python 3.13-3.15, armv7,
      lint, coverage floor, mypy), a Codex review of its latest commit and no open review thread.
      Upstream has no 1.16.0 (ADR 0009 has nothing to carry). Installed on the Pi on
      2026-12-12 08:39. Follow-ups: T-07.6-01 to T-07.6-05.
